"""sRGB-Übertragungskurve (IEC 61966-2-1), exakt, nicht als Gamma 2,2 genähert.

Vereinbarung im Import: ``Mesh.colors`` ist sRGB-kodiert in [0, 1] — so liefern PLY/OBJ ihre
Vertexfarben, so liest die Punktwolke ihre Farben. Linear ist nur ``COLOR_0`` im glTF, weil die
glTF-2.0-Spezifikation COLOR_n als lineare Farbe festlegt (three.js GLTFLoader liest es als
``srgb-linear``). Umgerechnet wird deshalb genau an der glTF-Grenze: beim Lesen linear → sRGB,
beim Schreiben sRGB → linear.
"""

from __future__ import annotations

import numpy as np


def srgb_to_linear(rgb: np.ndarray) -> np.ndarray:
    rgb = np.asarray(rgb, dtype=np.float64)
    hoch = ((np.maximum(rgb, 0.04045) + 0.055) / 1.055) ** 2.4
    return np.where(rgb <= 0.04045, rgb / 12.92, hoch)


def linear_to_srgb(rgb: np.ndarray) -> np.ndarray:
    rgb = np.asarray(rgb, dtype=np.float64)
    return np.where(
        rgb <= 0.0031308, rgb * 12.92, 1.055 * np.maximum(rgb, 0.0031308) ** (1 / 2.4) - 0.055
    )


def color_0_unorm16(srgb: np.ndarray) -> np.ndarray:
    """sRGB [0, 1] → lineares COLOR_0 als normalisiertes uint16 RGBA (Alpha deckend).

    16 statt 8 Bit: linear in 8 Bit blieben nur 183 der 256 sRGB-Stufen unterscheidbar (dunkle
    Töne zerfielen in Stufen, Fehler bis 6 Stufen). Der kleinste lineare Abstand zweier
    8-Bit-sRGB-Stufen ist 1/255/12,92 ≈ 3,0e-4, rund 20 Schritte in 16 Bit — der Rückweg auf
    8-Bit-sRGB ist verlustfrei.
    VEC4 statt VEC3: glTF verlangt für Vertexattribute eine Schrittweite in Vielfachen von 4 Byte,
    VEC3 uint16 belegte ohnehin 8 Byte.
    """
    out = np.full((len(srgb), 4), 65535, dtype="<u2")
    out[:, :3] = np.rint(srgb_to_linear(np.clip(srgb[:, :3], 0, 1)) * 65535)
    return out
