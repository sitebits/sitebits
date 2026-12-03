from pathlib import Path

import numpy as np
import pytest

from scanview_import.farbraum import linear_to_srgb
from scanview_import.mesh_source import read_mesh, resolve_mesh_source


def obj(path: Path) -> Path:
    path.write_text("v 100 200 300 1 0 0\nv 101 200 300 0 1 0\nv 100 202 300 0 0 1\nf 1 2 3\n")
    return path


def test_obj_unit_colors_negative_indices(tmp_path):
    p = obj(tmp_path / "a.obj")
    with pytest.raises(ValueError, match="Einheit"):
        read_mesh(p)
    mesh = read_mesh(p, unit="mm")
    np.testing.assert_allclose(mesh.positions[1], [0.101, 0.2, 0.3])
    np.testing.assert_array_equal(mesh.colors, np.eye(3))
    p.write_text(p.read_text().replace("f 1 2 3", "f -3 -2 -1"))
    np.testing.assert_array_equal(read_mesh(p, unit="m").triangles, [[0, 1, 2]])


def test_metadata_conflicts_and_sidecar(tmp_path):
    p = obj(tmp_path / "a.obj")
    p.with_name("a.obj.scanview.json").write_text('{"unit":"cm","crs":"EPSG:25833"}')
    assert resolve_mesh_source(p).unit == "cm"
    with pytest.raises(ValueError, match="Einheiten"):
        read_mesh(p, unit="m")
    with pytest.raises(ValueError, match="CRS"):
        read_mesh(p, crs="EPSG:4326")


def test_missing_texture(tmp_path):
    p = obj(tmp_path / "a.obj")
    p.write_text("mtllib a.mtl\nusemtl stone\n" + p.read_text())
    (tmp_path / "a.mtl").write_text("newmtl stone\nmap_Kd missing.jpg\n")
    with pytest.raises(ValueError, match=r"missing\.jpg"):
        read_mesh(p, unit="m")


def test_uv_seam_is_split(tmp_path):
    p = obj(tmp_path / "a.obj")
    p.write_text(
        p.read_text().split("f ")[0]
        + "vt 0 0\nvt 1 0\nvt 0 1\nvt .5 .5\nf 1/1 2/2 3/3\nf 1/4 3/3 2/2\n"
    )
    m = read_mesh(p, unit="m")
    assert len(m.positions) == 4
    assert len(m.triangles) == 2


@pytest.mark.parametrize("binary", [False, True])
def test_stl(tmp_path, binary):
    p = tmp_path / "a.stl"
    if binary:
        import struct

        p.write_bytes(b" " * 80 + struct.pack("<I12fH", 1, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 2, 0, 0))
    else:
        p.write_text(
            "solid a\nfacet normal 0 0 1\nouter loop\n"
            "vertex 0 0 0\nvertex 1 0 0\nvertex 0 2 0\n"
            "endloop\nendfacet\nendsolid a\n"
        )
    m = read_mesh(p, unit="m", up="y")
    np.testing.assert_allclose(m.positions[m.triangles[0, 2]], [0, 0, 2])
    assert len(m.triangles) == 1


@pytest.mark.parametrize("binary", [False, True])
def test_ply_mesh(tmp_path, binary):
    import struct

    p = tmp_path / "a.ply"
    encoding = "binary_little_endian" if binary else "ascii"
    header = (
        "ply\nformat " + encoding + " 1.0\nelement vertex 3\n"
        "property float x\nproperty float y\nproperty float z\n"
        "element face 1\nproperty list uchar int vertex_indices\nend_header\n"
    )
    payload = (
        struct.pack("<9fB3i", 0, 0, 0, 1, 0, 0, 0, 2, 0, 3, 0, 1, 2)
        if binary
        else b"0 0 0\n1 0 0\n0 2 0\n3 0 1 2\n"
    )
    p.write_bytes(header.encode() + payload)
    m = read_mesh(p, unit="m")
    np.testing.assert_allclose(m.positions, [[0, 0, 0], [1, 0, 0], [0, 2, 0]])
    assert m.triangles.shape == (1, 3)


def test_gltf_y_up(tmp_path):
    from gltf_fixture import build_glb

    p = tmp_path / "a.glb"
    p.write_bytes(
        build_glb(
            np.array([[0, 1, 2], [1, 1, 2], [0, 3, 2]]),
            np.array([[0, 1, 2]]),
            write_as_zup_directly=True,
        )
    )
    m = read_mesh(p)
    np.testing.assert_allclose(m.positions[0], [0, -2, 1])
    assert m.source.unit == "m"
    assert m.source.up == "y"
    with pytest.raises(ValueError, match="Einheiten"):
        read_mesh(p, unit="mm")


def test_gltf_node_transform_and_material_color(tmp_path):
    import pygltflib as g
    from gltf_fixture import build_glb

    p = tmp_path / "a.glb"
    p.write_bytes(
        build_glb(
            np.array([[0, 0, 0], [1, 0, 0], [0, 2, 0]]),
            np.array([[0, 1, 2]]),
            write_as_zup_directly=True,
        )
    )
    doc = g.GLTF2().load(str(p))
    doc.nodes[0].translation = [3, 4, 5]
    doc.nodes[0].scale = [2, 3, 4]
    doc.materials = [
        g.Material(pbrMetallicRoughness=g.PbrMetallicRoughness(baseColorFactor=[0.2, 0.4, 0.6, 1]))
    ]
    doc.meshes[0].primitives[0].material = 0
    doc.save_binary(str(p))
    m = read_mesh(p)
    np.testing.assert_allclose(m.positions, [[3, -5, 4], [5, -5, 4], [3, -5, 10]])
    # baseColorFactor ist linear (glTF 2.0), Mesh.colors sRGB.
    np.testing.assert_allclose(m.colors, np.tile(linear_to_srgb(np.array([0.2, 0.4, 0.6])), (3, 1)))
    with pytest.raises(ValueError, match="Achsen"):
        read_mesh(p, up="z")


def test_obj_ueber_symlink_liest_material_neben_dem_link(tmp_path):
    # Arbeitskopie: Geometrie nur verlinkt, Material und (z. B. verkleinerte) Texturen daneben.
    original, arbeit = tmp_path / "original", tmp_path / "arbeit"
    original.mkdir()
    arbeit.mkdir()
    quelle = obj(original / "a.obj")
    kopf = "mtllib a.mtl\nvt 0 0\nvt 1 0\nvt 0 1\nusemtl stein\n"
    quelle.write_text(kopf + quelle.read_text().replace("f 1 2 3", "f 1/1 2/2 3/3"))
    (arbeit / "a.obj").symlink_to(quelle)
    (arbeit / "a.mtl").write_text("newmtl stein\nmap_Kd t.png\n")
    (arbeit / "t.png").write_bytes(b"")
    mesh = read_mesh(arbeit / "a.obj", unit="m")
    assert mesh.textures[1] == arbeit / "t.png"


def _alte_face_schleife(path, nfaces, offset, endian, counttype, indextype):
    """Referenz: die frühere Leseschleife je Face, unverändert übernommen."""
    from scanview_import.point_source import PLY_TYPES

    faces = np.empty((nfaces, 3), dtype=np.uint32)
    with path.open("rb") as f:
        f.seek(offset)
        for i in range(nfaces):
            ct = np.dtype(endian + PLY_TYPES[counttype])
            it = np.dtype(endian + PLY_TYPES[indextype])
            face_size = int(np.frombuffer(f.read(ct.itemsize), ct)[0])
            indices = np.frombuffer(f.read(face_size * it.itemsize), it)
            if face_size != 3 or len(indices) != 3 or any(x < 0 for x in indices):
                raise ValueError("PLY: nur triangulierte Flächen unterstützt")
            faces[i] = indices
    return faces


def _binaer_ply(path, pos, faces, endian="<", counttype="uchar", indextype="int", counts=None):
    """Binäres Mesh-PLY; Rückgabe: Byte-Offset der Face-Daten."""
    from scanview_import.point_source import PLY_TYPES

    enc = "binary_little_endian" if endian == "<" else "binary_big_endian"
    header = (
        f"ply\nformat {enc} 1.0\nelement vertex {len(pos)}\n"
        "property double x\nproperty double y\nproperty double z\n"
        f"element face {len(faces)}\nproperty list {counttype} {indextype} vertex_indices\n"
        "end_header\n"
    ).encode()
    record = np.dtype(
        [("n", endian + PLY_TYPES[counttype]), ("i", endian + PLY_TYPES[indextype], (3,))]
    )
    data = np.empty(len(faces), dtype=record)
    data["n"] = 3 if counts is None else counts
    data["i"] = faces
    path.write_bytes(header + np.asarray(pos, dtype=endian + "f8").tobytes() + data.tobytes())
    return len(header) + len(pos) * 24


@pytest.mark.parametrize(
    ("endian", "counttype", "indextype"),
    [
        ("<", "uchar", "int"),
        ("<", "uchar", "uint"),
        (">", "uchar", "int"),
        (">", "int", "uint"),
        ("<", "ushort", "ushort"),
    ],
)
def test_ply_faces_vektorisiert_wie_schleife(tmp_path, endian, counttype, indextype):
    rng = np.random.default_rng(7)
    pos = rng.uniform(-10, 10, size=(500, 3))
    faces = rng.integers(0, 500, size=(4000, 3))
    p = tmp_path / "m.ply"
    offset = _binaer_ply(p, pos, faces, endian, counttype, indextype)
    m = read_mesh(p, unit="m")
    alt = _alte_face_schleife(p, 4000, offset, endian, counttype, indextype)
    np.testing.assert_array_equal(m.triangles, alt)
    np.testing.assert_array_equal(m.triangles, faces)
    assert m.triangles.dtype == np.uint32
    np.testing.assert_array_equal(m.positions, pos)


def test_ply_faces_lehnt_vieleck_und_negative_indizes_ab(tmp_path):
    pos = np.eye(3)
    p = tmp_path / "m.ply"
    # Gegenprobe zur Vektorisierung: ein Viereck und ein negativer Index scheitern weiter.
    _binaer_ply(p, pos, np.array([[0, 1, 2], [0, 1, 2]]), counts=np.array([3, 4]))
    with pytest.raises(ValueError, match="trianguliert"):
        read_mesh(p, unit="m")
    _binaer_ply(p, pos, np.array([[0, 1, 2], [0, -1, 2]]))
    with pytest.raises(ValueError, match="trianguliert"):
        read_mesh(p, unit="m")
    # Abgeschnittene Face-Daten: klare Absage statt IndexError.
    _binaer_ply(p, pos, np.array([[0, 1, 2], [0, 1, 2]]))
    p.write_bytes(p.read_bytes()[:-5])
    with pytest.raises(ValueError, match="unvollständig"):
        read_mesh(p, unit="m")


def test_ply_faces_fuenf_millionen_in_sekunden(tmp_path):
    import time

    rng = np.random.default_rng(3)
    pos = rng.uniform(0, 1, size=(1000, 3))
    p = tmp_path / "gross.ply"
    _binaer_ply(p, pos, rng.integers(0, 1000, size=(5_000_000, 3)))
    t0 = time.monotonic()
    m = read_mesh(p, unit="m")
    assert len(m.triangles) == 5_000_000
    assert time.monotonic() - t0 < 30
def test_float32_ply_wachter_und_vermerk(tmp_path, capsys):
    """Float32-PLY in UTM: Abbruch ohne Freigabe; mit Freigabe vermerkt, verify liest ihn mit."""
    import json

    from test_mesh_frame import package

    from scanview_import.mesh_convert import add_mesh, convert_mesh
    from scanview_import.mesh_verify import verify_mesh

    src, pkg, _ = package(tmp_path)
    mesh = read_mesh(src, unit="m")
    p = tmp_path / "utm.ply"
    header = (
        f"ply\nformat binary_little_endian 1.0\nelement vertex {len(mesh.positions)}\n"
        "property float x\nproperty float y\nproperty float z\n"
        f"element face {len(mesh.triangles)}\nproperty list uchar int vertex_indices\n"
        "end_header\n"
    )
    record = np.empty(len(mesh.triangles), dtype=[("n", "u1"), ("v", "<i4", (3,))])
    record["n"], record["v"] = 3, mesh.triangles
    p.write_bytes(header.encode() + mesh.positions.astype("<f4").tobytes() + record.tobytes())
    with pytest.raises(ValueError, match=r"Float32.*5800\d+ m.*--float32-zulassen"):
        read_mesh(p, unit="m")
    with pytest.raises(ValueError, match="Float32"):
        convert_mesh(p, tmp_path / "neu", unit="m")
    assert not (tmp_path / "neu").exists()
    gelesen = read_mesh(p, unit="m", float32_zulassen=True)
    assert len(gelesen.triangles) == len(mesh.triangles)
    assert "WARNUNG" in capsys.readouterr().err
    m = add_mesh(p, pkg, same_frame=True, unit="m", dreiecke=0, mobil_dreiecke=0,
                 rahmen_grenzen=(0.05, 0.3), float32_zulassen=True)
    assert m["layers"][1]["sourceOptions"]["float32Zulassen"] is True
    # verify liest die Quelle mit derselben Freigabe nach (aus der Ebene, nicht aus der CLI).
    assert verify_mesh(p, pkg)["ok"] is True
    assert json.loads((pkg / "project.json").read_text())["layers"][1]["verify"]["ok"] is True
    # Altpaket ohne Vermerk: ohne Schalter Abbruch, mit Schalter (CLI-Weg) geprüft.
    alt = json.loads((pkg / "project.json").read_text())
    del alt["layers"][1]["sourceOptions"]["float32Zulassen"]
    (pkg / "project.json").write_text(json.dumps(alt))
    with pytest.raises(ValueError, match="Float32"):
        verify_mesh(p, pkg)
    assert verify_mesh(p, pkg, float32_zulassen=True)["ok"] is True
