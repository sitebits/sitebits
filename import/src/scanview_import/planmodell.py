"""Planmodell (Soll-Geometrie, etwa aus BIM/IFC) als gekennzeichnete Mesh-Ebene einhängen.

Vertrag mit dem Viewer: ``kind: mesh``, ``format: gltf``, ``provenance.kind: "design"``,
``frameCheck: {"declared": true, "reason": …}``, nie messbar. Ein Planmodell deckt per Definition
nicht am Bestand: Es gibt keine Deckungsprüfung gegen die Wolke, der Rahmen ist erklärt. Ein
grobes Hüllentor schützt nur vor falschem Rahmen oder falscher Einheit (Meter statt Millimeter,
anderes CRS): Das Planmodell muss im Paketbereich liegen.

Die Lagematrix der Wolke (``sourceOptions.lage``) wirkt hier nicht: Sie passt die Messung an die
Referenz (etwa LoD2/DGM1) an, ein Planmodell liegt bereits im Ziel-CRS. Höhenumrechnung wie bei
``add`` (``--quell-hoehensystem``), Einheit aus ``--unit`` bzw. Format.

Darstellung: Durchsichtigkeit aus glTF (``alphaMode: BLEND``) bleibt erhalten; Quellen ohne Farbe
und Material (OBJ ohne Textur, PLY/STL ohne Farben) werden kühl blaugrau oder in ``planfarbe``
eingefärbt, alle Nicht-glTF-Quellen bekommen die Deckkraft ``deckkraft`` (Standard 0,35), damit
der Bestand durchscheint. Beides steht in ``sourceOptions.planmodell``; ``verify`` wendet es auf
die Quelle erneut an.
"""

from __future__ import annotations

import copy
import json
import os
import re
import shutil
import tempfile
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np

from .manifest_io import origin_of, read_manifest
from .mesh_convert import (
    MOBIL_DREIECKE,
    _add_hoehe,
    _mesh_hoehe,
    _mesh_quellrahmen,
    _options,
    _quellvermerke,
    ebenen_ordner,
    ebenen_titel,
    prepare_layer,
    quellrahmen_vermerken,
)
from .mesh_source import Mesh, read_mesh
from .point_source import _same_crs
from .quellrahmen import lies_optional, up_ausschliessen

PLAN_EBENE = "planmodell"
#: Kühles Blaugrau: hebt sich von Wolke und Scan-Mesh (meist warme Erd-/Steintöne) ab, ohne eine
#: Bedeutung zu behaupten. Zuerst hellgrau #D0D0D0 mit Deckkraft 0,6: über dem Bestand wirkte das
#: fast deckend weiß und verdeckte die Aufnahme. Schon gebaute Pakete behalten ihren Vermerk.
PLAN_FARBE = "#7FA7C9"
PLAN_DECKKRAFT = 0.35
#: Hüllentor: Paketbereich plus großzügige Toleranz (mindestens 25 m bzw. die Hälfte der größten
#: Ausdehnung der Ebenenhüllen). Ein Planmodell darf über den Bestand hinausreichen (geplanter
#: Anbau), ein Faktor 1000 (mm als m) oder ein anderes CRS nicht.
PLAN_TOLERANZ_MIN_M = 25.0
PLAN_TOLERANZ_ANTEIL = 0.5
_FARBE_RE = re.compile(r"#[0-9A-Fa-f]{6}")


def ist_planmodell(lay: dict[str, Any]) -> bool:
    return (lay.get("provenance") or {}).get("kind") == "design"


def farbe(planfarbe: str | None) -> np.ndarray | None:
    """``#RRGGBB`` → RGB 0..1."""
    if planfarbe is None:
        return None
    if _FARBE_RE.fullmatch(planfarbe.strip()) is None:
        raise ValueError("--planfarbe als #RRGGBB angeben, z. B. #7FA7C9")
    h = planfarbe.strip()[1:]
    return np.array([int(h[i:i + 2], 16) for i in (0, 2, 4)], dtype=np.float64) / 255


def deckkraft_pruefen(deckkraft: float | None) -> None:
    if deckkraft is not None and not (np.isfinite(deckkraft) and 0 < deckkraft <= 1):
        raise ValueError("--deckkraft muss in (0, 1] liegen")


def darstellung(
    source: Mesh, planfarbe: str | None, deckkraft: float | None
) -> tuple[Mesh, dict[str, Any]]:
    """Farbe und Durchsichtigkeit des Planmodells festlegen; Vermerk für ``sourceOptions``."""
    rgb = farbe(planfarbe)
    deckkraft_pruefen(deckkraft)
    gltf = source.source.format in ("gltf", "glb")
    hat_farbe = source.colors is not None or any(t is not None for t in source.textures)
    if rgb is not None and (gltf or hat_farbe):
        raise ValueError(
            "--planfarbe nur für Quellen ohne Farbe und Material (OBJ ohne Textur, PLY/STL ohne "
            "Farben); glTF-Materialien bleiben"
        )
    colors = source.colors
    if gltf:
        alphas = list(source.alphas or [1.0] * len(source.textures))
        if deckkraft is not None:
            alphas = [a * deckkraft for a in alphas]
    else:
        d = PLAN_DECKKRAFT if deckkraft is None else deckkraft
        alphas = [d] * len(source.textures)
        if not hat_farbe:
            gewaehlt = rgb if rgb is not None else farbe(PLAN_FARBE)
            assert gewaehlt is not None  # PLAN_FARBE ist gültig
            colors = np.tile(gewaehlt, (len(source.positions), 1))
    vermerk = {
        "farbe": None if gltf or hat_farbe else (planfarbe or PLAN_FARBE).strip().upper(),
        "deckkraft": deckkraft if gltf else (PLAN_DECKKRAFT if deckkraft is None else deckkraft),
    }
    return replace(source, colors=colors,
                   alphas=alphas if any(a < 1 for a in alphas) else None), vermerk


def darstellung_aus_vermerk(source: Mesh, vermerk: dict[str, Any]) -> Mesh:
    """Für ``verify``: dieselbe Darstellung wie beim Einhängen aus ``sourceOptions.planmodell``."""
    gltf = source.source.format in ("gltf", "glb")
    mesh, _ = darstellung(source, None if gltf else vermerk.get("farbe"), vermerk.get("deckkraft"))
    return mesh


def planhuelle(m: dict[str, Any], positions: np.ndarray) -> dict[str, Any]:
    """Grobes Hüllentor: Planmodell in den Ebenenhüllen des Pakets plus großzügiger Toleranz."""
    from .kacheln.einhaengen import _huelle_von, ist_anker, ungedeckter_punkt

    boxen = [
        box for lay in m["layers"]
        if ist_anker(lay) and (box := _huelle_von(lay)) is not None
    ]
    if not boxen:
        raise ValueError(
            "Paket ohne Ebenenhülle (boundsWorld): Lage des Planmodells nicht prüfbar"
        )
    lo = np.min([b[0] for b in boxen], axis=0)
    hi = np.max([b[1] for b in boxen], axis=0)
    toleranz = max(PLAN_TOLERANZ_MIN_M, PLAN_TOLERANZ_ANTEIL * float(np.max(hi - lo)))
    plan = np.array([positions.min(axis=0), positions.max(axis=0)])
    punkt = ungedeckter_punkt(plan, boxen, toleranz)
    if punkt is not None:
        raise ValueError(
            f"Hüllentor Planmodell: Hülle {plan[0].round(1).tolist()} bis "
            f"{plan[1].round(1).tolist()} liegt nicht im Paketbereich "
            f"({lo.round(1).tolist()} bis {hi.round(1).tolist()}, Toleranz {toleranz:g} m), "
            f"z. B. {punkt.round(1).tolist()} außerhalb; CRS, Einheit (--unit) und Höhensystem "
            "prüfen"
        )
    return {"toleranceM": toleranz, "paketHuelle": [lo.tolist(), hi.tolist()]}


def add_planmodell(
    path: Path,
    pkg: Path,
    rahmen_erklaert: str | None,
    *,
    crs: str | None = None,
    unit: str | None = None,
    up: str | None = None,
    dreiecke: int = 1000000,
    vorschau_dreiecke: int = 200000,
    toleranz: float = 10,
    hoehe: tuple[str | None, str | None] = (None, None),
    mobil_dreiecke: int = MOBIL_DREIECKE,
    ebene: str = PLAN_EBENE,
    titel: str | None = None,
    planfarbe: str | None = None,
    deckkraft: float | None = None,
    float32_zulassen: bool = False,
    quellrahmen: Path | None = None,
) -> dict[str, Any]:
    """Planmodell als Mesh-Ebene ``layers/<ebene>`` in ein Schema-2-Paket hängen (atomar).

    ``quellrahmen`` (JSON, siehe ``quellrahmen``) wirkt wie bei ``add`` vor der Höhe und vor dem
    Hüllentor; ``verify`` wendet ihn aus ``sourceOptions.quellrahmen`` erneut an."""
    from .kacheln.einhaengen import erklaerung
    from .mesh_verify import verify_mesh

    if rahmen_erklaert is None:
        raise ValueError(
            'Planmodell braucht --rahmen-erklaert "<Begründung>": es deckt per Definition nicht '
            "am Bestand, seine Lage wird erklärt, nicht geprüft"
        )
    grund = erklaerung(rahmen_erklaert)
    ordner = ebenen_ordner(ebene)
    titel = ebenen_titel(titel)
    _options(dreiecke, vorschau_dreiecke, toleranz, mobil_dreiecke)
    up_ausschliessen(up, quellrahmen)
    farbe(planfarbe)
    deckkraft_pruefen(deckkraft)
    raw_manifest = (pkg / "project.json").read_bytes()
    original = read_manifest(pkg)
    if original.get("schemaVersion") != 2:
        raise ValueError("add benötigt Schema 2; Paket zuerst explizit migrieren")
    if any(lay.get("id") == ebene for lay in original["layers"]):
        raise ValueError(f"Ebene {ebene} existiert bereits")
    if (pkg / ordner).exists() or (pkg / ordner).is_symlink():
        raise FileExistsError(f"{ordner} existiert bereits")
    if original["frame"]["unit"] != "m":
        raise ValueError("Paketeinheit muss metrisch sein")
    quelle, ziel = _add_hoehe(hoehe, original["frame"]["crs"].get("verticalDatum"))
    quell_rahmen = lies_optional(quellrahmen)
    source = _mesh_quellrahmen(
        read_mesh(path, crs, unit, up, float32_zulassen=float32_zulassen), quell_rahmen
    )
    source = _mesh_hoehe(source, quelle, ziel)
    if not _same_crs(source.source.crs, original["frame"]["crs"]["wkt"]):
        raise ValueError("Planmodell-CRS widerspricht dem Paketrahmen (--crs)")
    source, vermerk = darstellung(source, planfarbe, deckkraft)
    tor = planhuelle(original, source.positions)
    origin = np.array(origin_of(original), dtype=np.float64)
    work = Path(tempfile.mkdtemp(prefix=".mesh-", dir=pkg))
    try:
        layer = prepare_layer(source, work, origin, dreiecke, vorschau_dreiecke,
                              toleranz / 1000, mobil_dreiecke, ebene=ebene, titel=titel)
        _quellvermerke(layer, (quelle, ziel), None, float32_zulassen)
        layer["sourceOptions"]["planmodell"] = {**vermerk, "huellentor": tor}
        layer["provenance"] = {
            "kind": "design",
            "interpolated": False,
            "scaleVerified": False,
            "scaleSource": f"unit:{source.source.unit_from}",
        }
        # Nach der Herkunft: ein Maßstab ungleich 1 vermerkt scaleSource "quellrahmen".
        quellrahmen_vermerken(layer, quell_rahmen)
        layer["frameCheck"] = {"declared": True, "reason": grund}
        manifest = copy.deepcopy(original)
        manifest["layers"].append(layer)
        # verify schreibt den Bericht selbst (layers/<ebene>/conversion-report.json).
        report = verify_mesh(path, work, source, manifest, ebene=ebene)
        if not report["ok"]:
            raise ValueError(f"Mesh-verify fehlgeschlagen: {json.dumps(report['stages'])}")
        layer["verify"]["ok"] = True
        if (pkg / "project.json").read_bytes() != raw_manifest:
            raise ValueError("Paketmanifest während add geändert; keine Veröffentlichung")
        (pkg / "layers").mkdir(exist_ok=True)
        manifest_tmp = work / "project.json"
        manifest_tmp.write_text(json.dumps(manifest, indent=2, ensure_ascii=False, allow_nan=False))
        os.rename(work / ordner, pkg / ordner)
        os.replace(manifest_tmp, pkg / "project.json")
        return manifest
    finally:
        shutil.rmtree(work)
