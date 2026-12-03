"""COLOR_0 ist linear (glTF 2.0), Mesh.colors sRGB: Umrechnung an der glTF-Grenze."""

import json
import struct
from pathlib import Path

import meshoptimizer
import numpy as np
import pygltflib as g
import pytest
from scipy.spatial import cKDTree

from scanview_import import mesh_gltf
from scanview_import.farbraum import color_0_unorm16, linear_to_srgb, srgb_to_linear
from scanview_import.mesh_convert import convert_mesh
from scanview_import.mesh_source import Mesh, read_mesh
from scanview_import.wolke_aus_mesh import vertices_uebernehmen

N = 16  # 16 x 16 Vertices: jeder 8-Bit-Wert kommt im Rotkanal genau einmal vor.


def farbiges_ply(path: Path) -> tuple[Path, np.ndarray, np.ndarray]:
    """Ebenes Gitter mit bekannten sRGB-uchar-Farben (wie ein Mesh-Export mit Vertexfarben)."""
    i = np.arange(N * N)
    xyz = np.column_stack([i % N, i // N, (i % 3) * 0.01]).astype(np.float64)
    rgb = np.column_stack([i, 255 - i, (i * 7) % 256]).astype(np.uint8)
    faces = []
    for y in range(N - 1):
        for x in range(N - 1):
            a = y * N + x
            faces += [(a, a + 1, a + N), (a + 1, a + N + 1, a + N)]
    body = b"".join(struct.pack("<dddBBB", *p, *c) for p, c in zip(xyz, rgb, strict=True))
    body += b"".join(struct.pack("<BIII", 3, *f) for f in faces)
    path.write_bytes(
        b"ply\nformat binary_little_endian 1.0\n"
        + f"element vertex {N * N}\n".encode()
        + b"property double x\nproperty double y\nproperty double z\n"
        b"property uchar red\nproperty uchar green\nproperty uchar blue\n"
        + f"element face {len(faces)}\n".encode()
        + b"property list uchar uint vertex_indices\nend_header\n"
        + body
    )
    return path, xyz, rgb


def roh_color_0(path: Path) -> tuple[g.Accessor, np.ndarray]:
    """COLOR_0 wie gespeichert (meshopt dekodiert, nicht normalisiert), Reihenfolge der Datei."""
    doc = g.GLTF2().load(str(path))
    blob = doc.binary_blob()

    def roh(index: int, dtype: str, k: int) -> np.ndarray:
        acc = doc.accessors[index]
        ext = doc.bufferViews[acc.bufferView].extensions["EXT_meshopt_compression"]
        payload = blob[ext["byteOffset"] : ext["byteOffset"] + ext["byteLength"]]
        data = meshoptimizer.decode_vertex_buffer(ext["count"], ext["byteStride"], payload)
        return np.frombuffer(data.tobytes(), dtype=dtype).reshape(acc.count, k)

    attrs = doc.meshes[0].primitives[0].attributes
    acc = doc.accessors[attrs.COLOR_0]
    return acc, roh(attrs.COLOR_0, "<u2", 4)


def test_srgb_kurve_exakt_und_umkehrbar():
    # Stützwerte der IEC-61966-2-1-Kurve; Gamma 2,2 läge bei 0,5 auf 0,2176.
    np.testing.assert_allclose(srgb_to_linear(np.array([0, 0.04045, 0.5, 1])),
                               [0, 0.04045 / 12.92, 0.21404114, 1], atol=1e-8)
    werte = np.linspace(0, 1, 1001)
    np.testing.assert_allclose(linear_to_srgb(srgb_to_linear(werte)), werte, atol=1e-12)


def test_16_bit_verlustfrei_8_bit_nicht():
    stufen = np.arange(256) / 255
    rgb = np.repeat(stufen[:, None], 3, axis=1)
    zurueck = np.rint(linear_to_srgb(color_0_unorm16(rgb)[:, :3] / 65535) * 255)
    np.testing.assert_array_equal(zurueck[:, 0], np.arange(256))
    # Negativkontrolle: linear in 8 Bit fallen dunkle sRGB-Stufen zusammen (Banding).
    acht = np.rint(srgb_to_linear(stufen) * 255) / 255
    assert len(np.unique(np.rint(linear_to_srgb(acht) * 255))) < 200


def test_vollstufe_schreibt_lineares_color_0_und_liest_srgb_zurueck(tmp_path):
    src, xyz, rgb = farbiges_ply(tmp_path / "gitter.ply")
    pkg = tmp_path / "pkg"
    m = convert_mesh(src, pkg, unit="m", dreiecke=0, mobil_dreiecke=0)
    layer = m["layers"][0]
    assert layer["verify"]["ok"] is True
    acc, roh = roh_color_0(pkg / layer["url"])
    assert (acc.componentType, acc.type, acc.normalized) == (g.UNSIGNED_SHORT, "VEC4", True)

    # Rundlauf: Zurückgelesen ist Mesh.colors wieder sRGB, jede 8-Bit-Stufe exakt.
    model = read_mesh(pkg / layer["url"])
    nearest = cKDTree(xyz).query(model.positions + m["frame"]["originWorld"])[1]
    np.testing.assert_array_equal(np.rint(model.colors * 255), rgb[nearest])
    # Gespeichert ist die LINEARE Farbe (nicht die sRGB-Bytes); read_mesh behält die Reihenfolge.
    np.testing.assert_allclose(roh[:, :3] / 65535, srgb_to_linear(rgb[nearest] / 255),
                               atol=0.5 / 65535)
    assert np.all(roh[:, 3] == 65535)

    # Verify misst die Stichprobe in sRGB: ohne Abweichung in Voll- und Vorschaustufe.
    rep = json.loads((pkg / "layers/mesh/conversion-report.json").read_text())
    assert rep["stages"]["model"]["colors"]["meanAbsDeltaRGB"] == pytest.approx(0, abs=0.5)
    vorschau = read_mesh(pkg / layer["previewUrl"])
    nearest = cKDTree(xyz).query(vorschau.positions + m["frame"]["originWorld"])[1]
    np.testing.assert_allclose(vorschau.colors * 255, rgb[nearest], atol=0.5)

    # Eine aus dem GLB abgeleitete Punktwolke bekommt sRGB (wie aus dem PLY), nicht linear.
    punkte, farben = vertices_uebernehmen(model)
    assert farben is not None
    nearest = cKDTree(xyz).query(punkte + m["frame"]["originWorld"])[1]
    np.testing.assert_array_equal(np.rint(farben.astype(np.float64) * 255), rgb[nearest])


def test_alte_srgb_bytes_brechen_verify_nicht_werden_aber_ausgewiesen(tmp_path, monkeypatch):
    """Negativkontrolle: COLOR_0 mit unveränderten sRGB-Werten (Stand vor der Korrektur)."""
    monkeypatch.setattr(mesh_gltf, "color_0_unorm16", lambda c: np.column_stack(
        [np.rint(np.clip(c[:, :3], 0, 1) * 65535), np.full(len(c), 65535)]).astype("<u2"))
    src, _, _ = farbiges_ply(tmp_path / "gitter.ply")
    pkg = tmp_path / "pkg"
    layer = convert_mesh(src, pkg, unit="m", dreiecke=0, mobil_dreiecke=0)["layers"][0]
    assert layer["verify"]["ok"] is True  # Bestandspakete bleiben gültig ...
    rep = json.loads((pkg / "layers/mesh/conversion-report.json").read_text())
    assert rep["stages"]["model"]["colors"]["meanAbsDeltaRGB"] > 20  # ... die Abweichung steht da.


def test_kachel_glb_color_0_linear(tmp_path):
    from scanview_import.kacheln.glb import schreiben
    from scanview_import.point_source import PointSource

    srgb = np.array([[0.5, 0.25, 1.0], [0.0, 0.04, 0.8], [1.0, 0.5, 0.1]])
    mesh = Mesh(np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0]], dtype=np.float64),
                np.array([[0, 1, 2]], dtype=np.uint32), None, srgb,
                np.zeros(1, dtype=np.int32), [None], PointSource.__new__(PointSource))
    schreiben(mesh, tmp_path / "k.glb", np.zeros(3), {})
    doc = g.GLTF2().load(str(tmp_path / "k.glb"))
    acc = doc.accessors[doc.meshes[0].primitives[0].attributes.COLOR_0]
    bv = doc.bufferViews[acc.bufferView]
    data = doc.binary_blob()[bv.byteOffset : bv.byteOffset + bv.byteLength]
    werte = np.frombuffer(data, dtype="<f4").reshape(-1, 3)
    np.testing.assert_allclose(werte, srgb_to_linear(srgb), rtol=1e-6)
