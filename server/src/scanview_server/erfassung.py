"""VR-Erfassung: RMS der Zieltreffer in Weltmetern, kein Genauigkeitsversprechen."""
import math
from typing import Any

from .web import Ungueltig

MAX_ZEIGEUNSICHERHEIT_M = 0.05  # Ungemessener Startwert, Spiegel web/src/erfassung.ts.
SPALTEN = ("Erfassung", "Zeigeunsicherheit je Punkt [m]", "Erfassungsmaßstab")


def pruefen(roh: Any, anzahl: int) -> dict[str, Any]:
    if (not isinstance(roh, dict)
            or set(roh) != {"art", "zeigeunsicherheitM", "massstab"}
            or roh["art"] != "vr" or type(roh["massstab"]) is not int
            or roh["massstab"] not in (1, 100)):
        raise Ungueltig("Ungültige VR-Erfassung (art, zeigeunsicherheitM, massstab).")
    werte = roh["zeigeunsicherheitM"]
    if (not isinstance(werte, list) or len(werte) != anzahl
            or any(not isinstance(x, int | float) or isinstance(x, bool)
                   or not 0 <= x <= MAX_ZEIGEUNSICHERHEIT_M * roh["massstab"]
                   or not math.isfinite(x)
                   for x in werte)):
        raise Ungueltig("Zeigeunsicherheit: je Punkt eine endliche Zahl "
                        "von 0 bis 0,05 mal massstab Weltmeter.")
    return {"art": "vr", "massstab": roh["massstab"], "zeigeunsicherheitM": list(werte)}


def kanal_pruefen(daten: dict[str, Any], kanal: str) -> None:
    # web stammt aus der Sitzungs-/Token-Authentifizierung, nie aus dem Request-Body.
    # Kein dict (leerer/kaputter PATCH): die Prüfung danach meldet „Keine Änderung angegeben.“
    if isinstance(daten, dict) and "erfassung" in daten and kanal != "web":
        raise Ungueltig("VR-Erfassung kann nur eine Viewer-Sitzung setzen, kein Token.")


def spalten(daten: dict[str, Any]) -> list[str]:
    e = daten.get("erfassung")
    if e is None:
        return ["", "", ""]
    return ["in VR gemessen", " | ".join(str(x).replace(".", ",")
            for x in e["zeigeunsicherheitM"]), f"1:{e['massstab']}"]
