"""Additiver Messartenkatalog und Winkelrechnung in Paketkoordinaten."""

import math
from typing import Any

# Obergrenze wie bisher; Viewer begrenzt variable Listen zusätzlich beim Link/Transport.
MESSARTEN = {
    "distance": ("Strecke", 2, 2),
    "polyline": ("Polylinie", 2, 1000),
    "area": ("Fläche", 3, 1000),
    "height": ("Höhe", 2, 2),
    "angle": ("Winkel", 3, 3),
}
PUNKTE = {k: (lo, hi) for k, (_, lo, hi) in MESSARTEN.items()}
MESSART = {k: titel for k, (titel, _, _) in MESSARTEN.items()}
MIN_EDGE_M = 1e-4


def winkel(punkte: list[list[float]]) -> tuple[float, list[float]]:
    """Innenwinkel und signierte Schenkelneigungen vom mittleren Punkt aus (Grad).

    Lokale Double-Differenzen erhalten UTM-Präzision; atan2 bleibt auch bei 0/180° stabil.
    """
    v = [[p[i] - punkte[1][i] for i in range(3)] for p in (punkte[0], punkte[2])]
    laengen = [math.hypot(*p) for p in v]
    if any(not math.isfinite(laenge) for laenge in laengen):
        raise ValueError("Messwerte müssen endlich sein")
    if any(laenge < MIN_EDGE_M for laenge in laengen) or punkte[0] == punkte[2]:
        raise ValueError("Zwei aufeinanderfolgende Eckpunkte fallen zusammen")
    a, b = [[x / laenge for x in p] for p, laenge in zip(v, laengen, strict=True)]
    kreuz = math.hypot(a[1]*b[2]-a[2]*b[1], a[2]*b[0]-a[0]*b[2], a[0]*b[1]-a[1]*b[0])
    skalar = sum(x*y for x, y in zip(a, b, strict=True))
    return math.degrees(math.atan2(kreuz, skalar)), [
        math.degrees(math.atan2(p[2], math.hypot(p[0], p[1]))) for p in v]


MESSWERT_FELDER = ("laenge", "flaeche", "umfang", "dz", "horizontal", "schraeg", "ebenheit",
                   "winkel", "neigung1", "neigung2")
MESSWERTE_JE_ART = {
    "distance": ("laenge",), "polyline": ("laenge",),
    "height": ("dz", "horizontal", "schraeg"),
    "area": ("flaeche", "umfang", "ebenheit"),
    "angle": ("winkel", "neigung1", "neigung2"),
}


def messwerte(daten: dict[str, Any]) -> dict[str, float | None]:
    p: list[list[float]] = daten["points"]
    kind = daten["kind"]
    out: dict[str, float | None] = dict.fromkeys(MESSWERT_FELDER)
    if kind in ("distance", "polyline"):
        out["laenge"] = sum(math.dist(p[i], p[i + 1]) for i in range(len(p) - 1))
    elif kind == "height":
        a, b = p[0], p[1]
        out["dz"] = b[2] - a[2]
        out["horizontal"] = math.hypot(b[0] - a[0], b[1] - a[1])
        out["schraeg"] = math.dist(a, b)
    elif kind == "angle":
        out["winkel"], neigungen = winkel(p)
        out["neigung1"], out["neigung2"] = neigungen
    elif kind == "area":
        out["umfang"] = sum(math.dist(p[i], p[(i + 1) % len(p)]) for i in range(len(p)))
        out["flaeche"] = daten.get("areaM2")
        out["ebenheit"] = daten.get("planarityM")
    if any(v is not None and not math.isfinite(v) for v in out.values()):
        raise ValueError("Messwerte müssen endlich sein")
    return out

