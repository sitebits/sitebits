"""Quellrahmen: Ähnlichkeitstransformation der Quelle in den Paketrahmen (``--quellrahmen``).

Für Quellen, die in einem anderen Achsen- oder Maßrahmen vorliegen als das Paket, etwa ein Mesh
mit y oben ohne Sidecar oder Splats aus einem lokalen Rekonstruktionsrahmen mit bekannter
Ausrichtung. Die Datei beschreibt

    p_ziel = s * R @ (A @ p) + t

mit ``A`` (Achsentausch) und ``R`` (Drehung) orthonormal mit Determinante +1, Maßstab ``s > 0`` und
Verschiebung ``t``. Erlaubt sind beliebige Drehungen (anders als ``lage``, das nur kleine
Anpassungen zulässt), aber keine Spiegelung: eine Spiegelung kehrte die Dreiecksorientierung um.

Die Transformation wirkt auf die Koordinaten, wie der Leser sie liefert (nach Einheit und der
Achse, die das Format oder ``--up`` festlegt), und vor Höhenumrechnung und Lagematrix. Sie wird in
``sourceOptions.quellrahmen`` vermerkt (mit SHA-256 der Datei und den Zahlen), damit ``verify`` sie
ohne die Datei identisch wiederholen kann.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np
from numpy.typing import NDArray

from .convert import _sha256

if TYPE_CHECKING:
    from .splat_frame import Similarity

#: Größere Dateien sind keine Rahmenbeschreibung.
MAX_BYTES = 64 * 1024
# Größter zulässiger Betrag eines Eintrags (Meter bzw. Matrixwert): 10 000 km reicht für jeden
# Projektrahmen und hält Folgeschritte (Ursprung, Rundung) weit weg von float-Überlauf.
BETRAG_MAX = 1e7
# Höchste Verschachtelung einer Liste (4x4 braucht 2).
TIEFE_MAX = 4
#: Toleranz für Orthonormalität und Determinante (wie ``lage.pruefe``).
TOLERANZ = 1e-6
#: Ein Maßstab so nah an 1 ist Rundung aus einer 4x4-Matrix, kein Maßstab.
MASSSTAB_EINS = 1e-9
#: Plausible Maßstäbe (Einheitenwechsel mm↔km liegen bei 1e±6); außerhalb ist es ein Tippfehler
#: oder eine entartete Matrix, und Subnormalzahlen fallen damit ebenfalls heraus.
MASSSTAB_MIN = 1e-6
MASSSTAB_MAX = 1e6
FELDER = {"matrix4x4", "achsentausch_A", "R", "massstab", "t", "herkunft"}
HERKUNFT_MAX = 500
EINHEIT = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]
#: Gespeicherte Gesamtmatrix gegen die aus den Teilen nachgerechnete (JSON gibt Zahlen exakt
#: zurück; die Toleranz fängt nur Rundung bei großen Versätzen ab).
KONSISTENZ_RTOL = 1e-12
KONSISTENZ_ATOL = 1e-9


@dataclass(frozen=True)
class Quellrahmen:
    achsentausch: NDArray[np.float64]
    drehung: NDArray[np.float64]
    massstab: float
    verschiebung: NDArray[np.float64]
    herkunft: str
    datei: str | None = None
    sha256: str | None = None

    @property
    def drehung_gesamt(self) -> NDArray[np.float64]:
        return np.asarray(self.drehung @ self.achsentausch, dtype=np.float64)

    def matrix4x4(self) -> NDArray[np.float64]:
        """Gesamtmatrix ``[[s·R·A, t], [0 0 0 1]]``."""
        m = np.eye(4)
        m[:3, :3] = self.massstab * self.drehung_gesamt
        m[:3, 3] = self.verschiebung
        return m

    def anwenden(self, punkte: NDArray[np.float64]) -> NDArray[np.float64]:
        p = np.asarray(punkte, dtype=np.float64)
        # Eine Nx3-Zwischenkopie weniger: Maßstab in die 3x3, Versatz an Ort und Stelle.
        out = p @ (self.massstab * self.drehung_gesamt).T
        out += self.verschiebung
        return out

    def similarity(self) -> Similarity:
        """Für ``transform_gaussians`` (dreht Quaternionen und SH mit, skaliert die Größen)."""
        from .splat_frame import Similarity

        return Similarity(self.massstab, self.drehung_gesamt, self.verschiebung.copy())

    @property
    def massstab_belegt(self) -> bool:
        """Maßstab 1 übernimmt das Maß der Quelle (ändert es nicht); jeder andere ist eine
        Annahme der Datei."""
        return self.massstab == 1.0

    def block(self) -> dict[str, Any]:
        """``sourceOptions.quellrahmen``: alles, was ``verify`` zum Wiederholen braucht.

        Bewusst ohne ``scaleVerified``: ob der Maßstab belegt ist, steht allein in
        ``provenance`` (``genauigkeit`` kann ihn später belegen); hier steht nur ``massstab``."""
        m = self.matrix4x4()
        return {
            "datei": self.datei,
            "sha256": self.sha256,
            "herkunft": self.herkunft,
            "achsentausch_A": self.achsentausch.tolist(),
            "R": self.drehung.tolist(),
            "massstab": self.massstab,
            "t": self.verschiebung.tolist(),
            "matrix4x4": m.tolist(),
            "reihenfolge": "vor Höhe und Lage",
        }


def _nur_zahlen(wert: Any, tiefe: int = 0) -> bool:
    """Verschachtelte Listen aus echten JSON-Zahlen: kein Text ("1"), kein true/false, kein null
    (``np.asarray`` wandelte Text und Wahrheitswerte stillschweigend in Zahlen). Höchstens
    ``TIEFE_MAX`` Ebenen, damit tief verschachtelte Dateien nicht in die Rekursionsgrenze laufen."""
    if isinstance(wert, list):
        return tiefe < TIEFE_MAX and all(_nur_zahlen(w, tiefe + 1) for w in wert)
    return isinstance(wert, int | float) and not isinstance(wert, bool)


def _matrix(wert: Any, form: tuple[int, ...], name: str) -> NDArray[np.float64]:
    if not isinstance(wert, list) or not _nur_zahlen(wert):
        raise ValueError(f"Quellrahmen: {name} muss aus Zahlen bestehen")
    try:
        m = np.asarray(wert, dtype=np.float64)
    except (TypeError, ValueError, OverflowError):  # ungleich lange Zeilen, riesige Ganzzahl
        raise ValueError(f"Quellrahmen: {name} muss {'x'.join(map(str, form))} sein") from None
    if m.shape != form or not np.isfinite(m).all():
        raise ValueError(f"Quellrahmen: {name} muss {'x'.join(map(str, form))} und endlich sein")
    if np.abs(m).max(initial=0.0) > BETRAG_MAX:
        raise ValueError(f"Quellrahmen: {name} enthält Werte über {BETRAG_MAX:g}")
    return m


def _drehung(m: NDArray[np.float64], name: str) -> NDArray[np.float64]:
    det = float(np.linalg.det(m))
    if not np.allclose(m.T @ m, np.eye(3), atol=TOLERANZ, rtol=0):
        raise ValueError(f"Quellrahmen: {name} ist nicht orthonormal")
    if not math.isclose(det, 1.0, abs_tol=TOLERANZ):
        raise ValueError(
            f"Quellrahmen: {name} hat Determinante {det:+.6f}; nur Drehungen (+1) zulässig, "
            "keine Spiegelung"
        )
    return m


def _massstab(wert: Any) -> float:
    if isinstance(wert, bool) or not isinstance(wert, int | float):
        raise ValueError("Quellrahmen: massstab muss eine Zahl sein")
    try:
        s = float(wert)
    except OverflowError:  # JSON-Ganzzahl jenseits von float
        s = math.inf
    if not math.isfinite(s) or not MASSSTAB_MIN <= s <= MASSSTAB_MAX:
        raise ValueError(f"Quellrahmen: massstab muss zwischen {MASSSTAB_MIN:g} und "
                         f"{MASSSTAB_MAX:g} liegen")
    return s


def _herkunft(wert: Any) -> str:
    if not isinstance(wert, str) or not wert.strip():
        raise ValueError("Quellrahmen: herkunft (Text: woher stammt die Transformation?) fehlt")
    h = wert.strip()
    if len(h) > HERKUNFT_MAX or not h.isprintable():
        raise ValueError(f"Quellrahmen: herkunft höchstens {HERKUNFT_MAX} druckbare Zeichen")
    return h


def aus_daten(daten: Any, datei: str | None = None, sha256: str | None = None) -> Quellrahmen:
    """Prüft die Beschreibung: entweder ``matrix4x4`` oder die Teile ``achsentausch_A``, ``R``,
    ``massstab``, ``t`` (fehlende Teile: Einheit bzw. 0), immer mit ``herkunft``."""
    if not isinstance(daten, dict):
        raise ValueError("Quellrahmen: JSON-Objekt erwartet")
    fremd = sorted(set(daten) - FELDER)
    if fremd:
        raise ValueError(f"Quellrahmen: unbekannte Felder {', '.join(fremd)}")
    herkunft = _herkunft(daten.get("herkunft"))
    teile = {"achsentausch_A", "R", "massstab", "t"} & set(daten)
    if "matrix4x4" in daten:
        if teile:
            raise ValueError("Quellrahmen: matrix4x4 oder Einzelteile, nicht beides")
        m = _matrix(daten["matrix4x4"], (4, 4), "matrix4x4")
        if not np.allclose(m[3], [0, 0, 0, 1], atol=1e-12, rtol=0):
            raise ValueError("Quellrahmen: letzte Zeile von matrix4x4 muss 0 0 0 1 sein")
        oben = m[:3, :3]
        with np.errstate(over="ignore", invalid="ignore"):
            det = float(np.linalg.det(oben))
        if not det > 0:
            raise ValueError(
                f"Quellrahmen: matrix4x4 hat Determinante {det:+.6g}; Spiegelung oder entartet"
            )
        # Mittlere Spaltenlänge statt Kubikwurzel der Determinante: exakt für glatte Maßstäbe.
        s = float(np.mean(np.linalg.norm(oben, axis=0)))
        if abs(s - 1) <= MASSSTAB_EINS:
            s = 1.0
        s = _massstab(s)
        return Quellrahmen(np.eye(3), _drehung(oben / s, "matrix4x4 (ohne Maßstab)"),
                           s, m[:3, 3].copy(), herkunft, datei, sha256)
    if not teile:
        raise ValueError("Quellrahmen: matrix4x4 oder mindestens eines von achsentausch_A, R, "
                         "massstab, t angeben")
    a = _drehung(_matrix(daten.get("achsentausch_A", EINHEIT), (3, 3), "achsentausch_A"),
                 "achsentausch_A")
    r = _drehung(_matrix(daten.get("R", EINHEIT), (3, 3), "R"), "R")
    s = _massstab(daten.get("massstab", 1.0))
    t = _matrix(daten.get("t", [0.0, 0.0, 0.0]), (3,), "t")
    return Quellrahmen(a, r, s, t, herkunft, datei, sha256)


def lies(pfad: Path) -> Quellrahmen:
    """Datei lesen und prüfen; vermerkt Name und SHA-256."""
    try:
        zu_gross = pfad.stat().st_size > MAX_BYTES
        if not zu_gross:
            daten = json.loads(pfad.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError) as exc:  # auch Ganzzahlen über der Ziffern-Grenze
        # von int() und tief verschachtelte Listen
        raise ValueError(f"Quellrahmen {pfad.name} nicht lesbar ({type(exc).__name__})") from None
    if zu_gross:
        raise ValueError(f"Quellrahmen {pfad.name}: größer als {MAX_BYTES // 1024} KiB")
    return aus_daten(daten, pfad.name, _sha256(pfad))


def lies_optional(pfad: Path | None) -> Quellrahmen | None:
    return None if pfad is None else lies(pfad)


def up_ausschliessen(up: str | None, pfad: Path | None) -> None:
    """``up`` und Quellrahmen legen beide die Achsen fest: nur eines von beiden."""
    if up is not None and pfad is not None:
        raise ValueError("--up und --quellrahmen nicht zusammen: die Achsen legt dann der "
                         "Quellrahmen fest")


def aus_optionen(optionen: dict[str, Any]) -> Quellrahmen | None:
    """Vermerkten Block für ``verify`` wieder einlesen (gleiche Prüfung wie die Datei).

    Angewandt werden die Teile; die mitgespeicherte ``matrix4x4`` muss zu ``s·R·A`` und ``t``
    passen, sonst ist der Block in sich widersprüchlich (von Hand geändert) und wird abgelehnt."""
    block = optionen.get("quellrahmen")
    if block is None:
        return None
    if not isinstance(block, dict):
        raise ValueError("sourceOptions.quellrahmen ungültig")
    rahmen = aus_daten(
        {k: block[k] for k in ("achsentausch_A", "R", "massstab", "t", "herkunft") if k in block},
        block.get("datei"), block.get("sha256"),
    )
    gespeichert = _matrix(block.get("matrix4x4"), (4, 4), "sourceOptions.quellrahmen.matrix4x4")
    if not np.allclose(gespeichert, rahmen.matrix4x4(), rtol=KONSISTENZ_RTOL,
                       atol=KONSISTENZ_ATOL):
        raise ValueError("sourceOptions.quellrahmen: matrix4x4 passt nicht zu massstab · R · "
                         "achsentausch_A und t")
    return rahmen
