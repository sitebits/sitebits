"""Dokumentablage je Projekt (experimentell) — eigenes Zugriffstor.

Die vier Routen sind **experimentell** (Präfix „Experimentell:“ in der Zusammenfassung,
`x-stabilitaet: experimentell` in der OpenAPI): Form und Felder können sich auch nach 1.0 ändern.
Sie gehören nicht zum eingefrorenen Vertrag der API v1.

- **Liste** `GET /api/v1/projekte/{pid}/dokumente`: alle Projektrollen, auch per API-Token.
- **Herunterladen** `GET …/dokumente/{did}`: dieselben Rechte; immer `Content-Disposition:
  attachment`, `nosniff`, CSP `sandbox; default-src 'none'`, `private, no-store`, CORP
  `same-origin`. Medientyp und Endung nur aus der festen Typtabelle.
- **Ablegen** `POST …/dokumente?titel=…&name=…`: roher Körper (kein multipart), höchstens 200 MB
  (Caddy begrenzt den Körper dieser Route eigens). Nur Projektleitung und Admin (Sitzung mit CSRF
  oder Schreib-Token, nie ein Token für KI-Agenten). Typ aus der Signatur der Kopfbytes. Höchstens
  `dokumente.PARALLEL` Uploads gleichzeitig je Prozess, sonst 429 (`zu_viele_anfragen`).
- **Entfernen** `DELETE …/dokumente/{did}`: weich, nur Projektleitung und Admin, kein KI-Token.

Gäste eines Nur-Lese-Links kennen die API nicht (`zugriff.projekt` → 401). Ohne Jobläufer und
ohne `SCANVIEW_ANHAENGE`; die Ablage liegt unter `state_dir/dokumente`.
"""

from __future__ import annotations

import os
import sqlite3
import stat
import time
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse, Response
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.types import Receive, Scope, Send

from . import anhaenge, dokumente, lesezugriff
from . import db as dbmod
from .web import csrf, db, kanal, ki, token_name
from .zugriff import NICHT_GEFUNDEN, Zugriff, projekt

router = APIRouter(prefix="/api/v1/projekte/{pid}/dokumente")

NUR_LEITUNG = "Dokumente legen nur Projektleitung und Admins ab oder entfernen sie."
KEIN_KI_TOKEN = ("Dokumente legt ein Mensch ab oder entfernt sie – "  # noqa: RUF001 (Gedankenstrich im Nutzertext)
                 "nicht über einen Token für KI-Agenten.")
EXPERIMENTELL: dict[str, Any] = {"x-stabilitaet": "experimentell"}
SICHERHEITSKOPF = {"X-Content-Type-Options": "nosniff",
                   "Content-Security-Policy": "sandbox; default-src 'none'",
                   "Cache-Control": "private, no-store",
                   "Cross-Origin-Resource-Policy": "same-origin"}


class _OffeneDatei(FileResponse):
    """FileResponse über einen schon geöffneten Dateideskriptor.

    Geöffnet wird beim Prüfen (`O_NOFOLLOW`), gesendet über `/proc/self/fd/N`: Das öffnet dieselbe
    Datei neu, auch wenn ein paralleles Entfernen sie inzwischen umbenannt oder gelöscht hat
    (sonst 500 bzw. abgebrochene Antwort nach gesendetem Kopf). Bereichsanfragen und ETag
    bleiben die von Starlette. Der Deskriptor wird nach dem Senden geschlossen, auch bei Abbruch."""

    def __init__(self, fd: int, st: os.stat_result, **kw: Any) -> None:
        super().__init__(f"/proc/self/fd/{fd}", stat_result=st, **kw)
        self._fd = fd

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        # Ohne pathsend: Der Server öffnete den Pfad erst, wenn der Deskriptor schon zu ist.
        scope = {**scope, "extensions": {k: v for k, v in scope.get("extensions", {}).items()
                                         if k != "http.response.pathsend"}}
        try:
            await super().__call__(scope, receive, send)
        finally:
            os.close(self._fd)


def _oeffnen(pfad: Path | None) -> tuple[int, os.stat_result] | None:
    """Abgelegte Datei zum Senden öffnen (kein Symlink, reguläre Datei); None = nicht (mehr) da."""
    if pfad is None:
        return None
    try:
        fd = os.open(pfad, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    except OSError:
        return None
    try:
        st = os.fstat(fd)
    except OSError:
        os.close(fd)
        return None
    if not stat.S_ISREG(st.st_mode):
        os.close(fd)
        return None
    return fd, st


def _fehler(e: dokumente.DokumentFehler) -> StarletteHTTPException:
    return StarletteHTTPException(status_code=e.status, detail=str(e))


def _wurzel(request: Request) -> Path:
    return Path(request.app.state.settings.dokumente_dir)


def _leitung(request: Request, conn: sqlite3.Connection, pid: str) -> Zugriff:
    """Projektleitung oder Admin (Sitzung oder Schreib-Token); Vorrang 401 → 404 → 403."""
    z = projekt(request, conn, pid, mindestens="projektleitung", text=NUR_LEITUNG)
    if ki(request):
        raise StarletteHTTPException(status_code=403, detail=KEIN_KI_TOKEN)
    return z


@router.get("", operation_id="dokumente_lesen", openapi_extra=EXPERIMENTELL,
            summary="Experimentell: Dokumente des Projekts (Pläne, Zeichnungen) auflisten")
def liste(pid: str, request: Request, conn: sqlite3.Connection = Depends(db)) -> JSONResponse:
    z = projekt(request, conn, pid)
    lesezugriff.erfasse_anfrage(request, conn, z, "api", "dokumente")
    return JSONResponse({"dokumente": dokumente.liste(conn, pid),
                         "maxBytes": dokumente.MAX_BYTES})


@router.get("/{did}", operation_id="dokument_laden", openapi_extra=EXPERIMENTELL,
            summary="Experimentell: Datei eines Dokuments herunterladen (immer als Download)",
            response_class=FileResponse,
            responses={200: {"content": {m: {} for m, _ in dokumente.TYPEN.values()}}})
def laden(pid: str, did: str, request: Request,
          conn: sqlite3.Connection = Depends(db)) -> FileResponse:
    z = projekt(request, conn, pid)
    r = dokumente.lesen(conn, pid, did)
    pfad = (dokumente.ablage_pfad(_wurzel(request), pid, str(r["sha256"]), str(r["typ"]))
            if r is not None else None)
    offen = _oeffnen(pfad) if r is not None else None
    if r is None or offen is None:
        raise StarletteHTTPException(status_code=404, detail=NICHT_GEFUNDEN)
    fd, st = offen
    try:
        lesezugriff.erfasse_anfrage(request, conn, z, "api", f"dokument/{did}")
        medientyp, endung = dokumente.TYPEN[str(r["typ"])]
        return _OffeneDatei(fd, st, media_type=medientyp, headers=SICHERHEITSKOPF,
                            content_disposition_type="attachment",
                            filename=f"dokument-{did[:8]}.{endung}")
    except BaseException:
        os.close(fd)
        raise


@router.post("", status_code=201, dependencies=[Depends(csrf)], operation_id="dokument_hochladen",
             openapi_extra=EXPERIMENTELL,
             summary="Experimentell: Dokument ablegen (PDF, DXF, DWG, PNG, JPEG): roher Körper, "
             "höchstens 200 MB; nur Projektleitung und Admin")
async def hochladen(pid: str, request: Request, titel: str | None = None,
                    name: str | None = None) -> JSONResponse:
    s = request.app.state.settings
    wurzel = _wurzel(request)
    laenge = request.headers.get("content-length", "")
    angekuendigt = int(laenge) if laenge.isdigit() and len(laenge) < 19 else None

    def vorab() -> tuple[Zugriff, str | None, str | None]:
        conn = dbmod.connect(s.db_path)
        try:
            z = _leitung(request, conn, pid)
            anzeigename = anhaenge.dateiname(name)
            t = dokumente.titel_pruefen(titel)
            if angekuendigt is not None and angekuendigt > dokumente.MAX_BYTES:
                raise dokumente.DokumentFehler(dokumente.ZU_GROSS, 413)
            dokumente.grenzen_pruefen(conn, pid, angekuendigt or 1, s.dokumente_quote_bytes)
            return z, t, anzeigename
        finally:
            conn.close()

    def ordner_bereit() -> Path:
        dokumente.platz_pruefen(wurzel)
        ordner = dokumente.projektordner(wurzel, pid)
        dokumente.eingaenge_aufraeumen(ordner)
        return ordner

    def ablegen() -> dict[str, Any]:
        conn = dbmod.connect(s.db_path)
        try:
            return dokumente.ablegen(
                conn, wurzel, pid, e, typ, titel=t, name=anzeigename,
                quote=s.dokumente_quote_bytes, nutzer_id=z.nutzer.id, kanal=kanal(request),
                token_name=token_name(request), now=int(time.time()))
        finally:
            conn.close()

    try:
        # Rechte und Angaben vor dem Platz: 401/403/404/422 haben Vorrang vor 429.
        z, t, anzeigename = await run_in_threadpool(vorab)
        with dokumente.upload_platz():
            ordner = await run_in_threadpool(ordner_bereit)
            e = await dokumente.empfangen(request.stream(), ordner)
            try:
                typ = dokumente.typ_pruefen(request.headers.get("content-type", ""), e.kopf)
            except dokumente.DokumentFehler:
                dokumente._weg(e.tmp)
                raise
            d = await run_in_threadpool(ablegen)
    except dokumente.DokumentFehler as f:
        raise _fehler(f) from None
    return JSONResponse({"dokument": d}, status_code=201)


@router.delete("/{did}", status_code=204, dependencies=[Depends(csrf)],
               operation_id="dokument_entfernen", openapi_extra=EXPERIMENTELL,
               summary="Experimentell: Dokument entfernen (weich, im Verlauf nachvollziehbar); "
               "nur Projektleitung und Admin")
def entfernen(pid: str, did: str, request: Request,
              conn: sqlite3.Connection = Depends(db)) -> Response:
    z = _leitung(request, conn, pid)
    if not dokumente.entfernen(conn, _wurzel(request), pid, did, nutzer_id=z.nutzer.id,
                               kanal=kanal(request), token_name=token_name(request),
                               now=int(time.time())):
        raise StarletteHTTPException(status_code=404, detail=NICHT_GEFUNDEN)
    return Response(status_code=204)
