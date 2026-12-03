"""Dokumentablage je Projekt (experimentell): Pläne und Zeichnungen als Dateien am Projekt.

Ohne Jobläufer und ohne `SCANVIEW_ANHAENGE`: Der Webdienst liest von einer Datei nur die
Kopfbytes (Signatur), zählt die Größe beim Empfang und legt sie **unverändert** ab. Er dekodiert
und rendert nichts; ausgeliefert wird jede Datei nur als Download (`attachment`).

Ablage: `<state_dir>/dokumente/<projekt>/<sha256>.<endung>` (Ordner 0700, Dateien 0600, im
beschreibbaren Zustandsordner der Unit, nie unter der Paketwurzel, die Caddy ausliefert). Der
Dateiname kommt nur aus Hash und fester Typtabelle; Titel und Anzeigename aus dem Upload sind
bereinigte Angaben, nie Pfade. Ordner und Dateien werden ohne Symlink-Folgen geprüft
(`lstat`, `O_NOFOLLOW`).

Platz und Last: höchstens `PARALLEL` Uploads gleichzeitig je Prozess (sonst 429); vor dem Empfang
muss ein größtmögliches Dokument plus Reserve frei sein, während des Schreibens wird je Block
geprüft, dass die Reserve nicht unterschritten wird (sonst Abbruch mit 507, Eingang gelöscht).
Geschrieben wird blockweise im Threadpool, nie in der Ereignisschleife. Verwaiste Eingänge
(`.eingang-*`, älter als `EINGANG_MAX_ALTER`) räumt der Start und jeder Upload auf.

Entfernen und Ablegen derselben Datei laufen unter der Schreibsperre der Datenbank (BEGIN
IMMEDIATE, wirkt auch gegen die Kommandozeile in einem anderen Prozess): Ob eine Datei noch
genutzt wird, wird nur unter dieser Sperre entschieden, und nur unter ihr wird sie gelöscht.
"""

from __future__ import annotations

import hashlib
import os
import re
import secrets
import shutil
import sqlite3
import stat
import threading
import time
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from starlette.concurrency import run_in_threadpool

from . import protokoll

#: Größte Datei je Dokument (Caddy lässt für die Upload-Route 201 MiB durch, siehe scanview.caddy).
MAX_BYTES = 200 * 1024 * 1024
#: Höchstzahl nicht entfernter Dokumente je Projekt (hält die Liste begrenzt).
JE_PROJEKT_MAX = 500
RESERVE_ANTEIL = 0.10
#: Obergrenze der Reserve: auf großen Platten genügen 10 GiB frei für Datenbank und Journal.
RESERVE_MAX = 10 * 1024**3
KOPF_BYTES = 4096
#: Größe eines Schreibblocks: so viel wird gesammelt, dann im Threadpool geschrieben und die
#: Reserve geprüft.
BLOCK_BYTES = 1 << 20
#: Höchstzahl gleichzeitiger Uploads je Prozess (Platz und Platten-Durchsatz einer Instanz).
PARALLEL = 2
#: Eingangsdateien ohne Schreibzugriff seit so vielen Sekunden gelten als verwaist.
EINGANG_MAX_ALTER = 3600
#: Reste: Eingänge eines abgebrochenen Uploads und beiseitegelegte Dateien eines Entfernens.
REST_RE = re.compile(r"\.(?:eingang|entfernt)-[0-9a-f]{16}")
TITEL_MAX = 200
#: Messung der Platte (Tests setzen eine vorgetäuschte Platte ein).
platte: Callable[[Path], Any] = shutil.disk_usage
ID_RE = re.compile(r"[0-9a-f]{32}")
SHA_RE = re.compile(r"[0-9a-f]{64}")
_NEU = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC
_LESEN = os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC

#: Feste Typtabelle: Typ → (Medientyp der Auslieferung, Dateiendung). Nur hieraus entstehen
#: Dateiname, Endung und Content-Type — nie aus Angaben des Uploads.
TYPEN: dict[str, tuple[str, str]] = {
    "pdf": ("application/pdf", "pdf"),
    "dxf": ("image/vnd.dxf", "dxf"),
    "dwg": ("image/vnd.dwg", "dwg"),
    "png": ("image/png", "png"),
    "jpg": ("image/jpeg", "jpg"),
}
#: Angenommene Content-Types beim Upload; `application/octet-stream` = Typ nur aus der Signatur.
#: Ein bekannter Typ, der nicht zur Signatur passt, wird abgelehnt.
CONTENT_TYPES: dict[str, str | None] = {
    "application/octet-stream": None,
    "application/pdf": "pdf",
    "image/vnd.dxf": "dxf", "application/dxf": "dxf", "image/x-dxf": "dxf",
    "image/vnd.dwg": "dwg", "application/acad": "dwg", "image/x-dwg": "dwg",
    "image/png": "png",
    "image/jpeg": "jpg",
}
_DXF_BINAER = b"AutoCAD Binary DXF\r\n\x1a\x00"

NUR_TYPEN = "Erlaubt sind PDF, DXF, DWG, PNG und JPEG."
SIGNATUR_FALSCH = "Der Dateiinhalt passt nicht zum angegebenen Typ."
ZU_GROSS = "Höchstens 200 MB je Dokument."
LEER = "Die Datei ist leer."
PLATZ = "Auf dem Server ist gerade zu wenig Platz für Dokumente."
QUOTE = "Die Dokument-Quote des Projekts ist erschöpft."
ZU_VIELE = f"Höchstens {JE_PROJEKT_MAX} Dokumente je Projekt."
TITEL_UNGUELTIG = f"Titel: 1 bis {TITEL_MAX} Zeichen, ohne Steuerzeichen."
ABLAGE_UNSICHER = "Die Dokumentablage ist nicht sicher eingerichtet."
BELEGT = "Gerade werden zu viele Dokumente hochgeladen – bitte gleich noch einmal."  # noqa: RUF001 (Gedankenstrich im Nutzertext)


class DokumentFehler(ValueError):
    """Nutzersichtbar, ohne Pfade. `status`: HTTP-Status der Antwort."""

    def __init__(self, text: str, status: int = 422) -> None:
        super().__init__(text)
        self.status = status


def neue_id() -> str:
    return secrets.token_hex(16)


_plaetze = threading.BoundedSemaphore(PARALLEL)


@contextmanager
def upload_platz() -> Iterator[None]:
    """Einen der `PARALLEL` Upload-Plätze belegen, ohne zu warten; alle belegt → 429."""
    if not _plaetze.acquire(blocking=False):
        raise DokumentFehler(BELEGT, 429)
    try:
        yield
    finally:
        _plaetze.release()


# --- Signatur ------------------------------------------------------------------------------------

def _dxf_ascii(kopf: bytes) -> bool:
    """ASCII-DXF: Gruppen aus Code-Zeile und Wert-Zeile; die Datei beginnt (nach optionalem
    Kommentar `999`) mit `0` / `SECTION`. Kein NUL-Byte im Kopf."""
    if b"\x00" in kopf:
        return False
    text = kopf.decode("latin-1").lstrip("\xef\xbb\xbf")
    zeilen = [z.strip() for z in text.splitlines()]
    while zeilen and zeilen[0] == "":
        zeilen.pop(0)
    while len(zeilen) >= 2 and zeilen[0] == "999":
        zeilen = zeilen[2:]
    return len(zeilen) >= 2 and zeilen[0] == "0" and zeilen[1].upper() == "SECTION"


def signatur(kopf: bytes) -> str | None:
    """Typ aus den Kopfbytes oder None. HTML, SVG, ZIP und alles andere fallen durch."""
    if kopf.startswith(b"%PDF-"):
        return "pdf"
    if kopf.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if kopf.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if kopf[:4] == b"AC10" and kopf[4:6].isdigit():
        return "dwg"
    if kopf.startswith(_DXF_BINAER) or _dxf_ascii(kopf):
        return "dxf"
    return None


def typ_pruefen(content_type: str, kopf: bytes) -> str:
    """Typ aus der Signatur; Content-Type nur aus der festen Liste und passend zur Signatur."""
    ct = content_type.split(";", 1)[0].strip().lower()
    if ct not in CONTENT_TYPES:
        raise DokumentFehler(NUR_TYPEN, 415)
    typ = signatur(kopf)
    if typ is None:
        raise DokumentFehler(NUR_TYPEN if CONTENT_TYPES[ct] is None else SIGNATUR_FALSCH, 415)
    erwartet = CONTENT_TYPES[ct]
    if erwartet is not None and erwartet != typ:
        raise DokumentFehler(SIGNATUR_FALSCH, 415)
    return typ


def titel_pruefen(roh: str | None) -> str | None:
    """Titel aus der Anfrage (bereinigt) oder None ohne Angabe. Ohne Angabe setzt `ablegen` einen
    neutralen Titel „Dokument <id8>“ — nie den Dateinamen: der ist Freitext der Person und wird im
    datensparsamen MCP-Modus ausgeblendet, ein daraus abgeleiteter Titel ginge daran vorbei."""
    if roh is None or not roh.strip():
        return None
    titel = " ".join(roh.split())
    if len(titel) > TITEL_MAX or not titel.isprintable():
        raise DokumentFehler(TITEL_UNGUELTIG)
    return titel


# --- Dateien -------------------------------------------------------------------------------------

def _sicherer_ordner(pfad: Path) -> Path:
    """Ordner 0700 anlegen; vorhanden darf er nur als echter Ordner (kein Symlink) sein."""
    try:
        pfad.mkdir(mode=0o700)
    except FileExistsError:
        pass
    st = pfad.lstat()
    if not stat.S_ISDIR(st.st_mode):
        raise DokumentFehler(ABLAGE_UNSICHER, 500)
    return pfad


def projektordner(wurzel: Path, pid: str) -> Path:
    """`<wurzel>/<pid>`; `pid` ist vom Aufrufer gegen PROJECT_ID_RE geprüft (Katalog)."""
    if "/" in pid or pid in ("", ".", ".."):
        raise DokumentFehler(ABLAGE_UNSICHER, 500)
    _sicherer_ordner(wurzel)
    return _sicherer_ordner(wurzel / pid)


def _reserve(total: int) -> float:
    return min(total * RESERVE_ANTEIL, RESERVE_MAX)


def platz_pruefen(wurzel: Path) -> None:
    """507, wenn nach einem größtmöglichen Dokument weniger als RESERVE_ANTEIL der Platte
    (höchstens RESERVE_MAX) frei bliebe."""
    pruefen = wurzel if wurzel.exists() else wurzel.parent
    u = platte(pruefen)
    if u.free < _reserve(u.total) + MAX_BYTES:
        raise DokumentFehler(PLATZ, 507)


def reserve_pruefen(ordner: Path) -> None:
    """Während des Schreibens: 507, sobald weniger als die Reserve frei ist (ohne den Puffer für
    ein ganzes Dokument — gleichzeitige Uploads teilen sich diesen Puffer)."""
    u = platte(ordner)
    if u.free < _reserve(u.total):
        raise DokumentFehler(PLATZ, 507)


def eingaenge_aufraeumen(ordner: Path, *, rekursiv: bool = False,
                         jetzt: float | None = None) -> int:
    """Verwaiste Reste (`.eingang-<16 hex>`, `.entfernt-<16 hex>`; reguläre Datei, seit
    EINGANG_MAX_ALTER nicht beschrieben) löschen; `rekursiv`: in allen Projektordnern unter der
    Wurzel. Folgt keinen Symlinks. Gibt die Zahl gelöschter Dateien zurück; Fehler einzelner
    Einträge übergeht es."""
    grenze = (time.time() if jetzt is None else jetzt) - EINGANG_MAX_ALTER
    try:
        if not stat.S_ISDIR(ordner.lstat().st_mode):
            return 0
        eintraege = list(os.scandir(ordner))
    except OSError:
        return 0
    weg = 0
    for e in eintraege:
        try:
            if rekursiv and e.is_dir(follow_symlinks=False):
                weg += eingaenge_aufraeumen(Path(e.path), jetzt=jetzt)
            elif REST_RE.fullmatch(e.name):
                st = e.stat(follow_symlinks=False)
                if stat.S_ISREG(st.st_mode) and st.st_mtime < grenze:
                    os.unlink(e.path)
                    weg += 1
        except OSError:
            continue
    return weg


@dataclass(frozen=True)
class Empfangen:
    tmp: Path
    groesse: int
    sha256: str
    kopf: bytes


def _weg(pfad: Path) -> None:
    try:
        os.unlink(pfad)
    except FileNotFoundError:
        pass


def _schreiben(fd: int, daten: bytes | bytearray | memoryview) -> None:
    """Ganz schreiben (os.write darf kürzer schreiben als verlangt)."""
    mv = memoryview(daten)
    while mv:
        n = os.write(fd, mv)
        mv = mv[n:]


def _block(fd: int, h: Any, daten: bytes | bytearray, ordner: Path) -> None:
    """Ein Block: hashen, schreiben, danach die Reserve prüfen (läuft im Threadpool)."""
    h.update(daten)
    _schreiben(fd, daten)
    reserve_pruefen(ordner)


async def empfangen(strom: AsyncIterator[bytes], ordner: Path) -> Empfangen:
    """Körper in eine neue Datei im Projektordner streamen (O_EXCL, ohne Symlink), höchstens
    MAX_BYTES. Geschrieben wird je BLOCK_BYTES im Threadpool, danach die Reserve geprüft; bei
    Fehler (auch Abbruch der Verbindung) ist die Datei wieder weg."""
    grenze = MAX_BYTES
    tmp = ordner / f".eingang-{secrets.token_hex(8)}"
    fd = os.open(tmp, _NEU, 0o600)
    h = hashlib.sha256()
    groesse = 0
    kopf = b""
    puffer = bytearray()
    try:
        async for stueck in strom:
            groesse += len(stueck)
            if groesse > grenze:
                raise DokumentFehler(ZU_GROSS, 413)
            if len(kopf) < KOPF_BYTES:
                kopf = (kopf + stueck)[:KOPF_BYTES]
            puffer += stueck
            if len(puffer) >= BLOCK_BYTES:
                daten, puffer = bytes(puffer), bytearray()
                await run_in_threadpool(_block, fd, h, daten, ordner)
        if groesse == 0:
            raise DokumentFehler(LEER)
        if puffer:
            await run_in_threadpool(_block, fd, h, bytes(puffer), ordner)
    except BaseException:
        os.close(fd)
        _weg(tmp)
        raise
    os.close(fd)
    return Empfangen(tmp, groesse, h.hexdigest(), kopf)


def datei_einlesen(quelle: Path, ordner: Path) -> Empfangen:
    """Für die Kommandozeile: reguläre Datei ohne Symlink-Folgen in den Projektordner kopieren."""
    fq = os.open(quelle, _LESEN)
    tmp = ordner / f".eingang-{secrets.token_hex(8)}"
    try:
        st = os.fstat(fq)
        if not stat.S_ISREG(st.st_mode):
            raise DokumentFehler("Nur reguläre Dateien.")
        fz = os.open(tmp, _NEU, 0o600)
        h = hashlib.sha256()
        n = 0
        kopf = b""
        try:
            while block := os.read(fq, BLOCK_BYTES):
                n += len(block)
                if n > MAX_BYTES:
                    raise DokumentFehler(ZU_GROSS, 413)
                if len(kopf) < KOPF_BYTES:
                    kopf = (kopf + block)[:KOPF_BYTES]
                _block(fz, h, block, ordner)
            if n == 0:
                raise DokumentFehler(LEER)
        except BaseException:
            os.close(fz)
            _weg(tmp)
            raise
        os.close(fz)
    finally:
        os.close(fq)
    return Empfangen(tmp, n, h.hexdigest(), kopf)


def dateipfad(wurzel: Path, pid: str, sha: str, typ: str) -> Path:
    return wurzel / pid / f"{sha}.{TYPEN[typ][1]}"


def ablage_pfad(wurzel: Path, pid: str, sha: str, typ: str) -> Path | None:
    """Pfad einer abgelegten Datei, wenn Ordner und Datei echt (kein Symlink) sind und ihr Name
    zum Hash passt."""
    if not SHA_RE.fullmatch(sha) or typ not in TYPEN:
        return None
    try:
        if not stat.S_ISDIR((wurzel / pid).lstat().st_mode):
            return None
        p = dateipfad(wurzel, pid, sha, typ)
        st = p.lstat()
    except OSError:
        return None
    return p if stat.S_ISREG(st.st_mode) else None


# --- Datenbank -----------------------------------------------------------------------------------

def zeile_json(r: sqlite3.Row) -> dict[str, Any]:
    return {"id": r["id"], "titel": r["titel"], "dateiname": r["name"], "typ": r["typ"],
            "medientyp": TYPEN[str(r["typ"])][0], "groesse": int(r["groesse"]),
            "sha256": r["sha256"], "erstelltVon": r["erstellt_von"],
            "erstelltVonName": r["nutzer_name"], "erstelltAm": int(r["erstellt_am"])}


_SELECT = ("SELECT d.*, u.name AS nutzer_name FROM dokumente d"
           " LEFT JOIN users u ON u.id = d.erstellt_von")


def liste(conn: sqlite3.Connection, pid: str) -> list[dict[str, Any]]:
    """Nicht entfernte Dokumente eines Projekts, neueste zuerst."""
    return [zeile_json(r) for r in conn.execute(
        _SELECT + " WHERE d.project_id=? AND d.entfernt_am IS NULL"
        " ORDER BY d.erstellt_am DESC, d.id", (pid,))]


def lesen(conn: sqlite3.Connection, pid: str, did: str) -> sqlite3.Row | None:
    if not ID_RE.fullmatch(did):
        return None
    r: sqlite3.Row | None = conn.execute(
        _SELECT + " WHERE d.id=? AND d.project_id=? AND d.entfernt_am IS NULL",
        (did, pid)).fetchone()
    return r


def belegt(conn: sqlite3.Connection, pid: str) -> tuple[int, int]:
    """(Bytes, Anzahl) der nicht entfernten Dokumente — Grundlage von Quote und Höchstzahl."""
    r = conn.execute("SELECT COALESCE(SUM(groesse), 0), COUNT(*) FROM dokumente WHERE"
                     " project_id=? AND entfernt_am IS NULL", (pid,)).fetchone()
    return int(r[0]), int(r[1])


def grenzen_pruefen(conn: sqlite3.Connection, pid: str, groesse: int, quote: int) -> None:
    bytes_, anzahl = belegt(conn, pid)
    if anzahl >= JE_PROJEKT_MAX:
        raise DokumentFehler(ZU_VIELE, 422)
    if bytes_ + groesse > quote:
        raise DokumentFehler(QUOTE, 507)


def _genutzt(conn: sqlite3.Connection, pid: str, sha: str, typ: str,
             ausser: str | None = None) -> bool:
    """Nutzt eine nicht entfernte Zeile (außer `ausser`) die Datei? Nur unter der Schreibsperre
    (in `transaktion`) aussagekräftig — sonst kann ein paralleles Ablegen dazwischenkommen."""
    return conn.execute("SELECT 1 FROM dokumente WHERE project_id=? AND sha256=? AND typ=? AND"
                        " entfernt_am IS NULL AND id IS NOT ?",
                        (pid, sha, typ, ausser)).fetchone() is not None


def _commit_gescheitert(conn: sqlite3.Connection, pid: str, sha: str, typ: str, did: str,
                        ziel: Path) -> None:
    """Aufräumen nach gescheitertem COMMIT von `ablegen` (`transaktion` führt ihn außerhalb des
    inneren `try` aus). SQLite lässt die Transaktion je nach Fehler offen (etwa SQLITE_BUSY) oder
    hat sie schon zurückgerollt; sie wird beendet und die Datei unter einer neuen Schreibsperre
    entfernt, wenn keine aktive Zeile sie nutzt. Fehler hier bleiben stumm, damit der des
    COMMIT sichtbar bleibt; eine dann verbliebene Datei ist nur Platz, kein Zugriffsweg."""
    from .db import transaktion

    with suppress(sqlite3.Error, OSError):
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        with transaktion(conn):
            # Ohne Ausschluss der eigenen Zeile: Kam der Fehler doch erst nach einem gelungenen
            # COMMIT, hält die gespeicherte Zeile ihre Datei fest.
            if not _genutzt(conn, pid, sha, typ):
                _weg(ziel)


def ablegen(conn: sqlite3.Connection, wurzel: Path, pid: str, e: Empfangen, typ: str, *,
            titel: str | None, name: str | None, quote: int, nutzer_id: int | None, kanal: str,
            token_name: str | None, now: int) -> dict[str, Any]:
    """Eingang unter Hash ablegen und Zeile + Ereignis `dokument.abgelegt` schreiben (eine
    Transaktion). Scheitert die Datenbank, bleibt keine Datei liegen, die keine Zeile nutzt;
    entschieden und gelöscht wird das noch unter der Schreibsperre (vor dem ROLLBACK), damit ein
    paralleles Ablegen derselben Datei sie nicht verliert. `titel` None → „Dokument <id8>“."""
    from .db import transaktion

    did = neue_id()
    titel = titel or f"Dokument {did[:8]}"
    ziel = dateipfad(wurzel, pid, e.sha256, typ)
    abgelegt = False  # Block durchgelaufen: ein Fehler danach kommt aus dem COMMIT
    try:
        with transaktion(conn):
            try:
                grenzen_pruefen(conn, pid, e.groesse, quote)
                os.replace(e.tmp, ziel)
                conn.execute(
                    "INSERT INTO dokumente (id, project_id, titel, name, typ, groesse, sha256,"
                    " erstellt_von, erstellt_am) VALUES (?,?,?,?,?,?,?,?,?)",
                    (did, pid, titel, name, typ, e.groesse, e.sha256, nutzer_id, now))
                protokoll.ereignis(
                    conn, kanal=kanal, art="dokument.abgelegt", nutzer_id=nutzer_id,
                    project_id=pid, objekt_id=did,
                    nachher={"titel": titel, "typ": typ, "groesse": e.groesse,
                             "sha256": e.sha256},
                    token_name=token_name, now=now)
            except BaseException:
                # Noch unter der Sperre: die eigene (gleich zurückgerollte) Zeile zählt nicht.
                if not _genutzt(conn, pid, e.sha256, typ, ausser=did):
                    _weg(ziel)
                raise
            abgelegt = True
    except BaseException:
        _weg(e.tmp)
        if abgelegt:
            _commit_gescheitert(conn, pid, e.sha256, typ, did, ziel)
        raise
    r = lesen(conn, pid, did)
    if r is None:  # pragma: no cover - eben geschrieben
        raise RuntimeError("Dokument verschwunden")
    return zeile_json(r)


def entfernen(conn: sqlite3.Connection, wurzel: Path, pid: str, did: str, *,
              nutzer_id: int | None, kanal: str, token_name: str | None, now: int) -> bool:
    """Weich entfernen (`entfernt_am`), Ereignis `dokument.entfernt`; die Datei wird gelöscht,
    wenn keine andere nicht entfernte Zeile des Projekts sie nutzt. False = gibt es nicht.

    Prüfen und Löschen laufen unter der Schreibsperre: Die Datei wird vor dem COMMIT beiseite
    gelegt (`.entfernt-*`), scheitert der COMMIT, kommt sie zurück; danach wird sie gelöscht.
    Ein paralleles Ablegen derselben Datei wartet auf die Sperre und legt sie dann neu ab."""
    from .db import transaktion

    beiseite: tuple[Path, Path] | None = None
    try:
        with transaktion(conn):
            r = lesen(conn, pid, did)
            if r is None:
                return False
            conn.execute("UPDATE dokumente SET entfernt_am=? WHERE id=?", (now, did))
            protokoll.ereignis(
                conn, kanal=kanal, art="dokument.entfernt", nutzer_id=nutzer_id, project_id=pid,
                objekt_id=did, vorher={"titel": r["titel"], "typ": r["typ"],
                                       "groesse": int(r["groesse"]), "sha256": r["sha256"]},
                token_name=token_name, now=now)
            sha, typ = str(r["sha256"]), str(r["typ"])
            if not _genutzt(conn, pid, sha, typ):
                p = ablage_pfad(wurzel, pid, sha, typ)
                if p is not None:
                    grab = p.with_name(f".entfernt-{secrets.token_hex(8)}")
                    os.replace(p, grab)
                    beiseite = (p, grab)
                    # Frische mtime: sonst hielte das Aufräumen (älter als EINGANG_MAX_ALTER)
                    # die beiseitegelegte Datei eines alten Dokuments sofort für verwaist.
                    os.utime(grab)
    except BaseException:
        if beiseite is not None:
            try:
                os.replace(beiseite[1], beiseite[0])
            except FileNotFoundError:
                pass  # der ursprüngliche Fehler soll sichtbar bleiben
        raise
    if beiseite is not None:
        _weg(beiseite[1])
    return True
