"""GeoJSON im Paket-KBS (3D, volle Double-Präzision), ausdrücklich kein RFC-7946-WGS84."""

from __future__ import annotations

import math
import re
from typing import Any

from . import export, genauigkeit, messarten
from .inhalte import Eintrag

KBS_HINWEIS = "Koordinaten im Paket-KBS; kein RFC-7946-WGS84."
MESSWERT_HINWEIS = ("Ungültige Altmessung: Messwerte nicht endlich oder Geometrie degeneriert; "
                   "Werte als null ausgegeben.")
WKT_HINWEIS = "Kein EPSG-Code ableitbar; crs_wkt beschreibt das Paket-KBS."


# Optionale Felder nur wenn vorhanden; Geometrie separat. Parität: web/src/geojson.ts.
# Ergänzt werden kind, herkunft, pruefstand, grundlage, hinweise und messwerte.
PROPERTY_FELDER = {
    "id", "kind", "title", "category", "note", "station", "positionSource",
    "pointSources", "areaM2", "planarityM", "angleDeg", "inclinationsDeg", "unit",
    "erfassung", "status", "zustaendig", "frist", "faden",
}


def epsg_code(wkt: str) -> str | None:
    """Nur die Wurzel-Autorität gilt: verschachtelte Ellipsoid-/Datum-IDs sind kein KBS."""
    direkt = re.fullmatch(r"EPSG:(\d+)", wkt.strip(), re.IGNORECASE)
    if direkt:
        return direkt[1]
    tiefe = 0
    for token in re.finditer(
            r'"(?:[^"]|"")*"|\[|\]|(?:ID|AUTHORITY)\s*\[\s*"EPSG"\s*,\s*"?(\d+)"?\s*\]', wkt):
        if token[1] and tiefe == 1:
            return token[1]
        if token[0] == "[":
            tiefe += 1
        elif token[0] == "]":
            tiefe -= 1
    return None


def collection(features: list[dict[str, Any]], wkt: str | None,
               hoehensystem: str | None) -> dict[str, Any]:
    code = epsg_code(wkt or "")
    properties: dict[str, Any] = {"hoehensystem": hoehensystem,
                                  "hinweise": [KBS_HINWEIS]}
    out: dict[str, Any] = {"type": "FeatureCollection", "features": features,
                           "properties": properties}
    if code:
        out["crs"] = {"type": "name", "properties": {"name": f"urn:ogc:def:crs:EPSG::{code}"}}
    else:
        properties["crs_wkt"] = wkt
        properties["hinweise"].append(WKT_HINWEIS)
    return out


def messwerte(daten: dict[str, Any]) -> dict[str, Any]:
    einheiten = {"flaeche": "m²", "winkel": "°", "neigung1": "°", "neigung2": "°"}
    werte = export.messwerte(daten)
    return {k: {"wert": werte[k], "einheit": einheiten.get(k, "m")}
            for k in messarten.MESSWERTE_JE_ART[daten["kind"]]}


def aus_export(daten: dict[str, Any], pois: list[Eintrag], messungen: list[Eintrag],
                wkt: str | None, hoehensystem: str | None,
                ebenen: tuple[genauigkeit.EbeneGenauigkeit, ...]) -> dict[str, Any]:
    """JSON-Export wiederverwenden: insbesondere die bereits gefilterten Befund-Fäden."""
    features = []
    je_ebene = {g.id: g.hinweise for g in ebenen}
    for tabelle, eintraege in (("pois", pois), ("messungen", messungen)):
        meta = {e.id: e for e in eintraege}
        for d in daten[tabelle]:
            e = meta[d["id"]]
            poi = tabelle == "pois"
            punkte = d["position"] if poi else d["points"]
            typ = "Point" if poi else "Polygon" if d["kind"] == "area" else "LineString"
            koordinaten = [[*punkte, punkte[0]]] if typ == "Polygon" else punkte
            quellen = [d.get("positionSource")] if poi else d.get("pointSources")
            hinweise = genauigkeit.mess_hinweise(quellen, je_ebene, d.get("erfassung"))
            if not poi:
                try:
                    messarten.messwerte(d)
                except (ValueError, OverflowError):
                    hinweise.append(MESSWERT_HINWEIS)
            props = {k: v for k, v in d.items() if k in PROPERTY_FELDER}
            for feld in ("areaM2", "planarityM", "angleDeg"):
                if isinstance(props.get(feld), int | float) and not math.isfinite(props[feld]):
                    props[feld] = None
            props.update(kind="poi" if poi else d["kind"], herkunft=e.herkunft,
                         pruefstand=e.pruefstand,
                         grundlage=daten["grundlage"][tabelle].get(e.id, "angegeben"),
                         hinweise=hinweise,
                         messwerte={} if poi else messwerte(d))
            features.append({"type": "Feature", "id": e.id, "geometry": {
                "type": typ, "coordinates": koordinaten}, "properties": props})
    return collection(features, wkt, hoehensystem)
