"""2D-Ansichten (experimentell): Leser für `ansichten2d.json` neben project.json.

Eine Regel für alle Stellen, die wissen müssen, ob ein Paket 2D-Blätter hat: Schalter der
Projektkarte (katalog.py), Liste für Agenten (paket.py), Dateiliste der Orthofoto-Freigabe
(freigabe.py). Die Prüfung eines Blatts entspricht der des Browsers (`web/src/plan/deskriptor.ts`,
`leseDeskriptor`), damit Projektkarte, Viewer-Menü und Seite `/plan` dieselben Blätter zählen.

Kachelordner je Art (scanview_import/ansicht2d.py): Pläne unter `ansichten2d/<id>/`, Orthofotos
unter `orthofotos/<id>/`. Orthofotos können Personen und Kennzeichen zeigen und liegen deshalb
hinter der Freigabe (F20, `freigabe.ebene_von`: jedes erste Segment, das mit „ortho“ beginnt);
der Ordner macht das an der reinen Pfadprüfung fest, ohne den Deskriptor im heißen Pfad von
`/api/authz` zu lesen. Der Deskriptor selbst enthält keine Pixel und bleibt für jede Projektrolle
lesbar.
"""
from __future__ import annotations

import json
import logging
import math
import re
from pathlib import Path
from typing import Any, TypeGuard

log = logging.getLogger("scanview.ansichten2d")

DATEI = "ansichten2d.json"
HINWEIS = "views2d"
MAX_JSON = 1024 * 1024
MAX_BLAETTER = 500
KACHEL = 256
MAX_STUFEN = 32
ORTHOFOTO = "orthophoto"
PLAN = "plan"
#: Kachelordner je Art (erstes Pfadsegment im Paket).
ORDNER = {PLAN: "ansichten2d", ORTHOFOTO: "orthofotos"}
FORMATE = ("webp", "jpg", "png")
_ID = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")


class DeskriptorFehler(ValueError):
    """Deskriptor vorhanden, aber nicht lesbar oder nicht formatVersion 1 (ohne Pfade)."""


def _ganz_pos(x: Any) -> TypeGuard[int | float]:
    """Ganze Zahl > 0 wie `Number.isSafeInteger` im Browser (JSON kennt 2 und 2.0 gleich)."""
    if isinstance(x, bool) or not isinstance(x, int | float):
        return False
    return (isinstance(x, int) or (math.isfinite(x) and x.is_integer())) and 0 < x <= 2**53 - 1


def _pos_zahl(x: Any) -> bool:
    return (isinstance(x, int | float) and not isinstance(x, bool) and math.isfinite(x)
            and x > 0)


def stufen(breite: int, hoehe: int) -> int:
    """Wie der Import: bis die lange Kante auf z = 0 höchstens eine Kachel füllt."""
    n, lang = 1, max(breite, hoehe)
    while lang > KACHEL * 2 ** (n - 1) and n <= MAX_STUFEN:
        n += 1
    return n


def blatt(v: Any) -> dict[str, Any] | None:
    """Ein geprüftes Blatt (Felder für Agenten), oder None, wenn der Eintrag ungültig ist."""
    if not isinstance(v, dict):
        return None
    vid, titel, art, b, h = v.get("id"), v.get("title"), v.get("kind"), v.get("widthPx"), v.get(
        "heightPx")
    t = v.get("tiles")
    if not (isinstance(vid, str) and _ID.fullmatch(vid) and isinstance(titel, str)
            and titel.strip() and len(titel) <= 200 and art in ORDNER
            and _ganz_pos(b) and _ganz_pos(h) and isinstance(t, dict)):
        return None
    lv, res, anzahl = t.get("levels"), t.get("resolutions"), t.get("count")
    if not (_ganz_pos(lv) and _ganz_pos(anzahl)):
        return None
    levels = int(lv)
    if (t.get("scheme") != "xyz-pixel" or t.get("tileSizePx") != KACHEL
            or t.get("format") not in FORMATE
            or levels > MAX_STUFEN or levels != stufen(int(b), int(h))
            or not isinstance(res, list) or len(res) != levels
            or any(isinstance(r, bool) or not isinstance(r, int | float)
                   or r != 2 ** (levels - 1 - z) for z, r in enumerate(res))):
        return None
    skala, pxm = v.get("scale"), v.get("pxPerM")
    massstab = None
    if skala is not None:
        if not (isinstance(skala, dict) and _pos_zahl(skala.get("denominator"))
                and _pos_zahl(skala.get("dpi"))):
            return None
        massstab = {"n": skala["denominator"], "dpi": skala["dpi"]}
    if pxm is not None and not _pos_zahl(pxm):
        return None
    return {"id": vid, "titel": titel.strip(), "art": art, "breitePx": int(b), "hoehePx": int(h),
            "pxProM": pxm, "massstab": massstab, "stufen": levels, "kacheln": int(anzahl)}


def lesen(paket: Path) -> list[dict[str, Any]] | None:
    """Geprüfte Blätter; None, wenn es keinen Deskriptor gibt. Doppelte und ungültige Einträge
    fallen weg. Wirft DeskriptorFehler, wenn er da, aber unbrauchbar ist (fail closed für die
    Freigabe; die Liste für Agenten macht daraus eine leere Liste)."""
    datei = paket / DATEI
    try:
        if not datei.exists() and not datei.is_symlink():
            return None
        if datei.is_symlink() or not datei.is_file():
            raise DeskriptorFehler(f"{DATEI} ist keine reguläre Datei")
        if datei.stat().st_size > MAX_JSON:
            raise DeskriptorFehler(f"{DATEI} zu groß")
        d: Any = json.loads(datei.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError) as fehler:
        if isinstance(fehler, DeskriptorFehler):
            raise
        raise DeskriptorFehler(f"{DATEI} nicht lesbar") from fehler
    if not isinstance(d, dict) or d.get("formatVersion") != 1 or not isinstance(
            d.get("views"), list):
        raise DeskriptorFehler(f"{DATEI}: formatVersion 1 mit views erwartet")
    aus: list[dict[str, Any]] = []
    ids: set[str] = set()
    for v in d["views"][:MAX_BLAETTER]:
        a = blatt(v)
        if a is not None and a["id"] not in ids:
            ids.add(a["id"])
            aus.append(a)
    return aus


def blaetter(paket: Path) -> list[dict[str, Any]]:
    """Wie `lesen`, aber nie ein Fehler: fehlend oder kaputt ergibt eine leere Liste."""
    try:
        return lesen(paket) or []
    except DeskriptorFehler as fehler:
        log.warning("Paket %s: %s", paket.name, fehler)
        return []


def hinweis_gueltig(manifest: dict[str, Any]) -> bool:
    """Hinweis `views2d: {url: "ansichten2d.json", count ≥ 1}` in project.json (wie
    `parseViews2d` im Viewer)."""
    h = manifest.get(HINWEIS)
    return isinstance(h, dict) and h.get("url") == DATEI and _ganz_pos(h.get("count"))


def link_zeigen(paket: Path, manifest: dict[str, Any]) -> bool:
    """Regel für den Link „2D-Ansichten“ (Projektkarte und Viewer-Menü, `planLinks` in
    web/src/plan/link.ts): gültiger Hinweis in project.json und ein gültiger Deskriptor mit
    mindestens einem Blatt — unabhängig von der Rolle (nicht freigegebene Orthofotos zeigt `/plan`
    als „noch nicht freigegeben“)."""
    return hinweis_gueltig(manifest) and bool(blaetter(paket))
