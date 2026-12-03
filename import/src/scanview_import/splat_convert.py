"""Gaussian Splat nur nach Rahmenbeleg veröffentlichen; Quelle niemals überschreiben."""

from __future__ import annotations

import copy
import json
import os
import shutil
import tempfile
import warnings
from dataclasses import replace
from pathlib import Path
from typing import Any

import laspy
import numpy as np
from scipy.ndimage import binary_dilation
from scipy.spatial import cKDTree

from . import hoehen
from .convert import _sha256
from .manifest_io import cloud_of, origin_of, read_manifest
from .mesh_convert import _add_hoehe, ebenen_titel, positions_hoehe
from .point_source import _same_crs
from .quellrahmen import Quellrahmen, lies_optional
from .splat_cameras import camera_pairs, world_centers
from .splat_frame import Similarity, fit_similarity, transform_gaussians
from .splat_rad import build_rad
from .splat_source import (
    MAX_SPLATS,
    SPLAT_TITEL,
    Gaussians,
    read_gaussians,
    write_gaussians,
)
from .splat_spz import FRACTIONAL_BITS, POSITION_TOLERANCE_M, write_spz

# frameCheck der Splats: nur Oberflächen-Splats (deckend UND klein) gelten als Lagebeleg. Große oder
# unscharfe Gaussians (Himmel, Vegetation, Rand) sitzen nicht auf der Oberfläche.
MIN_OPACITY = 0.5
MAX_SCALE_M = 0.02
MIN_SPLATS = 1000
SAMPLES = 100_000
SEED = 42
# Wolke lokal dicht: alle Punkte in den 3x3x3-Nachbarzellen der gezogenen Splat-Stichprobe, damit
# Abstände unter einer Zellweite exakt sind. Über dem Budget dünnt eine geseedete Zufallsauswahl die
# vollsten Zellen gleichmäßig aus (nie nach Dateireihenfolge, COPC liefert grobe Stufen zuerst).
CLOUD_CELL_M = 0.25
CLOUD_BUDGET = 20_000_000
_CHUNK = 1_000_000
# Belegter Grundriss der Referenzwolke (symmetrisch zum Mesh-frameCheck, der nur Wolkenpunkte im
# Mesh-Grundriss misst): geprüft wird nur, wo die Referenz existiert. Oberflächen-Splats außerhalb
# der belegten 0,5-m-Zellen (nur xy) zählen als outsideReference. Mehr als 0,5 m außerhalb der
# Wolken-Höhenspanne wird nur gezählt (outsideHeight) und bleibt in der Messung. Unter einem
# Viertel Abdeckung spräche der Beleg nur für einen Bruchteil des Modells; dann lehnt der Import
# ab, statt den Rest stillschweigend ungeprüft zu veröffentlichen.
FOOTPRINT_CELL_M = 0.5
FOOTPRINT_MARGIN_CELLS = 0
HEIGHT_SLACK_M = 0.5
MIN_COVERED_FRACTION = 0.25
# --splat-qualitaet: höchster gelieferter SH-Grad (build-lod --max-sh). Gemessen an 6,19 Mio.
# Gaussians: SH2 spart 29 % der RAD-Bytes bei SSIM 0,98 gegen SH3, SH1 49 % mit sichtbarem
# Glanzverlust beim Drehen. Positionen und Blätter bleiben bei allen Stufen gleich.
SPLAT_QUALITAET = {"maximal": 3, "ausgewogen": 2, "sparsam": 1}
# 128 Mi Zellen (128 MiB) decken bei 0,5 m knapp 5,8 km x 5,8 km, mehr als SPZ (±2048 m) zulässt.
MAX_FOOTPRINT_CELLS = 2**27


def _cloud_chunks(path: Path) -> Any:
    """Wolkenpunkte blockweise (Weltkoordinaten); prüft leer, endlich und vollständig."""
    with laspy.open(path) as reader:
        size = int(reader.header.point_count)
        if size <= 0:
            raise ValueError("frameCheck: leere Punktwolke")
        seen = 0
        for chunk in reader.chunk_iterator(_CHUNK):
            xyz = np.column_stack([chunk.x, chunk.y, chunk.z]).astype(np.float64)
            seen += len(xyz)
            if not np.isfinite(xyz).all():
                raise ValueError("frameCheck: nicht-endliche Punktwolke")
            yield xyz
        if seen != size:
            raise ValueError("frameCheck: unvollständige Punktwolke")


def reference_footprint(
    path: Path, centers: np.ndarray, *, cell_m: float = FOOTPRINT_CELL_M,
    margin_cells: int = FOOTPRINT_MARGIN_CELLS, height_slack_m: float = HEIGHT_SLACK_M,
) -> tuple[np.ndarray, dict[str, Any]]:
    """Maske der Zentren im belegten xy-Grundriss der Wolke (wie beim Mesh-frameCheck).

    Bewusst ohne Höhenfilter: Er würde gerade die Splats verwerfen, deren Höhenfehler einen
    senkrechten Versatz zeigen (ein abgesenkter Boden fiele heraus, übrig blieben Wände, auf denen
    der Versatz unsichtbar ist). Splats außerhalb der Höhenspanne ± Spielraum werden nur gezählt
    (``outsideHeight``) und gehen voll in p50/p95 ein.
    Das Raster spannt nur das xy-Rechteck der Zentren auf (Speicher unabhängig von der Wolkengröße).
    """
    lo = np.floor(centers[:, :2].min(0) / cell_m).astype(np.int64) - margin_cells
    dims = np.floor(centers[:, :2].max(0) / cell_m).astype(np.int64) - lo + 1 + margin_cells
    if int(dims[0]) * int(dims[1]) > MAX_FOOTPRINT_CELLS:
        raise ValueError(
            f"frameCheck: Oberflächen-Splats spannen {dims[0] * cell_m:.0f} m x "
            f"{dims[1] * cell_m:.0f} m auf, zu groß für das Grundrissraster ({cell_m} m)"
        )
    occupied = np.zeros((int(dims[0]), int(dims[1])), dtype=bool)
    z_min, z_max = np.inf, -np.inf
    for xyz in _cloud_chunks(path):
        z_min, z_max = min(z_min, float(xyz[:, 2].min())), max(z_max, float(xyz[:, 2].max()))
        ij = np.floor(xyz[:, :2] / cell_m).astype(np.int64) - lo
        ij = ij[((ij >= 0) & (ij < dims)).all(1)]
        occupied[ij[:, 0], ij[:, 1]] = True
    cells = int(occupied.sum())
    if margin_cells > 0:
        occupied = binary_dilation(occupied, np.ones((3, 3), dtype=bool), iterations=margin_cells)
    ij = np.floor(centers[:, :2] / cell_m).astype(np.int64) - lo
    covered = occupied[ij[:, 0], ij[:, 1]]
    hoehe_aus = (centers[:, 2] < z_min - height_slack_m) | (centers[:, 2] > z_max + height_slack_m)
    return covered, {
        "outsideHeight": int((covered & hoehe_aus).sum()),
        "footprintCellM": cell_m,
        "footprintMarginCells": margin_cells,
        "footprintCells": cells,
        "cloudHeightRangeM": [z_min, z_max],
        "heightSlackM": height_slack_m,
    }


def _cap(counts: np.ndarray, budget: int) -> int:
    """Kleinste gemeinsame Obergrenze je Zelle, unter der höchstens ``budget`` Punkte bleiben."""
    c = np.sort(counts)
    kept_below = np.concatenate([[0], np.cumsum(c)[:-1]])
    # Bei Grenze c[i] bleiben kept_below[i] + c[i] * (n - i) Punkte.
    totals = kept_below + c * (len(c) - np.arange(len(c)))
    i = int(np.searchsorted(totals, budget, side="right"))
    if i == len(c):
        return int(c[-1])
    return max(1, int((budget - kept_below[i]) // (len(c) - i)))


def local_cloud(
    path: Path, samples: np.ndarray, *, cell_m: float = CLOUD_CELL_M, budget: int = CLOUD_BUDGET,
) -> tuple[np.ndarray, dict[str, Any]]:
    """Wolkenpunkte in den Nachbarzellen der Stichprobe, blockweise gelesen (Speicher ≤ Budget)."""
    lo = np.floor(samples.min(0) / cell_m).astype(np.int64) - 1
    dims = np.floor(samples.max(0) / cell_m).astype(np.int64) - lo + 2
    base = np.floor(samples / cell_m).astype(np.int64) - lo
    offsets = np.array([(i, j, k) for i in (-1, 0, 1) for j in (-1, 0, 1) for k in (-1, 0, 1)])
    cells = (base[:, None, :] + offsets[None]).reshape(-1, 3)
    keys = np.unique((cells[:, 0] * dims[1] + cells[:, 1]) * dims[2] + cells[:, 2])

    def chunks() -> Any:
        for xyz in _cloud_chunks(path):
            ijk = np.floor(xyz / cell_m).astype(np.int64) - lo
            inside = ((ijk >= 0) & (ijk < dims)).all(1)
            key = (ijk[:, 0] * dims[1] + ijk[:, 1]) * dims[2] + ijk[:, 2]
            pos = np.searchsorted(keys, key)
            hit = inside & (pos < len(keys))
            hit[hit] = keys[pos[hit]] == key[hit]
            yield xyz[hit], pos[hit]

    counts = np.zeros(len(keys), dtype=np.int64)
    parts: list[np.ndarray] | None = []
    for pts, pos in chunks():
        counts += np.bincount(pos, minlength=len(keys))
        if parts is not None:
            parts.append(pts)
            if counts.sum() > budget:
                parts = None  # Budget überschritten: zweiter Lauf mit Zellgrenze.
    total = int(counts.sum())
    cap: int | None = None
    if parts is None:
        cap = _cap(counts[counts > 0], budget)
        keep_p = np.minimum(1.0, cap / np.maximum(counts, 1))
        rng = np.random.default_rng(SEED)
        parts = [pts[rng.random(len(pts)) < keep_p[pos]] for pts, pos in chunks()]
    points = np.concatenate(parts) if parts else np.empty((0, 3))
    return points, {
        "cloudSampling": "lokal",
        "cloudCellM": cell_m,
        "cloudCandidates": total,
        "cloudBudget": budget,
        "cloudCellCap": cap,
        "cappedCells": int((counts > cap).sum()) if cap is not None else 0,
    }


def check_frame(
    pkg: Path, cloud: dict[str, Any], g: Gaussians, limits_mm: tuple[float, float] = (5, 25),
    *, footprint_slack_m: float = 0, max_scale_m: float = MAX_SCALE_M,
    cloud_budget: int = CLOUD_BUDGET,
) -> dict[str, Any]:
    g50, g95 = limits_mm
    if not (np.isfinite(limits_mm).all() and 0 < g50 <= 50 and g50 <= g95 <= 300):
        raise ValueError("Rahmengrenze: 0 < p50 ≤ 50 mm, p50 ≤ p95 ≤ 300 mm")
    if not (np.isfinite(max_scale_m) and max_scale_m > 0):
        raise ValueError("--rahmen-splatgroesse muss endlich und größer 0 sein (Meter)")
    path = (pkg / cloud["url"]).resolve()
    if not path.is_relative_to(pkg.resolve()):
        raise ValueError("frameCheck: Wolkenpfad außerhalb Paket")
    # g.scales: Standardabweichungen in Metern (exp(scale_i) der Quelle, mit dem Rahmen skaliert).
    opaque = g.opacities >= MIN_OPACITY
    small = g.scales.max(1) <= max_scale_m
    eligible = opaque & small
    counts = {
        "totalSplats": len(g.centers),
        "belowOpacity": int((~opaque).sum()),
        "excludedLargeSplats": int((opaque & ~small).sum()),
        "eligibleSplats": int(eligible.sum()),
    }
    if counts["eligibleSplats"] < MIN_SPLATS:
        raise ValueError(
            f"frameCheck: nur {counts['eligibleSplats']} Oberflächen-Splats (Opacity ≥ "
            f"{MIN_OPACITY}, größte Achse ≤ {max_scale_m} m), mindestens {MIN_SPLATS} nötig; "
            f"{counts['belowOpacity']} zu durchsichtig, {counts['excludedLargeSplats']} zu groß. "
            "Größengrenze mit --rahmen-splatgroesse ausdrücklich anheben, falls die Quelle "
            "gröber ist."
        )
    centers = g.centers[eligible]
    covered, footprint = reference_footprint(path, centers)
    n_covered = int(covered.sum())
    coverage = {
        "outsideReference": len(centers) - n_covered,
        "coveredFraction": n_covered / len(centers),
        "minCoveredFraction": MIN_COVERED_FRACTION,
    }
    if coverage["coveredFraction"] < MIN_COVERED_FRACTION:
        raise ValueError(
            f"frameCheck: Splat und Referenz überlappen zu wenig: nur {n_covered} von "
            f"{len(centers)} Oberflächen-Splats ({coverage['coveredFraction']:.1%}) liegen im "
            f"belegten xy-Grundriss der Referenzwolke ({FOOTPRINT_CELL_M}-m-Zellen), "
            f"mindestens {MIN_COVERED_FRACTION:.0%} nötig. Rahmen und Referenzwolke prüfen."
        )
    if n_covered < MIN_SPLATS:
        raise ValueError(
            f"frameCheck: nur {n_covered} Oberflächen-Splats im Grundriss der Referenzwolke, "
            f"mindestens {MIN_SPLATS} nötig"
        )
    centers = centers[covered]
    rng = np.random.default_rng(SEED)
    selected = centers[rng.choice(len(centers), min(SAMPLES, len(centers)), replace=False)]
    # Abstände relativ zur Stichprobe rechnen (Weltkoordinaten verlieren in Float-Bäumen Stellen).
    # footprint_slack_m (Kodierfehler, mm) liegt weit unter der Nachbarzellweite.
    origin = selected.min(0)
    points, sampling = local_cloud(path, selected, budget=cloud_budget)
    if len(points) < 1000:
        raise ValueError("frameCheck: weniger als 1000 Wolkenpunkte um die Splat-Stichprobe")
    distances = cKDTree(points - origin).query(selected - origin, k=1)[0]
    p50, p95 = np.quantile(distances, [0.5, 0.95])
    return {
        "againstLayer": cloud["id"],
        "samples": len(selected),
        "cloudSamples": len(points),
        **sampling,
        "within": f"referenceFootprint{FOOTPRINT_CELL_M:g}m",
        "minOpacity": MIN_OPACITY,
        "maxScaleM": max_scale_m,
        **counts,
        **coverage,
        **footprint,
        "footprintSlackM": footprint_slack_m,
        "seed": SEED,
        "p50M": float(p50),
        "p95M": float(p95),
        "maxM": float(distances.max()),
        "fractionBelow1cm": float((distances < 0.01).mean()),
        "fractionBelow5cm": float((distances < 0.05).mean()),
        "limitsM": {"p50": g50 / 1000, "p95": g95 / 1000},
        "raised": limits_mm != (5, 25),
        "ok": bool(p50 * 1000 <= g50 and p95 * 1000 <= g95),
    }


def _start_camera(manifest: dict[str, Any], g: Gaussians, path: Path | None) -> dict[str, str]:
    if path is None or "initialView" in manifest:
        return {}
    centers = np.array(list(world_centers(path).values()))
    if not len(centers):
        raise ValueError("Startkamera: keine Weltzentren vorhanden")
    position = np.median(centers, axis=0)
    target = g.centers.mean(0)
    distance = float(np.linalg.norm(position - target))
    if distance <= 0:
        raise ValueError("Startkamera fällt mit Schwerpunkt zusammen")
    manifest["initialView"] = {"position": position.tolist(),
                               "target": target.tolist(), "distance": distance}
    return {"initialCameraPolicy": "median-world-centers"}


def _deliver(output: Path, g: Gaussians, origin: np.ndarray, fmt: str
             ) -> tuple[Gaussians, float, float]:
    if fmt == "spz":
        write_spz(output, g, origin)
    elif fmt == "ply":
        write_gaussians(output, g, origin)
    else:
        raise ValueError("Ausgabeformat muss spz oder ply sein; RAD-Encoder nicht eingerichtet")
    delivered = read_gaussians(output)
    delivered = replace(delivered, centers=delivered.centers + origin)
    error = float(np.linalg.norm(delivered.centers - g.centers, axis=1).max())
    tolerance = float(POSITION_TOLERANCE_M) if fmt == "spz" else 0.001
    if error > tolerance:
        raise ValueError(f"Splat-Ausgabe: Positionsfehler über {tolerance} m")
    return delivered, error, tolerance


def _align_leaves(g: Gaussians, centers: np.ndarray, origin: np.ndarray) -> Gaussians:
    """Restore verified source order so opacity filtering applies to the same leaves."""
    expected = (g.centers - origin).astype(np.float32)
    order = np.lexsort(expected.T[::-1])
    actual_order = np.lexsort((centers - origin).T[::-1])
    aligned = np.empty_like(g.centers)
    aligned[order] = centers[actual_order]
    return replace(g, centers=aligned)


def _max_sh(splat_qualitaet: str) -> int:
    if splat_qualitaet not in SPLAT_QUALITAET:
        raise ValueError("--splat-qualitaet muss maximal, ausgewogen oder sparsam sein")
    return SPLAT_QUALITAET[splat_qualitaet]


def _output_format(g: Gaussians, fmt: str, tool: Path | None,
                   splat_qualitaet: str = "maximal") -> str:
    if fmt == "auto":
        fmt = "rad" if len(g.centers) > 1_000_000 and tool else "spz"
        if len(g.centers) > 1_000_000 and tool is None:
            warnings.warn("build-lod fehlt: SPZ bleibt auf 1 Mio. begrenzt; "
                          "--build-lod/SCANVIEW_BUILD_LOD setzen", stacklevel=2)
    if fmt != "rad" and len(g.centers) > 1_000_000:
        raise ValueError("Ohne RAD sind maximal 1.000.000 Gaussians für den Viewer erlaubt")
    if fmt == "rad" and tool is None:
        raise ValueError("RAD benötigt --build-lod oder SCANVIEW_BUILD_LOD")
    if fmt not in ("rad", "spz", "ply"):
        raise ValueError("Ausgabeformat muss auto/rad/spz/ply sein")
    if fmt != "rad" and splat_qualitaet != "maximal":
        # SPZ/PLY schreiben alle SH-Bänder der Quelle; still ignorieren würde mehr liefern als
        # verlangt.
        raise ValueError(f"--splat-qualitaet {splat_qualitaet} gilt nur für RAD "
                         f"(Ausgabeformat {fmt}); SPZ/PLY liefern immer maximal")
    return fmt


def _gleicher_rahmen(
    original: dict[str, Any],
    cloud: dict[str, Any],
    crs: str | None,
    hoehe: tuple[str | None, str | None],
    rahmen: Quellrahmen | None,
    options: dict[str, Any],
) -> tuple[str | None, str | None, Similarity | None]:
    """``--same-frame``: prüft und vermerkt die Blöcke Quellrahmen, Höhe und Lage in ``options``
    und gibt Höhensysteme und Lage zurück. Angewandt wird beim Aufrufer, damit dort jede Stufe
    die vorige Gaussians-Kopie freigibt (Speicherspitze: höchstens zwei Kopien)."""
    if not _same_crs(crs, original["frame"]["crs"]["wkt"]):
        raise ValueError("Splat-CRS widerspricht Paketrahmen")
    quelle, ziel = _add_hoehe(hoehe, original["frame"]["crs"].get("verticalDatum"))
    if rahmen is not None:
        options["quellrahmen"] = rahmen.block()
    if quelle is not None and ziel is not None:
        options["hoehe"] = hoehen.quellblock(quelle, ziel)
    block = cloud.get("sourceOptions", {}).get("lage")
    lage_frame: Similarity | None = None
    if block:
        m = np.asarray(block["matrix"], dtype=float)
        if (
            m.shape != (4, 4)
            or not np.isfinite(m).all()
            or not np.allclose(m[3], [0, 0, 0, 1])
            or not np.allclose(m[:3, :3].T @ m[:3, :3], np.eye(3), atol=1e-6)
            or not np.isclose(np.linalg.det(m[:3, :3]), 1, atol=1e-6)
        ):
            raise ValueError("Paket-Lagematrix ungültig")
        lage_frame = Similarity(1, m[:3, :3], m[:3, 3])
        options["lage"] = copy.deepcopy(block)
    return quelle, ziel, lage_frame


def add_splats(
    path: Path,
    pkg: Path,
    *,
    same_frame: bool = False,
    colmap: Path | None = None,
    cameras: Path | None = None,
    crs: str | None = None,
    hoehe: tuple[str | None, str | None] = (None, None),
    limits_mm: tuple[float, float] = (5, 25),
    camera_limit_mm: float = 25,
    initial: bool = False,
    output_format: str = "auto",
    build_lod: Path | None = None,
    start_cameras: Path | None = None,
    quellrahmen: Path | None = None,
    max_scale_m: float = MAX_SCALE_M,
    titel: str | None = None,
    splat_qualitaet: str = "maximal",
) -> dict[str, Any]:
    titel = ebenen_titel(titel)
    max_sh = _max_sh(splat_qualitaet)
    if same_frame == (colmap is not None or cameras is not None):
        raise ValueError("Genau einen Rahmenweg wählen: --same-frame oder beide Kameradateien")
    if not same_frame and (colmap is None or cameras is None):
        raise ValueError("COLMAP und Weltkameras gemeinsam angeben")
    if quellrahmen is not None and not same_frame:
        raise ValueError("--quellrahmen nur mit --same-frame (der Kameraweg bestimmt den Rahmen)")
    rahmen = lies_optional(quellrahmen)
    before = (pkg / "project.json").read_bytes()
    original = read_manifest(pkg)
    if original.get("schemaVersion") != 2 or original["frame"]["unit"] != "m":
        raise ValueError("Splats benötigen metrisches Schema-2-Paket")
    if any(lay["id"] == "splats" for lay in original["layers"]) or (pkg / "layers/splats").exists():
        raise ValueError("Splat-Ebene existiert bereits")
    cloud = cloud_of(original)  # Ohne Wolke kein Deckungsnachweis, deshalb kein add.
    g = read_gaussians(path)
    tool = build_lod or (Path(os.environ["SCANVIEW_BUILD_LOD"])
                         if os.environ.get("SCANVIEW_BUILD_LOD") else None)
    output_format = _output_format(g, output_format, tool, splat_qualitaet)
    source_degree = g.sh_degree
    options: dict[str, Any] = {
        "unit": "m",
        "shDegreeSource": source_degree,
        "maxSplats": MAX_SPLATS if output_format == "rad" else 1_000_000,
    }
    if output_format == "rad":
        options["splatQualitaet"] = splat_qualitaet
    if same_frame:
        quelle, ziel, lage_frame = _gleicher_rahmen(original, cloud, crs, hoehe, rahmen, options)
        # Quellrahmen, dann Höhe, dann Lagematrix der Wolke; jede Zuweisung gibt die vorige frei.
        if rahmen is not None:
            # Dreht Quaternionen und SH mit, skaliert die Größen.
            g = transform_gaussians(g, rahmen.similarity())
        g = replace(g, centers=positions_hoehe(g.centers, crs, quelle, ziel))
        if lage_frame is not None:
            g = transform_gaussians(g, lage_frame)
        alignment: dict[str, Any] = {"method": "same-frame", "ok": True}
    else:
        assert colmap is not None and cameras is not None
        local, world, labels = camera_pairs(colmap, cameras)
        transform, alignment = fit_similarity(local, world, labels, camera_limit_mm)
        g = transform_gaussians(g, transform)
    origin = np.asarray(origin_of(original), dtype=float)
    work = Path(tempfile.mkdtemp(prefix=".splats-", dir=pkg))
    try:
        dest = work / "layers/splats"
        dest.mkdir(parents=True)
        rad: dict[str, Any] = {}
        if output_format == "rad":
            assert tool is not None
            source_check = check_frame(pkg, cloud, g, limits_mm, max_scale_m=max_scale_m)
            if not source_check["ok"]:
                raise ValueError(f"frameCheck vor build-lod fehlgeschlagen: {source_check}")
            centers, rad = build_rad(dest, g, origin, tool, max_sh=max_sh)
            output = dest / "model-lod.rad"
            error, tolerance = rad["positionMaxM"], rad["positionToleranceM"]
            delivered = _align_leaves(g, centers, origin)
            # _align_leaves trägt noch die SH der Quelle; geliefert ist der Grad aus dem RAD-Kopf.
            delivered_degree = rad["shDegree"]
        else:
            output = dest / f"model.{output_format}"
            delivered, error, tolerance = _deliver(output, g, origin, output_format)
            delivered_degree = delivered.sh_degree
        sh_policy = ("rotate-and-truncate" if delivered_degree < source_degree
                     else "rotate-and-preserve")
        options["shDegreeDelivered"] = delivered_degree
        options["shPolicy"] = sh_policy
        check = check_frame(pkg, cloud, delivered, limits_mm, footprint_slack_m=tolerance,
                            max_scale_m=max_scale_m)
        if not check["ok"]:
            raise ValueError(f"frameCheck fehlgeschlagen: {check}")
        layer = {
            "id": "splats",
            "kind": "splats",
            "title": titel or SPLAT_TITEL,
            "format": output_format,
            "url": f"layers/splats/{output.name}",
            "splatCount": len(g.centers),
            "sizeBytes": rad.get("sizeBytes", output.stat().st_size),
            "shDegree": delivered_degree,
            "chunkCount": rad.get("chunkCount", 1),
            **({"lodMethod": rad["lodMethod"], "buildLod": rad["buildLod"]} if rad else {}),
            "boundsWorld": [delivered.centers.min(0).tolist(), delivered.centers.max(0).tolist()],
            "sourceOptions": options,
            "alignment": alignment,
            "frameCheck": check,
            "source": {"filename": path.name, "sha256": _sha256(path)},
            "verify": {"ok": True, "report": "layers/splats/conversion-report.json"},
        }
        report = {
            "ok": True,
            "positionMaxM": error,
            "positionToleranceM": tolerance,
            "positionStepM": 2**-FRACTIONAL_BITS if output_format == "spz" else None,
            "shDegree": delivered_degree,
            "alignment": alignment,
            "frameCheck": check,
            "shPolicy": sh_policy,
            "format": output_format,
            "streaming": output_format == "rad",
            **rad,
        }
        manifest = copy.deepcopy(original)
        manifest["layers"].append(layer)
        manifest["revision"] += 1
        options.update(_start_camera(manifest, g, start_cameras))
        report["initialCameraPolicy"] = options.get("initialCameraPolicy")
        if initial:
            view = manifest.setdefault(
                "initialView",
                {
                    "target": ((g.centers.min(0) + g.centers.max(0)) / 2).tolist(),
                    "distance": float(np.linalg.norm(np.ptp(g.centers, axis=0))),
                },
            )
            view["layers"] = [
                "splats",
                *[
                    layer["id"]
                    for layer in manifest["layers"]
                    if layer["kind"] in ("images", "panoramas")
                ],
            ]
        (dest / "conversion-report.json").write_text(json.dumps(report, indent=2, allow_nan=False))
        pending = work / "project.json"
        pending.write_text(json.dumps(manifest, ensure_ascii=False, indent=2, allow_nan=False))
        if (pkg / "project.json").read_bytes() != before:
            raise ValueError("Paket während add-splats geändert")
        (pkg / "layers").mkdir(exist_ok=True)
        os.rename(dest, pkg / "layers/splats")
        os.replace(pending, pkg / "project.json")
        return manifest
    finally:
        shutil.rmtree(work)
