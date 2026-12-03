"""wolke-aus-mesh: Abtastung, LAS-Genauigkeit, Paket, Selbstbezug beim späteren add."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import laspy
import numpy as np
import pytest

from scanview_import import point_convert
from scanview_import.cli import main
from scanview_import.geometry import compute_origin
from scanview_import.mesh_source import read_mesh
from scanview_import.mesh_surface import SourceMesh
from scanview_import.pdal_runner import RunStats
from scanview_import.wolke_aus_mesh import (
    flaeche_abtasten,
    schreibe_las,
    vertices_uebernehmen,
    wolke_aus_mesh,
)


def ply(path: Path, pos: Any, faces: Any, farben: Any = None) -> Path:
    """Binäres Mesh-PLY (double-Positionen, optional uchar-Vertexfarben)."""
    pos = np.asarray(pos, dtype=np.float64)
    felder = [("x", "<f8"), ("y", "<f8"), ("z", "<f8")]
    kopf = "property double x\nproperty double y\nproperty double z\n"
    if farben is not None:
        felder += [("red", "u1"), ("green", "u1"), ("blue", "u1")]
        kopf += "property uchar red\nproperty uchar green\nproperty uchar blue\n"
    v = np.empty(len(pos), dtype=felder)
    v["x"], v["y"], v["z"] = pos.T
    if farben is not None:
        v["red"], v["green"], v["blue"] = np.asarray(farben, dtype=np.uint8).T
    f = np.empty(len(faces), dtype=[("n", "u1"), ("i", "<i4", (3,))])
    f["n"], f["i"] = 3, faces
    header = (
        f"ply\nformat binary_little_endian 1.0\nelement vertex {len(pos)}\n{kopf}"
        f"element face {len(faces)}\nproperty list uchar int vertex_indices\nend_header\n"
    )
    path.write_bytes(header.encode() + v.tobytes() + f.tobytes())
    return path


def rechteck(path: Path, farbig: bool = True) -> Path:
    """4 m x 2,5 m = 10 m² bei z = 1, linkes Dreieck rot, rechtes blau (Ecken)."""
    pos = [[0, 0, 1], [4, 0, 1], [4, 2.5, 1], [0, 2.5, 1]]
    farben = [[255, 0, 0], [0, 0, 255], [0, 0, 255], [255, 0, 0]] if farbig else None
    return ply(path, pos, [[0, 1, 2], [0, 2, 3]], farben)


def farbdreieck(path: Path) -> Path:
    """Rechtwinkliges Dreieck mit roter, grüner, blauer Ecke: Farbe = baryzentrische Lage."""
    return ply(path, [[0, 0, 0], [1, 0, 0], [0, 1, 0]], [[0, 1, 2]],
               [[255, 0, 0], [0, 255, 0], [0, 0, 255]])


# --- Abtastung ------------------------------------------------------------------------------------


def test_dichte_im_toleranzband(tmp_path: Path) -> None:
    mesh = read_mesh(rechteck(tmp_path / "r.ply"), unit="m")
    punkte, _ = flaeche_abtasten(mesh, 500, seed=1)
    assert len(punkte) == 5000  # round(10 m² · 500)
    np.testing.assert_allclose(punkte[:, 2], 1.0)
    assert (punkte[:, 0] >= 0).all() and (punkte[:, 0] <= 4).all()
    # Je Viertel der Fläche ein Viertel der Punkte (± 4 Standardabweichungen, √(n·p·(1-p)) ≈ 31).
    for x0 in (0, 1, 2, 3):
        anzahl = int(((punkte[:, 0] >= x0) & (punkte[:, 0] < x0 + 1)).sum())
        assert abs(anzahl - 1250) < 4 * 31, (x0, anzahl)


def test_flaechengewicht_mit_gegenprobe(tmp_path: Path) -> None:
    # Zwei Dreiecke, Flächen 1 : 9. Gleich viele Punkte je Dreieck (falsch) läge weit außerhalb.
    pos = [[0, 0, 0], [1, 0, 0], [0, 2, 0], [10, 0, 0], [13, 0, 0], [10, 6, 0]]
    mesh = read_mesh(ply(tmp_path / "zwei.ply", pos, [[0, 1, 2], [3, 4, 5]]), unit="m")
    punkte, _ = flaeche_abtasten(mesh, 1000, seed=5)
    assert len(punkte) == 10000
    klein = int((punkte[:, 0] < 5).sum())
    assert abs(klein - 1000) < 4 * 30  # Standardabweichung √(10000 · 0,1 · 0,9) = 30
    assert abs(klein - 5000) > 1000  # Gegenprobe: Gleichverteilung je Dreieck fiele auf


def test_farben_baryzentrisch_interpoliert(tmp_path: Path) -> None:
    mesh = read_mesh(farbdreieck(tmp_path / "f.ply"), unit="m")
    punkte, farben = flaeche_abtasten(mesh, 2000, seed=3)
    assert farben is not None and farben.shape == (1000, 3)
    erwartet = np.column_stack([1 - punkte[:, 0] - punkte[:, 1], punkte[:, 0], punkte[:, 1]])
    np.testing.assert_allclose(farben, erwartet, atol=1e-5)
    # Gegenprobe: die Farbe des nächsten Vertex (keine Interpolation) wiche deutlich ab.
    naechste = np.eye(3)[np.argmax(erwartet, axis=1)]
    assert np.abs(farben - naechste).max() > 0.3


def test_ohne_vertexfarben_keine_farbe(tmp_path: Path) -> None:
    mesh = read_mesh(rechteck(tmp_path / "grau.ply", farbig=False), unit="m")
    assert flaeche_abtasten(mesh, 10, seed=0)[1] is None


def test_determinismus_per_seed(tmp_path: Path) -> None:
    mesh = read_mesh(rechteck(tmp_path / "r.ply"), unit="m")
    a, fa = flaeche_abtasten(mesh, 100, seed=7)
    b, fb = flaeche_abtasten(mesh, 100, seed=7)
    c, _ = flaeche_abtasten(mesh, 100, seed=8)
    np.testing.assert_array_equal(a, b)
    np.testing.assert_array_equal(fa, fb)
    assert not np.array_equal(a, c)  # Gegenprobe: anderer Seed, andere Punkte


def test_gleiche_zuege_wie_sample_surface(tmp_path: Path) -> None:
    # Ein Face-Block, höchstens BLOCK Punkte: exakt dieselben Züge wie die bisherige Abtastung.
    mesh = read_mesh(rechteck(tmp_path / "r.ply"), unit="m")
    punkte, _ = flaeche_abtasten(mesh, 10, seed=11)
    ref = SourceMesh(mesh.positions, mesh.triangles, None, None).sample_surface(100, 11)[0]
    np.testing.assert_allclose(punkte, ref, rtol=0, atol=1e-12)


def test_blockweise_gleiche_verteilung(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # Statistisch (nicht bitgleich): je Face-Block multinomial nach Fläche, Punktblöcke klein.
    from scanview_import import wolke_aus_mesh as modul

    monkeypatch.setattr(modul, "FLAECHEN_BLOCK", 1)
    monkeypatch.setattr(modul, "BLOCK", 7)
    pos = [[0, 0, 0], [1, 0, 0], [0, 2, 0], [10, 0, 0], [13, 0, 0], [10, 6, 0]]
    mesh = read_mesh(ply(tmp_path / "zwei.ply", pos, [[0, 1, 2], [3, 4, 5]]), unit="m")
    punkte, _ = flaeche_abtasten(mesh, 1000, seed=5)
    assert len(punkte) == 10000
    klein = int((punkte[:, 0] < 5).sum())
    assert abs(klein - 1000) < 4 * 30  # Flächen 1 : 9, Standardabweichung 30
    # Im großen Dreieck gleichverteilt: Anteil unterhalb y = 3 ist 3/4 der Fläche.
    gross = punkte[punkte[:, 0] >= 5]
    assert abs(float((gross[:, 1] < 3).mean()) - 0.75) < 4 * np.sqrt(0.75 * 0.25 / len(gross))
    # Deterministisch auch blockweise.
    np.testing.assert_array_equal(punkte, flaeche_abtasten(mesh, 1000, seed=5)[0])


@pytest.mark.parametrize("dichte", [0.0, -1.0, float("nan"), float("inf"), 1e-6, 1e9])
def test_dichte_abgelehnt(tmp_path: Path, dichte: float) -> None:
    mesh = read_mesh(rechteck(tmp_path / "r.ply"), unit="m")
    with pytest.raises(ValueError, match=r"[Dd]ichte"):
        flaeche_abtasten(mesh, dichte, seed=0)


def test_vertices_ohne_doppelte(tmp_path: Path) -> None:
    # Vertex 3 ist eine exakte Kopie von Vertex 1 (Naht), mit anderer Farbe.
    pos = [[0, 0, 0], [1, 0, 0], [0, 1, 0], [1, 0, 0], [1, 1, 0]]
    farben = [[255, 0, 0], [0, 255, 0], [0, 0, 255], [9, 9, 9], [255, 255, 255]]
    mesh = read_mesh(ply(tmp_path / "v.ply", pos, [[0, 1, 2], [3, 4, 2]], farben), unit="m")
    punkte, f = vertices_uebernehmen(mesh)
    np.testing.assert_array_equal(punkte, np.array(pos, float)[[0, 1, 2, 4]])
    assert f is not None
    np.testing.assert_allclose(f[1], [0, 1, 0])  # Farbe des ersten Auftretens


# --- LAS ------------------------------------------------------------------------------------------


def test_las_float64_bei_utm_groessen(tmp_path: Path) -> None:
    rng = np.random.default_rng(2)
    punkte = np.array([5800000.0, 400000.0, 40.0]) + rng.uniform(0, 50, size=(2000, 3))
    farben = rng.uniform(0, 1, size=(2000, 3)).astype(np.float32)
    schreibe_las(tmp_path / "a.las", punkte, farben)
    las = laspy.read(tmp_path / "a.las")
    assert str(las.header.version) == "1.4" and las.header.point_format.id == 7
    np.testing.assert_allclose(las.header.scales, [0.001] * 3)
    np.testing.assert_allclose(las.header.offsets, compute_origin(punkte.min(0), punkte.max(0)))
    zurueck = np.column_stack([las.x, las.y, las.z])
    assert np.abs(zurueck - punkte).max() <= 0.0005 + 1e-9
    np.testing.assert_array_equal(las.red, np.rint(farben[:, 0].astype(np.float64) * 65535))
    # Gegenprobe Float32-Falle: dieselben Punkte über float32 liegen bis 0,25 m daneben.
    schreibe_las(tmp_path / "b.las", punkte.astype(np.float32), None)
    b = laspy.read(tmp_path / "b.las")
    assert b.header.point_format.id == 6  # ohne Farbe kein rgb
    assert np.abs(np.column_stack([b.x, b.y, b.z]) - punkte).max() > 0.05


@pytest.mark.parametrize("farbig", [True, False])
def test_las_echo_1_von_1(tmp_path: Path, farbig: bool) -> None:
    # LAS 1.4 PF6/PF7: Echo 0 von 0 ist ungültig; jeder Punkt ist sein einziges Echo.
    punkte = np.random.default_rng(3).uniform(0, 5, (50, 3))
    schreibe_las(tmp_path / "e.las", punkte, np.full((50, 3), 0.5) if farbig else None)
    las = laspy.read(tmp_path / "e.las")
    assert set(np.asarray(las.return_number)) == {1}
    assert set(np.asarray(las.number_of_returns)) == {1}
    assert las.header.number_of_points_by_return[0] == 50
    assert sum(las.header.number_of_points_by_return[1:]) == 0


# --- Paket (PDAL durch laspy ersetzt, ohne Docker) ------------------------------------------------


def _ohne_pdal(monkeypatch: pytest.MonkeyPatch) -> list[list[dict[str, Any]]]:
    """run_pipeline als laspy-Kopie: liest die Quelle, schreibt PF7 an das Ziel der Pipeline."""
    laeufe: list[list[dict[str, Any]]] = []

    def fake(pipeline: list[dict[str, Any]], mounts: dict[Path, str], stream: bool = False
             ) -> RunStats:
        laeufe.append(pipeline)
        rueck = {v.split(":")[0]: k for k, v in mounts.items()}

        def host(p: str) -> Path:
            wurzel, _, rest = p[1:].partition("/")
            return rueck["/" + wurzel] / rest

        las = laspy.read(host(pipeline[0]["filename"]))
        laspy.convert(las, point_format_id=7).write(host(pipeline[-1]["filename"]))
        return RunStats(0.0, 0.0, 0, "")

    monkeypatch.setattr(point_convert, "run_pipeline", fake)
    return laeufe


def test_paket_mit_provenienz_und_lokalem_rahmen(tmp_path: Path, monkeypatch: pytest.MonkeyPatch
                                                 ) -> None:
    from scanview_import.convert import _sha256
    from scanview_import.manifest_io import cloud_of

    _ohne_pdal(monkeypatch)
    quelle = rechteck(tmp_path / "r.ply")
    m = wolke_aus_mesh(quelle, tmp_path / "pkg", dichte=200, seed=4, unit="m", titel="Probe")
    cloud = cloud_of(m)
    assert m["schemaVersion"] == 2 and m["title"] == "Probe"
    assert m["frame"]["crs"]["wkt"] is None
    assert cloud["pointCount"] == 2000 and "rgb" in cloud["attributes"]
    # PF7 hat ein Intensitätsfeld, aber nur Nullen: kein Viewer-Modus „Intensität“.
    assert "intensity" not in cloud["attributes"]
    assert cloud["provenance"] == {
        "kind": "other",
        "interpolated": True,
        "scaleVerified": False,
        "scaleSource": "unit:cli",
        "derivedFrom": {
            "filename": "r.ply",
            "sha256": _sha256(quelle),
            "methode": "flaeche-baryzentrisch",
            "dichte": 200,
            "seed": 4,
            "unit": "m",
            "farbe": "vertex",
            "punkte": 2000,
            "doppelte": None,
        },
    }
    assert json.loads((tmp_path / "pkg/project.json").read_text()) == m
    # Arbeitsordner mit dem Zwischen-LAS ist wieder weg.
    assert sorted(p.name for p in tmp_path.iterdir()) == ["pkg", "r.ply"]
    with pytest.raises(FileExistsError):
        wolke_aus_mesh(quelle, tmp_path / "pkg", nur_vertices=True, unit="m")


def test_farblose_wolke_ohne_intensitaet(tmp_path: Path, monkeypatch: pytest.MonkeyPatch
                                         ) -> None:
    # Ohne Vertexfarben: weder rgb noch intensity, der Viewer startet im Höhenmodus.
    from scanview_import.manifest_io import cloud_of

    _ohne_pdal(monkeypatch)
    m = wolke_aus_mesh(rechteck(tmp_path / "g.ply", farbig=False), tmp_path / "pkg",
                       nur_vertices=True, unit="m")
    attrs = cloud_of(m)["attributes"]
    assert "intensity" not in attrs and "rgb" not in attrs
    # Gegenprobe: dieselbe Art LAS über convert_points ohne die Option meldet intensity weiter.
    schreibe_las(tmp_path / "w.las", np.random.default_rng(0).uniform(0, 5, (100, 3)), None)
    m2 = point_convert.convert_points(tmp_path / "w.las", tmp_path / "pkg2", None)
    assert "intensity" in cloud_of(m2)["attributes"]


def test_standardprovenienz_unveraendert(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # Rückwärtskompatibel: ohne provenienz schreibt convert_points die bisherige Provenienz.
    from scanview_import.manifest_io import cloud_of

    _ohne_pdal(monkeypatch)
    schreibe_las(tmp_path / "w.las", np.random.default_rng(0).uniform(0, 5, (100, 3)), None)
    m = point_convert.convert_points(tmp_path / "w.las", tmp_path / "pkg", None)
    assert cloud_of(m)["provenance"] == {
        "kind": "other", "interpolated": False, "scaleVerified": False, "scaleSource": "unit:file"
    }


def test_mesh_mit_crs_abgelehnt(tmp_path: Path) -> None:
    quelle = rechteck(tmp_path / "r.ply")
    (tmp_path / "r.ply.scanview.json").write_text(json.dumps({"crs": "EPSG:25833", "unit": "m"}))
    with pytest.raises(ValueError, match="lokalem Rahmen"):
        wolke_aus_mesh(quelle, tmp_path / "pkg", nur_vertices=True)
    assert not (tmp_path / "pkg").exists()


def test_add_desselben_meshes_ist_selbstbezug(tmp_path: Path, monkeypatch: pytest.MonkeyPatch
                                              ) -> None:
    from scanview_import.mesh_convert import add_mesh

    _ohne_pdal(monkeypatch)
    quelle = rechteck(tmp_path / "r.ply")
    wolke_aus_mesh(quelle, tmp_path / "pkg", dichte=300, unit="m")
    nach = add_mesh(quelle, tmp_path / "pkg", same_frame=True, unit="m", dreiecke=0)
    check = nach["layers"][-1]["frameCheck"]
    assert check["selfReference"] is True

    # Gegenprobe: ein anderes Mesh (andere Datei, gleiche Lage) ist kein Selbstbezug.
    wolke_aus_mesh(quelle, tmp_path / "pkg2", dichte=300, unit="m")
    anders = rechteck(tmp_path / "grau.ply", farbig=False)
    nach2 = add_mesh(anders, tmp_path / "pkg2", same_frame=True, unit="m", dreiecke=0)
    check2 = nach2["layers"][-1]["frameCheck"]
    assert "selfReference" not in check2 and check2["ok"] is True


def test_verify_behaelt_selbstbezug(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # verify rechnet den frameCheck neu und erkennt den Selbstbezug wieder (gleiche SHA-256).
    from scanview_import.mesh_convert import add_mesh
    from scanview_import.mesh_verify import verify_mesh

    _ohne_pdal(monkeypatch)
    quelle = rechteck(tmp_path / "r.ply")
    wolke_aus_mesh(quelle, tmp_path / "pkg", dichte=300, unit="m")
    add_mesh(quelle, tmp_path / "pkg", same_frame=True, unit="m", dreiecke=0)
    rep = verify_mesh(quelle, tmp_path / "pkg")
    assert rep["frameCheck"]["selfReference"] is True
    gespeichert = json.loads((tmp_path / "pkg/layers/mesh/conversion-report.json").read_text())
    assert gespeichert["frameCheck"]["selfReference"] is True

    # Gegenprobe: anderes Mesh ergänzt, verify setzt keinen Selbstbezug.
    wolke_aus_mesh(quelle, tmp_path / "pkg2", dichte=300, unit="m")
    anders = rechteck(tmp_path / "grau.ply", farbig=False)
    add_mesh(anders, tmp_path / "pkg2", same_frame=True, unit="m", dreiecke=0)
    assert "selfReference" not in verify_mesh(anders, tmp_path / "pkg2")["frameCheck"]


def test_umgewandelte_kopie_ist_kein_selbstbezug(tmp_path: Path) -> None:
    # Grenze (README): erkannt wird nur die byte-gleiche Datei, nicht dieselbe Geometrie.
    from scanview_import.convert import _sha256
    from scanview_import.mesh_frame import ist_selbstbezug

    quelle = rechteck(tmp_path / "r.ply")
    kopie = tmp_path / "kopie.ply"
    kopie.write_bytes(quelle.read_bytes().replace(b"1.0\n", b"1.0 \n", 1))
    cloud = {"provenance": {"derivedFrom": {"sha256": _sha256(quelle)}}}
    assert ist_selbstbezug(cloud, _sha256(quelle))
    assert not ist_selbstbezug(cloud, _sha256(kopie))
    assert not ist_selbstbezug({"provenance": {}}, _sha256(quelle))


def test_add_nimmt_mesh_in_zentimetern(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from scanview_import.mesh_convert import add_mesh

    _ohne_pdal(monkeypatch)
    pos = [[0, 0, 100], [400, 0, 100], [400, 250, 100], [0, 250, 100]]
    quelle = ply(tmp_path / "cm.ply", pos, [[0, 1, 2], [0, 2, 3]])
    m = wolke_aus_mesh(quelle, tmp_path / "pkg", dichte=300, unit="cm")
    assert m["layers"][0]["boundsWorld"][1][0] == pytest.approx(4.0, abs=0.01)
    # Gegenprobe: dieselbe Datei als Meter widerspricht der Einheit der Wolkenquelle.
    with pytest.raises(ValueError, match="Quelleneinheiten"):
        add_mesh(quelle, tmp_path / "pkg", same_frame=True, unit="m", dreiecke=0)
    nach = add_mesh(quelle, tmp_path / "pkg", same_frame=True, unit="cm", dreiecke=0)
    assert nach["layers"][-1]["frameCheck"]["selfReference"] is True


# --- Kommandozeile --------------------------------------------------------------------------------


def test_cli_weg_pflicht_und_exklusiv(tmp_path: Path) -> None:
    quelle = rechteck(tmp_path / "r.ply")
    for args in ([], ["--dichte", "5", "--nur-vertices"]):
        with pytest.raises(SystemExit) as e:
            main(["wolke-aus-mesh", str(quelle), str(tmp_path / "pkg"), "--unit", "m", *args])
        assert e.value.code == 2


def test_cli_schreibt_paket_und_draufsicht(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                           capsys: pytest.CaptureFixture[str]) -> None:
    _ohne_pdal(monkeypatch)
    quelle = rechteck(tmp_path / "r.ply", farbig=False)
    rc = main(["wolke-aus-mesh", str(quelle), str(tmp_path / "pkg"), "--nur-vertices",
               "--unit", "m"])
    assert rc == 0
    out = capsys.readouterr()
    assert json.loads(out.out)["layers"][0]["provenance"]["derivedFrom"]["methode"] == "vertices"
    assert "ohne Farbe" in out.err
    assert (tmp_path / "pkg/topview.png").is_file()
    # Zweiter Lauf auf dasselbe Ziel: Absage ohne Pfade, Exit 2.
    assert main(["wolke-aus-mesh", str(quelle), str(tmp_path / "pkg"), "--dichte", "1",
                 "--unit", "m"]) == 2
    err = capsys.readouterr().err
    assert err.startswith("Abgelehnt:") and str(tmp_path) not in err


@pytest.mark.docker
def test_paket_echt_mit_pdal(tmp_path: Path) -> None:
    from scanview_import.manifest_io import cloud_of

    quelle = farbdreieck(tmp_path / "f.ply")
    m = wolke_aus_mesh(quelle, tmp_path / "pkg", dichte=5000, seed=1, unit="m")
    assert cloud_of(m)["pointCount"] == 2500
    with laspy.open(tmp_path / "pkg" / cloud_of(m)["url"]) as f:
        assert f.header.point_count == 2500


# --- Streaming (binäres PLY als Memory-Map) -------------------------------------------------------

PLY_TYP = {"f8": "double", "f4": "float", "u1": "uchar", "u2": "ushort", "i1": "char"}


def ply_roh(path: Path, pos: Any, faces: Any, farben: Any = None, *, xyz: str = "f4",
            rgb: str = "u1", endian: str = "<", anzahl: Any = 3, rest: bytes = b"") -> Path:
    """Binäres Mesh-PLY mit wählbaren Typen (wie große Photogrammetrie-Exporte: float x,y,z)."""
    pos = np.asarray(pos)
    felder = [(c, endian + xyz) for c in "xyz"]
    kopf = "".join(f"property {PLY_TYP[xyz]} {c}\n" for c in "xyz")
    if farben is not None:
        felder += [(c, endian + rgb) for c in ("red", "green", "blue")]
        kopf += "".join(f"property {PLY_TYP[rgb]} {c}\n" for c in ("red", "green", "blue"))
    v = np.empty(len(pos), dtype=felder)
    v["x"], v["y"], v["z"] = pos.T
    if farben is not None:
        v["red"], v["green"], v["blue"] = np.asarray(farben).T
    f = np.empty(len(faces), dtype=[("n", "u1"), ("i", endian + "i4", (3,))])
    f["n"], f["i"] = anzahl, faces
    art = "binary_big_endian" if endian == ">" else "binary_little_endian"
    header = (
        f"ply\nformat {art} 1.0\ncomment synthetisch\nelement vertex {len(pos)}\n{kopf}"
        f"element face {len(faces)}\nproperty list uchar int vertex_indices\nend_header\n"
    )
    path.write_bytes(header.encode() + v.tobytes() + f.tobytes() + rest)
    return path


def gitter(n: int = 6, seed: int = 0) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Gewelltes n-mal-n-Gitter ohne doppelte Vertices, Zufallsfarben (uchar)."""
    rng = np.random.default_rng(seed)
    ii, jj = np.meshgrid(np.arange(n), np.arange(n), indexing="ij")
    pos = np.column_stack([ii.ravel() * 0.5, jj.ravel() * 0.25, np.sin(ii.ravel()) * 0.3])
    faces = []
    for i in range(n - 1):
        for j in range(n - 1):
            a, b, c, d = i * n + j, (i + 1) * n + j, (i + 1) * n + j + 1, i * n + j + 1
            faces += [[a, b, c], [a, c, d]]
    return pos, np.array(faces), rng.integers(0, 256, size=(n * n, 3))


def _quellen(path: Path, unit: str = "m", up: str | None = None) -> tuple[Any, Any]:
    from scanview_import.mesh_source import ply_kopf, resolve_mesh_source
    from scanview_import.wolke_aus_mesh import _MeshQuelle, _PlyQuelle

    source = resolve_mesh_source(path, None, unit, up)
    return _PlyQuelle(source, ply_kopf(path)), _MeshQuelle(read_mesh(path, None, unit, up))


def _laz(q: Any, ziel: Path, dichte: float | None, seed: int = 0) -> Any:
    from scanview_import.wolke_aus_mesh import _anzahl, _flaechen_summen, _grenzen, _schreiben

    lo, hi, n = _grenzen(q)
    summen = None if dichte is None else _flaechen_summen(q)
    if summen is not None and dichte is not None:
        n = _anzahl(float(summen.sum()), dichte)
    assert _schreiben(q, ziel, lo, hi, summen, n, seed) == n
    return laspy.read(ziel)


@pytest.mark.parametrize(("unit", "up", "endian"), [("m", None, "<"), ("cm", "y", ">")])
def test_streaming_gleich_bisherigem_weg(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                         unit: str, up: str | None, endian: str) -> None:
    # Bitgleich: Memory-Map-Weg und ganz geladenes Mesh (read_mesh) ergeben dasselbe LAZ —
    # Vertices und Abtastung, kleine Blöcke (mehrere Vertex-, Face- und Punktblöcke).
    from scanview_import import wolke_aus_mesh as modul

    for name, wert in (("VERTEX_BLOCK", 5), ("FLAECHEN_BLOCK", 7), ("BLOCK", 11)):
        monkeypatch.setattr(modul, name, wert)
    pos, faces, farben = gitter()
    quelle = ply_roh(tmp_path / "g.ply", pos * (100 if unit == "cm" else 1), faces, farben,
                     endian=endian)
    m = read_mesh(quelle, None, unit, up)
    e = m.positions[m.triangles]
    flaeche = 0.5 * np.linalg.norm(np.cross(e[:, 1] - e[:, 0], e[:, 2] - e[:, 0]), axis=1).sum()
    strom, speicher = _quellen(quelle, unit, up)
    try:
        for dichte in (None, 40.0):
            a = _laz(strom, tmp_path / f"a-{dichte}.laz", dichte, seed=3)
            b = _laz(speicher, tmp_path / f"b-{dichte}.laz", dichte, seed=3)
            assert len(a.points) == (36 if dichte is None else round(flaeche * 40))
            np.testing.assert_array_equal(a.header.offsets, b.header.offsets)
            for dim in ("X", "Y", "Z", "red", "green", "blue"):
                np.testing.assert_array_equal(a[dim], b[dim])
    finally:
        strom.close()
    # Gegenprobe: die LAZ-Koordinaten sind die (umgerechneten) Vertices selbst, Kopf-Bounds stimmen.
    erwartet = m.positions
    v = laspy.read(tmp_path / "a-None.laz")
    zurueck = np.column_stack([v.x, v.y, v.z])
    assert np.abs(zurueck - erwartet).max() <= 0.0005 + 1e-9
    np.testing.assert_allclose(v.header.mins, zurueck.min(axis=0), atol=1e-9)
    np.testing.assert_allclose(v.header.maxs, zurueck.max(axis=0), atol=1e-9)


@pytest.mark.parametrize(("rgb", "werte", "erwartet16"), [
    ("u1", [[0, 128, 255], [1, 2, 254], [255, 0, 7]], lambda w: w * 257),
    ("u2", [[0, 30000, 65535], [1, 2, 65534], [65535, 0, 7]], lambda w: w),
    ("f4", [[0.0, 0.5, 1.0], [0.25, 1e-4, 0.999], [1.0, 0.0, 0.1]],
     lambda w: np.rint(w.astype(np.float32).astype(np.float64) * 65535)),
])
def test_farbformate_auf_16_bit(tmp_path: Path, rgb: str, werte: Any, erwartet16: Any) -> None:
    from scanview_import.mesh_source import ply_kopf, resolve_mesh_source
    from scanview_import.wolke_aus_mesh import _PlyQuelle

    w = np.asarray(werte)
    quelle = ply_roh(tmp_path / "c.ply", [[0, 0, 0], [1, 0, 0], [0, 1, 0]], [[0, 1, 2]], w, rgb=rgb)
    q = _PlyQuelle(resolve_mesh_source(quelle, None, "m", None), ply_kopf(quelle))
    try:
        las = _laz(q, tmp_path / "c.laz", None)
    finally:
        q.close()
    zurueck = np.column_stack([las.red, las.green, las.blue]).astype(np.int64)
    np.testing.assert_array_equal(zurueck, erwartet16(w).astype(np.int64))
    if rgb == "u1":  # Gegenprobe: 8 bit nicht roh als 16 bit (sonst wäre alles fast schwarz)
        assert zurueck.max() == 65535


def _wolke_abgelehnt(tmp_path: Path, quelle: Path, muster: str, **kw: Any) -> None:
    with pytest.raises(ValueError, match=muster):
        wolke_aus_mesh(quelle, tmp_path / "pkg", unit="m", **({"nur_vertices": True} | kw))
    assert not (tmp_path / "pkg").exists()  # vor dem Anlegen abgelehnt


def test_negativkontrollen_streaming(tmp_path: Path) -> None:
    dreieck = [[0, 0, 0], [1, 0, 0], [0, 1, 0]]
    # 0 bis 255 als float wird nicht geraten (still auf 1 gekappt wäre weiß statt farbig).
    _wolke_abgelehnt(tmp_path, ply_roh(tmp_path / "a.ply", dreieck, [[0, 1, 2]],
                                       [[200.0, 10.0, 0.0]] * 3, rgb="f4"), r"\[0, 1\]")
    _wolke_abgelehnt(tmp_path, ply_roh(tmp_path / "b.ply", dreieck, [[0, 1, 2]],
                                       [[-1, 0, 0]] * 3, rgb="i1"), "vorzeichenlos")
    voll = ply_roh(tmp_path / "c.ply", dreieck, [[0, 1, 2]])
    kurz = tmp_path / "kurz.ply"
    kurz.write_bytes(voll.read_bytes()[:-1])
    _wolke_abgelehnt(tmp_path, kurz, "unvollständig")
    _wolke_abgelehnt(tmp_path, ply_roh(tmp_path / "d.ply", dreieck, [[0, 1, 2]], rest=b"x"),
                     "nach dem letzten Face")
    _wolke_abgelehnt(tmp_path, ply_roh(tmp_path / "e.ply", dreieck, [[0, 1, 2]], anzahl=4),
                     "trianguliert", dichte=10.0, nur_vertices=False)
    _wolke_abgelehnt(tmp_path, ply_roh(tmp_path / "f.ply", dreieck, [[0, 1, 3]]),
                     "außerhalb des Vertexpuffers")
    _wolke_abgelehnt(tmp_path, ply_roh(tmp_path / "g.ply", dreieck, [[0, 1, -1]]),
                     "außerhalb des Vertexpuffers", dichte=10.0, nur_vertices=False)
    _wolke_abgelehnt(tmp_path, ply_roh(tmp_path / "h.ply", [[0, 0, np.nan], *dreieck[1:]],
                                       [[0, 1, 2]]), "nicht-endlich")
    # Gegenprobe: dieselbe Datei ohne Fehler wird angenommen (bis zum PDAL-Schritt).
    from scanview_import.mesh_source import ply_kopf, resolve_mesh_source
    from scanview_import.wolke_aus_mesh import _grenzen, _PlyQuelle

    q = _PlyQuelle(resolve_mesh_source(voll, None, "m", None), ply_kopf(voll))
    try:
        assert _grenzen(q)[2] == 3
    finally:
        q.close()


def test_binaeres_ply_wird_nie_ganz_geladen(tmp_path: Path,
                                            monkeypatch: pytest.MonkeyPatch) -> None:
    # Der Streaming-Weg ruft read_mesh nicht auf; ASCII-PLY dagegen schon (Gegenprobe).
    from scanview_import import wolke_aus_mesh as modul
    from scanview_import.manifest_io import cloud_of

    _ohne_pdal(monkeypatch)

    def verboten(*_: Any, **__: Any) -> Any:
        raise AssertionError("read_mesh im Streaming-Weg")

    monkeypatch.setattr(modul, "read_mesh", verboten)
    pos, faces, farben = gitter()
    m = wolke_aus_mesh(ply_roh(tmp_path / "g.ply", pos, faces, farben), tmp_path / "pkg",
                       dichte=20, unit="m")
    assert cloud_of(m)["pointCount"] == cloud_of(m)["provenance"]["derivedFrom"]["punkte"] > 0
    ascii_ply = tmp_path / "a.ply"
    ascii_ply.write_text(
        "ply\nformat ascii 1.0\nelement vertex 3\nproperty float x\nproperty float y\n"
        "property float z\nelement face 1\nproperty list uchar int vertex_indices\nend_header\n"
        "0 0 0\n1 0 0\n0 1 0\n3 0 1 2\n"
    )
    with pytest.raises(AssertionError, match="read_mesh"):
        wolke_aus_mesh(ascii_ply, tmp_path / "pkg2", nur_vertices=True, unit="m")


def test_doppelte_vertices_streaming_behalten(tmp_path: Path, monkeypatch: pytest.MonkeyPatch
                                              ) -> None:
    # Dokumentierter Unterschied: binäres PLY behält exakt doppelte Positionen (kein globaler
    # Abgleich im Streaming), ein geladenes Mesh (hier ASCII-PLY) entfernt sie.
    from scanview_import.manifest_io import cloud_of

    _ohne_pdal(monkeypatch)
    pos = [[0, 0, 0], [1, 0, 0], [0, 1, 0], [1, 0, 0], [1, 1, 0]]
    faces = [[0, 1, 2], [3, 4, 2]]
    binaer = wolke_aus_mesh(ply_roh(tmp_path / "b.ply", pos, faces), tmp_path / "pb",
                            nur_vertices=True, unit="m")
    zeilen = "".join(f"{x} {y} {z}\n" for x, y, z in pos) + "3 0 1 2\n3 3 4 2\n"
    (tmp_path / "a.ply").write_text(
        "ply\nformat ascii 1.0\nelement vertex 5\nproperty float x\nproperty float y\n"
        "property float z\nelement face 2\nproperty list uchar int vertex_indices\nend_header\n"
        + zeilen
    )
    geladen = wolke_aus_mesh(tmp_path / "a.ply", tmp_path / "pa", nur_vertices=True, unit="m")
    assert cloud_of(binaer)["pointCount"] == 5
    assert cloud_of(binaer)["provenance"]["derivedFrom"]["doppelte"] == "behalten"
    assert cloud_of(geladen)["pointCount"] == 4
    assert cloud_of(geladen)["provenance"]["derivedFrom"]["doppelte"] == "entfernt"


# --- Exit-Codes und Aufräumen ---------------------------------------------------------------------


def test_pdal_fehler_exit_1_und_ziel_aufgeraeumt(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                 capsys: pytest.CaptureFixture[str]) -> None:
    def kaputt(*_: Any, **__: Any) -> RunStats:
        raise ValueError(f"PDAL lehnt ab: {tmp_path}/geheim/pfad.laz")

    monkeypatch.setattr(point_convert, "run_pipeline", kaputt)
    quelle = rechteck(tmp_path / "r.ply")
    assert main(["wolke-aus-mesh", str(quelle), str(tmp_path / "neu"), "--nur-vertices",
                 "--unit", "m"]) == 1
    err = capsys.readouterr().err
    assert err.startswith("Wolke aus Mesh abgebrochen:") and str(tmp_path) not in err
    assert not (tmp_path / "neu").exists()
    assert not list(tmp_path.glob(".wolke-aus-mesh-*"))
    # Vorhandener Zielordner: nur Angelegtes verschwindet, Fremdes bleibt.
    (tmp_path / "da").mkdir()
    (tmp_path / "da" / "notiz.txt").write_text("bleibt")
    assert main(["wolke-aus-mesh", str(quelle), str(tmp_path / "da"), "--dichte", "5",
                 "--unit", "m"]) == 1
    assert sorted(p.name for p in (tmp_path / "da").iterdir()) == ["notiz.txt"]


def test_draufsicht_fehler_exit_1(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                  capsys: pytest.CaptureFixture[str]) -> None:
    from scanview_import import overview

    _ohne_pdal(monkeypatch)

    def kaputt(*_: Any, **__: Any) -> Any:
        raise OSError("Platte voll")

    monkeypatch.setattr(overview, "build_overview", kaputt)
    rc = main(["wolke-aus-mesh", str(rechteck(tmp_path / "r.ply")), str(tmp_path / "neu"),
               "--nur-vertices", "--unit", "m"])
    assert rc == 1 and "Platte voll" in capsys.readouterr().err
    assert not (tmp_path / "neu").exists()


def test_unbekannter_modus_abgelehnt(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="Modus"):
        wolke_aus_mesh(rechteck(tmp_path / "r.ply"), tmp_path / "pkg", nur_vertices=True,
                       unit="m", mode="schnell")
    assert not (tmp_path / "pkg").exists()


# --- Float32-Wächter (wie add) --------------------------------------------------------------------

#: Synthetische Lage in UTM-Größe: Float32 rastert dort auf 0,5 m (Wächter ab 16 384 m).
UTM = np.array([500_000.0, 5_000_000.0, 50.0])
GROB = [[0, 0, 0], [8, 0, 0], [0, 8, 0], [8, 8, 0]]


def test_float32_streaming_abgelehnt_ausser_mit_freigabe(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str]) -> None:
    from scanview_import.manifest_io import cloud_of

    quelle = ply_roh(tmp_path / "utm.ply", np.asarray(GROB) + UTM, [[0, 1, 2], [1, 3, 2]])
    # Ohne Freigabe: Abbruch vor dem Anlegen des Ziels, Meldung nennt den Ausweg.
    _wolke_abgelehnt(tmp_path, quelle, "Float32.*--float32-zulassen")
    assert main(["wolke-aus-mesh", str(quelle), str(tmp_path / "pkg"), "--nur-vertices",
                 "--unit", "m"]) == 2
    err = capsys.readouterr().err
    assert err.startswith("Abgelehnt:") and "Float32" in err and str(tmp_path) not in err
    assert not (tmp_path / "pkg").exists()
    # Mit Freigabe: genau eine Warnung, Vermerk in derivedFrom.
    _ohne_pdal(monkeypatch)
    rc = main(["wolke-aus-mesh", str(quelle), str(tmp_path / "pkg"), "--nur-vertices",
               "--unit", "m", "--float32-zulassen"])
    assert rc == 0
    out = capsys.readouterr()
    assert out.err.count("WARNUNG Mesh speichert Positionen in einfacher Genauigkeit") == 1
    abgeleitet = cloud_of(json.loads(out.out))["provenance"]["derivedFrom"]
    assert abgeleitet["float32Zulassen"] is True and abgeleitet["punkte"] == 4


def test_float32_klein_und_double_ohne_waechter(tmp_path: Path,
                                                monkeypatch: pytest.MonkeyPatch) -> None:
    from scanview_import.manifest_io import cloud_of

    _ohne_pdal(monkeypatch)
    # Gegenproben: Float32 in lokalen Koordinaten und Double in UTM-Größe bestehen ohne Freigabe,
    # und ohne Freigabe steht kein Vermerk in derivedFrom.
    klein = ply_roh(tmp_path / "klein.ply", GROB, [[0, 1, 2], [1, 3, 2]])
    m = wolke_aus_mesh(klein, tmp_path / "a", nur_vertices=True, unit="m")
    assert "float32Zulassen" not in cloud_of(m)["provenance"]["derivedFrom"]
    double = ply_roh(tmp_path / "double.ply", np.asarray(GROB) + UTM, [[0, 1, 2], [1, 3, 2]],
                     xyz="f8")
    wolke_aus_mesh(double, tmp_path / "b", nur_vertices=True, unit="m")


def test_float32_geladener_weg_reicht_freigabe_durch(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str]) -> None:
    from scanview_import.manifest_io import cloud_of

    # ASCII-PLY geht über read_mesh: derselbe Wächter, dieselbe Freigabe.
    ecken = np.asarray(GROB[:3]) + UTM
    quelle = tmp_path / "utm-ascii.ply"
    quelle.write_text(
        "ply\nformat ascii 1.0\nelement vertex 3\nproperty float x\nproperty float y\n"
        "property float z\nelement face 1\nproperty list uchar int vertex_indices\nend_header\n"
        + "".join(f"{x} {y} {z}\n" for x, y, z in ecken) + "3 0 1 2\n")
    _wolke_abgelehnt(tmp_path, quelle, "Float32.*--float32-zulassen")
    _ohne_pdal(monkeypatch)
    m = wolke_aus_mesh(quelle, tmp_path / "pkg", nur_vertices=True, unit="m",
                       float32_zulassen=True)
    assert cloud_of(m)["provenance"]["derivedFrom"]["float32Zulassen"] is True
    assert capsys.readouterr().err.count("WARNUNG Mesh speichert Positionen") == 1
