"""Meshopt/KTX2-Packschritt; ein Manifest wird erst nach Rückleseprüfung geschrieben."""

from __future__ import annotations

import copy
import io
import json
from pathlib import Path
from typing import Any

import numpy as np
import pygltflib as g
from PIL import Image
from scipy.spatial import cKDTree

from ..convert import _sha256
from ..manifest_io import read_manifest, write_manifest
from ..mesh_gltf import read_gltf, write_glb
from ..mesh_source import Mesh, resolve_mesh_source
from ..mesh_textures import encode_texture, ktx_info

#: Etikett für crs und heightSystem gekachelter Ebenen im lokalen Rahmen (frame.crs.wkt = null).
#: Der Viewer verlangt nur nichtleere Zeichenketten, die tileset.extras wörtlich gleichen.
LOKAL = "LOKAL"


def etikett_lokal(wert: str | None) -> bool:
    """``wert`` ist das lokale Etikett (Groß-/Kleinschreibung und Leerraum egal)."""
    return isinstance(wert, str) and wert.strip().casefold() == LOKAL.casefold()


def _blockmasse(width: int, height: int) -> None:
    if width <= 0 or height <= 0 or width % 4 or height % 4:
        raise ValueError(f"KTX2-Kanten müssen positive Vielfache von 4 sein: {width} x {height}")


def _pfad(root: Path, base: Path, uri: str, suffix: str) -> Path:
    if not uri or ":" in uri or "\\" in uri or "?" in uri or "#" in uri:
        raise ValueError("Ungültiger Paketpfad")
    path = base / uri
    if Path(uri).is_absolute() or ".." in Path(uri).parts or path.suffix != suffix:
        raise ValueError("Ungültiger Paketpfad")
    if not path.resolve().is_relative_to(root.resolve()) or not path.is_file():
        raise ValueError("Paketpfad fehlt oder verlässt das Paket")
    return path


def _glb_texturen(path: Path) -> None:
    """Lokale meshopt-GLB und eingebettete KTX2-Budgets prüfen."""
    doc = g.GLTF2().load(str(path))
    if any(b.uri for b in doc.buffers) or any(im.uri for im in doc.images):
        raise ValueError("Externe GLB-Ressourcen verboten")
    if "EXT_meshopt_compression" not in (doc.extensionsRequired or []):
        raise ValueError("meshopt fehlt")
    blob = doc.binary_blob()
    for im in doc.images:
        if im.bufferView is None or im.mimeType != "image/ktx2":
            raise ValueError("Nur eingebettete KTX2-Texturen erlaubt")
        view = doc.bufferViews[im.bufferView]
        start = view.byteOffset or 0
        info = ktx_info(blob[start : start + view.byteLength])
        _blockmasse(info["width"], info["height"])
        if max(info["width"], info["height"]) > 4096 or info["levels"] < 1:
            raise ValueError("Texturbudget verletzt")


def _rahmen(m: dict[str, Any], layer: dict[str, Any]) -> None:
    """Schema, Bezugsrahmen und Positionsraster abgleichen."""
    if m["schemaVersion"] != 2 or layer["format"] != "3dtiles":
        raise ValueError("Gekacheltes Mesh benötigt Schema 2 und 3dtiles")
    if not layer.get("crs") or not layer.get("heightSystem"):
        raise ValueError("crs/heightSystem fehlen")
    rahmen = m["frame"]["crs"]
    lokal = (layer["crs"], layer["heightSystem"]) == (LOKAL, LOKAL)
    if rahmen.get("wkt") is None:
        # Rahmen ohne Koordinatensystem: nur das feste lokale Etikett, nie ein CRS.
        if not lokal:
            raise ValueError("Rahmen ohne CRS: Ebene braucht crs und heightSystem LOKAL")
    elif (
        any(etikett_lokal(w) for w in (layer["crs"], layer["heightSystem"], rahmen["wkt"]))
        or layer["crs"] != rahmen["wkt"]
        or layer["heightSystem"] != rahmen.get("verticalDatum")
    ):
        raise ValueError("Rahmen widerspricht der Ebene")
    if not np.isfinite(layer["positionStepM"]) or not 0 < layer["positionStepM"] <= 0.00025:
        raise ValueError("Ungültige Positionsschrittweite")


def pruefen(
    pkg: Path, manifest: dict[str, Any] | None = None, ebene: str | None = None
) -> dict[str, Any]:
    """Paketprüfung aus verify_mesh: ausschließlich lokale GLBs, eingebettetes KTX2.
    ``ebene`` wählt die Kachelebene per ID (Standard: die erste)."""
    m = manifest if manifest is not None else read_manifest(pkg)
    layer = next(
        lay
        for lay in m["layers"]
        if lay["kind"] == "mesh-tiles" and (ebene is None or lay.get("id") == ebene)
    )
    _rahmen(m, layer)
    ts_path = _pfad(pkg, pkg, layer["url"], ".json")
    ts = json.loads(ts_path.read_text())
    if ts["asset"]["version"] != "1.1" or "content" not in ts["root"]:
        raise ValueError("3D Tiles 1.1 mit Wurzelinhalt erforderlich")
    extras = ts.get("extras") or {}
    # Wie der Viewer (pruefeTileset): tileset.extras nennt wörtlich CRS und Höhensystem der Ebene.
    if (extras.get("coordinateReferenceSystem"), extras.get("heightSystem")) != (
        layer["crs"],
        layer["heightSystem"],
    ):
        raise ValueError("tileset.extras widerspricht crs/heightSystem der Ebene")
    box = np.asarray(ts["root"]["boundingVolume"]["box"], dtype=float)
    extent = np.abs(box[3:].reshape(3, 3)).sum(axis=0)
    expected = np.array([box[:3] - extent, box[:3] + extent])
    bounds = np.asarray(layer["boundsWorld"], dtype=float)
    if (
        bounds.shape != (2, 3)
        or not np.isfinite(bounds).all()
        or np.any(bounds[0] > bounds[1])
        or np.max(np.abs(bounds - expected)) > 1
    ):
        raise ValueError("boundsWorld widerspricht der Wurzelhülle")
    tiles, leaves = 0, 0
    seen: set[Path] = set()

    def walk(node: dict[str, Any], parent: np.ndarray, parent_error: float) -> None:
        nonlocal tiles, leaves
        transform = (
            np.asarray(node.get("transform", np.eye(4).ravel()), dtype=float).reshape(4, 4).T
        )
        if not np.isfinite(transform).all() or not np.allclose(transform[:3, :3], np.eye(3)):
            raise ValueError("Nur Translationen in Projektkoordinaten erlaubt")
        world = parent @ transform
        error = node["geometricError"]
        children = node.get("children", [])
        if (
            node.get("refine") != "REPLACE"
            or not np.isfinite(error)
            or error < 0
            or error >= parent_error
            or (not children and error != 0)
        ):
            raise ValueError("Ungültige REPLACE-Fehlerhierarchie")
        path = _pfad(pkg, ts_path.parent, node["content"]["uri"], ".glb")
        if path in seen:
            raise ValueError("Mehrfach verwendeter Kachelinhalt")
        seen.add(path)
        _glb_texturen(path)
        output = read_gltf(resolve_mesh_source(path))
        output.positions += world[:3, 3]
        if len(output.triangles) > 100000:
            raise ValueError("Dreiecksbudget verletzt")
        if np.any(output.positions < bounds[0] - 0.00035) or np.any(
            output.positions > bounds[1] + 0.00035
        ):
            raise ValueError("Kachelinhalt außerhalb boundsWorld")
        tiles += 1
        if not children:
            leaves += len(output.triangles)
        for child in children:
            walk(child, world, error)

    if "transform" in ts["root"]:
        raise ValueError("Wurzel muss im Projektkoordinatenrahmen bleiben")
    walk(ts["root"], np.eye(4), float("inf"))
    if leaves != layer["triangleCount"]:
        raise ValueError("Blattdreieckszahl widerspricht Manifest")
    return {"ok": True, "tiles": tiles, "leafTriangles": leaves}


class Packschritt:
    def __init__(self, pkg: Path, crs: str | None, height: str | None, *,
                 vorhanden: bool = False, quelloptionen: dict[str, Any] | None = None):
        # Das lokale Etikett gilt nur ganz (CRS und Höhe wörtlich LOKAL, wie kacheln --lokal);
        # ein halbes oder abgewandeltes Etikett fiele sonst erst in der Endprüfung auf.
        lokal = (crs, height) == (LOKAL, LOKAL)
        if not lokal and (etikett_lokal(crs) or etikett_lokal(height)):
            raise ValueError("Etikett LOKAL nur für CRS und Höhensystem zugleich (kacheln --lokal)")
        self.pkg, self.crs, self.height = pkg, crs, height
        # Nachweis der Umrechnung (Blöcke hoehe/lage wie bei add), nur wenn umgerechnet wurde.
        self.quelloptionen = copy.deepcopy(quelloptionen) if quelloptionen else None
        self.dest = pkg / "layers/kacheln"
        self.dest.mkdir(parents=True, exist_ok=vorhanden)
        self.steps: list[float] = []
        self.counts: dict[str, int] = {}
        self.reports: dict[str, Any] = {}

    def kachel(self, mesh: Mesh, uri: str, origin: np.ndarray, root: bool) -> None:
        encoded, textures = {}, []
        for material in np.unique(mesh.materials):
            texture = mesh.textures[int(material)]
            if texture is not None:
                # Keine stille Skalierung: UV beziehen sich auf die exakte PNG-Größe.
                source = texture if isinstance(texture, Path) else io.BytesIO(texture)
                with Image.open(source) as im:
                    _blockmasse(*im.size)
                data, report = encode_texture(texture, 4096, "uastc")
                info = ktx_info(data)
                _blockmasse(info["width"], info["height"])
                encoded[int(material)] = data
                textures.append(report)
        removal: dict[str, Any] = {}
        path = self.dest / uri
        step = write_glb(
            mesh, path, origin, encoded, removal, position_step_limit=0.00025, node_origin=root
        )
        output = read_gltf(resolve_mesh_source(path))
        output.positions += np.zeros(3) if root else origin
        # Rücklesen prüft tatsächlich geschriebene Quantisierung und meshopt-Dekodierung.
        distance = float(cKDTree(output.positions).query(mesh.positions)[0].max())
        reverse = float(cKDTree(mesh.positions).query(output.positions)[0].max())
        source_centers = mesh.positions[mesh.triangles].mean(axis=1)
        output_centers = output.positions[output.triangles].mean(axis=1)
        face_distance = cKDTree(output_centers).query(source_centers)[0]
        # Splitter, die dünner als das Quantisierungsraster sind, fallen beim Schreiben auf
        # Fläche null und werden entfernt; nur sie dürfen in der Ausgabe fehlen.
        missing = face_distance > 0.00035
        corners = mesh.positions[mesh.triangles[missing]]
        edges = np.linalg.norm(corners - np.roll(corners, 1, axis=1), axis=2)
        doubled_area = np.linalg.norm(
            np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0]), axis=1
        )
        height = doubled_area / np.maximum(edges.max(axis=1, initial=0.0), 1e-12)
        removed = int(removal.get("removed", 0))
        face_error = float(face_distance[~missing].max(initial=0.0))
        if (
            len(output.triangles) != len(mesh.triangles) - removed
            or int(missing.sum()) > removed
            or np.any(height > step * np.sqrt(3))
            or max(distance, reverse, face_error) > 0.00035
            or step > 0.00025
        ):
            raise ValueError("Gepackte Kachel verletzt Geometrievertrag")
        self.steps.append(step)
        self.counts[uri] = len(output.triangles)
        self.reports[uri] = {
            "textures": textures,
            "positionStepM": step,
            "vertexMaxErrorM": max(distance, reverse),
            "faceCenterMaxErrorM": face_error,
            "removal": removal,
        }

    def uebernehmen(self, uri: str, step: float, count: int, report: dict[str, Any]) -> None:
        """Nur erfolgreich rückgelesene Arbeiterergebnisse zusammenführen."""
        self.steps.append(step)
        self.counts[uri] = count
        self.reports[uri] = report

    def abschliessen(self, tileset: dict[str, Any], quelle: Path, quell_dreiecke: int) -> None:
        """Manifest schreiben und prüfen; von der Quelle zählen nur Pfad und Dreieckszahl.

        So bleibt der Abschluss auch für ausgelagerte Eingaben ohne Gesamtmesh im Speicher."""
        ts = copy.deepcopy(tileset)
        (self.dest / "tileset.json").write_text(json.dumps(ts, indent=2, allow_nan=False))

        def count(node: dict[str, Any]) -> int:
            children = node.get("children", [])
            return (
                sum(count(c) for c in children) if children else self.counts[node["content"]["uri"]]
            )

        box = np.asarray(ts["root"]["boundingVolume"]["box"])
        extent = np.abs(box[3:].reshape(3, 3)).sum(axis=0)
        if self.crs == LOKAL:
            from ..neu_ohne_wolke import LOKAL as LOKAL_ERKLAERT

            # Lokaler Rahmen wie bei neu-ohne-wolke; das Etikett steht nur an Ebene und Tileset.
            rahmen: dict[str, Any] = {
                "wkt": None, "verticalDatum": None, "declaredBy": LOKAL_ERKLAERT
            }
        else:
            rahmen = {"wkt": self.crs, "verticalDatum": self.height, "declaredBy": "cli"}
        manifest: dict[str, Any] = {
            "schemaVersion": 2,
            "projectId": "mesh-kacheln",
            "revision": 1,
            "title": "Mesh",
            "frame": {
                "crs": rahmen,
                "unit": "m",
                "unitDeclaredBy": "cli",
                "originWorld": box[:3].tolist(),
            },
            "initialView": {
                "target": box[:3].tolist(),
                "distance": float(np.linalg.norm(extent) * 2),
            },
            "layers": [
                {
                    "id": "kacheln",
                    "kind": "mesh-tiles",
                    "title": "Mesh",
                    "format": "3dtiles",
                    "url": "layers/kacheln/tileset.json",
                    "boundsWorld": [list(box[:3] - extent), list(box[:3] + extent)],
                    "crs": self.crs,
                    "heightSystem": self.height,
                    "triangleCount": count(ts["root"]),
                    "sourceTriangleCount": quell_dreiecke,
                    "positionStepM": max(self.steps),
                    "source": {"sha256": _sha256(quelle)},
                    "provenance": {
                        "kind": "other",
                        "interpolated": True,
                        "scaleVerified": False,
                        "scaleSource": "unit:m",
                    },
                }
            ],
        }
        if self.quelloptionen is not None:
            manifest["layers"][0]["sourceOptions"] = self.quelloptionen
            quellrahmen = self.quelloptionen.get("quellrahmen")
            if quellrahmen is not None and quellrahmen.get("massstab", 1.0) != 1.0:
                # Maßstab aus dem Quellrahmen ist eine Annahme (scaleVerified bleibt false).
                manifest["layers"][0]["provenance"]["scaleSource"] = "quellrahmen"
        # Derselbe Einstieg wie bei anderen Mesh-Importen, ohne Docker beim Rücklesen.
        from ..mesh_verify import verify_mesh

        report = verify_mesh(quelle, self.pkg, None, manifest, ebene="kacheln")
        (self.dest / "packen-log.json").write_text(
            json.dumps({"verify": report, "tiles": self.reports}, indent=2, allow_nan=False)
        )
        if not report["ok"]:
            raise ValueError("Paketprüfung fehlgeschlagen")
        write_manifest(self.pkg, manifest)
