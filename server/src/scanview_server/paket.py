"""Paketinhalt für Agenten (`paket_lesen`): Ebenen, Koordinaten- und
Höhensystem, Zweithöhe, Punktklassen, Anzahlen — ohne Bilder und ohne Punktdaten.

Gelesen wird `project.json` des Pakets wie im Katalog (gleiche Größengrenze). Orientierte Fotos
und Panoramen erscheinen nur, wenn die Rolle sie auch laden dürfte (freigabe.py): ohne aktive
Freigabe fehlt die Ebene für Betrachter und Rückmelder ganz, wie `/api/authz` die Dateien sperrt.

2D-Ansichten (experimentell, `ansichten2d`): Orthofotos und Pläne aus `ansichten2d.json` neben
project.json, nur Titel, Art, Größe und Maßstab — keine Kachelpfade, keine Herkunft (SHA). Pläne
erscheinen für jede Projektrolle; Orthofotos liegen hinter der Freigabe wie Fotos (F20) und fehlen
für Betrachter und Rückmelder, solange sie nicht freigegeben sind. Ein fehlender, zu großer oder
kaputter Deskriptor ergibt eine leere bzw. gekürzte Liste, nie einen Fehler der ganzen Abfrage.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from . import ansichten2d as _ansichten2d
from . import genauigkeit, koordinaten
from .katalog import MAX_PROJECT_JSON, PaketFehler

# Felder je Ebenenart, die ein Agent zum Verstehen braucht (keine URLs, keine Herkunftspfade).
_FELDER = {
    "pointcloud": ("pointCount", "boundsWorld", "attributes", "classes"),
    "mesh": ("boundsWorld",),
    "mesh-tiles": ("boundsWorld", "triangleCount", "crs", "heightSystem"),
    "splats": ("format", "chunkCount", "lodMethod", "boundsWorld", "splatCount",
               "frameCheck", "alignment", "shDegree"),
    "panoramas": ("count",),
    "images": ("count",),
}


def uebersicht(paket: Path, *, fotos_sichtbar: bool, panos_sichtbar: bool = True,
               orthofotos_sichtbar: bool = True) -> dict[str, Any]:
    datei = paket / "project.json"
    if datei.stat().st_size > MAX_PROJECT_JSON:
        raise PaketFehler("project.json zu groß")
    try:
        m: Any = json.loads(datei.read_text(encoding="utf-8"))
    except (OSError, ValueError) as fehler:
        raise PaketFehler(f"project.json nicht lesbar: {fehler}") from fehler
    if not isinstance(m, dict) or m.get("schemaVersion") != 2:
        raise PaketFehler("project.json ist kein Schema-2-Paket")
    f_roh = m.get("frame")
    frame: dict[str, Any] = f_roh if isinstance(f_roh, dict) else {}
    c_roh = frame.get("crs")
    crs: dict[str, Any] = c_roh if isinstance(c_roh, dict) else {}
    roh = m.get("layers")
    layers: list[Any] = roh if isinstance(roh, list) else []
    ebenen: list[dict[str, Any]] = []
    for e in layers:
        if not isinstance(e, dict) or not isinstance(e.get("id"), str):
            continue
        art = e.get("kind")
        if (art == "images" and not fotos_sichtbar) or (art == "panoramas"
                                                       and not panos_sichtbar):
            continue
        titel = e.get("title")
        eintrag: dict[str, Any] = {"id": e["id"], "art": art,
                                   "titel": titel if isinstance(titel, str) else e["id"]}
        for f in _FELDER.get(str(art), ()):
            if f in e:
                eintrag[f] = e[f]
        # Nur die Art der Herkunft (scan, photogrammetry, other, design = Planmodell, ADR 0019),
        # nicht die ganze provenance: ein Agent soll ein Planmodell nie für Bestand halten.
        prov = e.get("provenance")
        if isinstance(prov, dict) and isinstance(prov.get("kind"), str):
            eintrag["herkunft"] = prov["kind"]
            if prov["kind"] == "design":
                eintrag["messbar"] = False
        ebenen.append(eintrag)
    return {
        "revision": m.get("revision"),
        "einheit": koordinaten.einheit(crs),
        "hoehensystem": crs.get("verticalDatum"),
        "undulation": frame.get("undulation"),
        "ebenen": ebenen,
        "genauigkeit": [g.als_json() for g in genauigkeit.ebenen(layers)],
        "ansichten2d": ansichten2d(paket, orthofotos_sichtbar=orthofotos_sichtbar),
    }



def ansichten2d(paket: Path, *, orthofotos_sichtbar: bool = True) -> list[dict[str, Any]]:
    """Blätter aus `ansichten2d.json` (experimentell). Ungültige Einträge fallen weg; Orthofotos
    nur, wenn die Rolle sie laden dürfte (Freigabe wie Fotos, freigabe.py)."""
    return [b for b in _ansichten2d.blaetter(paket)
            if orthofotos_sichtbar or b["art"] != _ansichten2d.ORTHOFOTO]
