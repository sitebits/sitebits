"""Auslagerung großer PLY: dieselben Kacheln wie im Speicher, nur in Stücken und mit Platte."""

import json
from pathlib import Path

import numpy as np
import pytest

from scanview_import.kacheln import auslagern, kacheln
from scanview_import.mesh_source import read_mesh


def ply(path: Path, positions: np.ndarray, faces: np.ndarray, colors: np.ndarray | None = None,
        counts: np.ndarray | None = None) -> Path:
    """Binäres PLY wie aus Photogrammetrie-Werkzeugen: float xyz, float rgb, list uchar int."""
    props = "property float x\nproperty float y\nproperty float z\n"
    if colors is not None:
        props += "property float red\nproperty float green\nproperty float blue\n"
    header = (
        f"ply\nformat binary_little_endian 1.0\nelement vertex {len(positions)}\n{props}"
        f"element face {len(faces)}\nproperty list uchar int vertex_indices\nend_header\n"
    )
    with path.open("wb") as f:
        f.write(header.encode())
        columns = [positions] if colors is None else [positions, colors]
        np.concatenate(columns, axis=1).astype("<f4").tofile(f)
        record = np.empty(len(faces), dtype=[("n", "u1"), ("v", "<i4", (3,))])
        record["n"] = 3 if counts is None else counts
        record["v"] = faces
        record.tofile(f)
    return path


def hoehenfeld(n: int, *, raster: bool = False, seed: int = 3) -> tuple[np.ndarray, np.ndarray]:
    """Gemischte Flächenfolge; ``raster``: ganzzahlige Koordinaten, viele gleiche Schwerpunkte."""
    rng = np.random.default_rng(seed)
    x, y = np.meshgrid(np.arange(n, dtype=float), np.arange(n, dtype=float))
    welle = 0.3 * np.sin(x / 3) * np.cos(y / 4) + rng.normal(0, 0.01, x.shape)
    z = np.zeros_like(x) if raster else welle
    positions = np.column_stack([x.ravel() + 1000, y.ravel() + 2000, z.ravel() + 30])
    i = np.arange(n - 1)
    a = (i[None, :] + n * i[:, None]).ravel()
    faces = np.column_stack([a, a + 1, a + n, a + 1, a + n + 1, a + n]).reshape(-1, 3)
    return positions, faces[rng.permutation(len(faces))]


def _dateien(root: Path) -> dict[str, bytes]:
    return {str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*"))
            if p.is_file() and p.name != "kacheln-log.json"}


def _klein(monkeypatch: pytest.MonkeyPatch) -> None:
    # Kleine Stücke und eine kleine Auswahlgrenze: mehrere Lesestücke, Histogrammsuche mit Stufen.
    monkeypatch.setattr(auslagern, "STUECK", 257)
    monkeypatch.setattr(auslagern, "SAMMEL_BLOCK", 5)
    monkeypatch.setattr(auslagern, "AUSWAHL_GRENZE", 40)
    monkeypatch.setattr(auslagern, "_FAECHER", 8)


BUDGET = dict(max_dreiecke=400, blatt_dreiecke=200, jobs=1, lokal=True)


@pytest.mark.parametrize("raster", [False, True])
def test_ausgelagert_bitgleich_mit_speicherweg(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, raster: bool
) -> None:
    positions, faces = hoehenfeld(34, raster=raster)
    # Ein unbenutzter Vertex außerhalb: die Wurzelhülle zählt wie im Speicher alle Vertices.
    positions = np.vstack([positions, [990.0, 1990.0, 25.0]])
    colors = np.random.default_rng(5).random((len(positions), 3))
    path = ply(tmp_path / "quelle.ply", positions, faces, colors)
    speicher = kacheln(path, tmp_path / "speicher", auslagern_ab=10**9, **BUDGET)
    _klein(monkeypatch)
    aus = kacheln(path, tmp_path / "aus", auslagern_ab=500, **BUDGET)
    lesen = next(m for m in aus["measurements"] if m["phase"] == "lesen")
    assert lesen["ausgelagert"] is True and lesen["triangles"] == len(faces)
    assert speicher["tiles"] == aus["tiles"] > 8
    assert _dateien(tmp_path / "speicher") == _dateien(tmp_path / "aus")
    # Zwischenstände sind weg; die Ausgabe enthält nur Kacheln, Tileset und Log.
    assert not list((tmp_path / "aus").glob(".kacheln-auslagerung-*"))


def test_mediansuche_trifft_den_rang_bei_gleichstaenden(monkeypatch: pytest.MonkeyPatch,
                                                         tmp_path: Path) -> None:
    """Gegen die Speicherreihenfolge: stabile Sortierung nach jedem Vorfahrenschnitt."""
    _klein(monkeypatch)
    positions, faces = hoehenfeld(20, raster=True)
    path = ply(tmp_path / "q.ply", positions, faces)
    source = read_mesh(path, unit="m", up="z")
    quelle = auslagern.Quelle(path, auslagern.ply_kopf(path), source.source, tmp_path)
    huelle = quelle.vorbereiten(lambda p: p)
    wurzel = auslagern.Knoten.wurzel(quelle, huelle)
    centers = source.positions[source.triangles].mean(axis=1)
    for achsen in [(0,), (1,), (0, 1), (1, 0, 1)]:
        knoten = auslagern.Knoten(quelle, None, wurzel.anzahl, wurzel.low, wurzel.high,
                                  wurzel.cmin, wurzel.cmax, achsen[:-1])
        order = auslagern._reihenfolge(centers, achsen)
        for rang in (0, 1, len(order) // 2, len(order) - 1):
            schwelle = knoten._schwelle(achsen[-1], rang)
            assert schwelle.src == order[rang]
            left = auslagern._links(centers, np.arange(len(centers)), achsen, schwelle)
            assert set(np.flatnonzero(left)) == set(order[:rang + 1])


def test_gepackt_und_geprueft(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from scanview_import.mesh_verify import verify_mesh

    positions, faces = hoehenfeld(24)
    path = ply(tmp_path / "quelle.ply", positions, faces, np.full((len(positions), 3), 0.5))
    _klein(monkeypatch)
    budget = {**BUDGET, "lokal": False}
    report = kacheln(path, tmp_path / "aus", auslagern_ab=300, packen=True, crs="EPSG:25833",
                     hoehe="DHHN2016", arbeitsordner=tmp_path / "arbeit", **budget)
    assert report["sourceTriangles"] == len(faces)
    manifest = json.loads((tmp_path / "aus/paket/project.json").read_text())
    assert manifest["layers"][0]["sourceTriangleCount"] == len(faces)
    assert verify_mesh(path, tmp_path / "aus/paket")["ok"] is True
    assert list((tmp_path / "arbeit").iterdir()) == []


def test_fehler_raeumt_arbeitsordner_auf(tmp_path: Path) -> None:
    positions, faces = hoehenfeld(24)
    faces = faces.copy()
    faces[-1, 0] = len(positions)  # Index außerhalb, erst beim Durchlauf der Flächen sichtbar
    path = ply(tmp_path / "quelle.ply", positions, faces)
    with pytest.raises(ValueError, match="außerhalb des Vertexpuffers"):
        kacheln(path, tmp_path / "aus", auslagern_ab=300, arbeitsordner=tmp_path / "arbeit",
                **BUDGET)
    assert list((tmp_path / "arbeit").iterdir()) == []


def test_ply_leser_ohne_schleife_und_mit_polygon(tmp_path: Path) -> None:
    positions, faces = hoehenfeld(6)
    mesh = read_mesh(ply(tmp_path / "fest.ply", positions, faces), unit="m")
    assert np.array_equal(mesh.triangles, faces)
    assert mesh.triangles.dtype == np.uint32
    counts = np.full(len(faces), 3)
    counts[4] = 4
    with pytest.raises(ValueError, match="nur triangulierte"):
        read_mesh(ply(tmp_path / "quad.ply", positions, faces, counts=counts), unit="m")
    negative = faces.copy()
    negative[2, 1] = -1
    with pytest.raises(ValueError, match="nur triangulierte"):
        read_mesh(ply(tmp_path / "neg.ply", positions, negative), unit="m")


def test_auslagern_ab_unter_blattbudget_abgelehnt(tmp_path: Path) -> None:
    positions, faces = hoehenfeld(6)
    path = ply(tmp_path / "q.ply", positions, faces)
    with pytest.raises(ValueError, match="auslagern-ab"):
        kacheln(path, tmp_path / "aus", auslagern_ab=100, **BUDGET)


def test_distanz_threads_aendern_nichts(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from scanview_import.kacheln import projektion

    positions, faces = hoehenfeld(40)
    mesh = read_mesh(ply(tmp_path / "q.ply", positions, faces), unit="m", up="z")
    punkte = np.random.default_rng(9).random((30_000, 3)) * [40, 40, 1] + [1000, 2000, 29.5]
    index = projektion._ObereDistanz(mesh)
    monkeypatch.setattr(projektion, "DISTANZ_THREADS", 1)
    seriell = index.distance(punkte)
    monkeypatch.setattr(projektion, "DISTANZ_THREADS", 8)
    assert np.array_equal(index.distance(punkte), seriell)


def _ply_double(path: Path, positions: np.ndarray, faces: np.ndarray) -> Path:
    header = (
        f"ply\nformat binary_little_endian 1.0\nelement vertex {len(positions)}\n"
        "property double x\nproperty double y\nproperty double z\n"
        f"element face {len(faces)}\nproperty list uchar int vertex_indices\nend_header\n"
    )
    with path.open("wb") as f:
        f.write(header.encode())
        positions.astype("<f8").tofile(f)
        record = np.empty(len(faces), dtype=[("n", "u1"), ("v", "<i4", (3,))])
        record["n"], record["v"] = 3, faces
        record.tofile(f)
    return path


@pytest.mark.parametrize("ausgelagert", [False, True])
def test_float32_mit_grossen_koordinaten(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys, ausgelagert: bool
) -> None:
    """Wie bei E57: Float32 rastert UTM-Koordinaten auf Zentimeter; Abbruch ohne Freigabe."""
    positions, faces = hoehenfeld(24)
    utm = positions + [364_000, 5_804_000, 0]
    path = ply(tmp_path / "utm.ply", utm, faces)
    ab = 300 if ausgelagert else 10**9
    if ausgelagert:
        _klein(monkeypatch)
    with pytest.raises(ValueError, match=r"Float32.*--float32-zulassen"):
        kacheln(path, tmp_path / "aus", auslagern_ab=ab, arbeitsordner=tmp_path / "arbeit",
                **BUDGET)
    arbeit = tmp_path / "arbeit"
    assert not arbeit.exists() or list(arbeit.iterdir()) == []
    capsys.readouterr()
    report = kacheln(path, tmp_path / "frei", auslagern_ab=ab, float32_zulassen=True, **BUDGET)
    lesen = next(m for m in report["measurements"] if m["phase"] == "lesen")
    assert lesen["ausgelagert"] is ausgelagert
    assert "WARNUNG Mesh speichert Positionen in einfacher Genauigkeit" in capsys.readouterr().err
    # Kleine Koordinaten in Float32 und große in Float64 sind kein Fall für den Wächter.
    kacheln(ply(tmp_path / "klein.ply", positions, faces), tmp_path / "k", auslagern_ab=ab,
            **BUDGET)
    kacheln(_ply_double(tmp_path / "d.ply", utm, faces), tmp_path / "d", auslagern_ab=ab,
            **BUDGET)


def test_verwaiste_zwischenstaende_gemeldet(tmp_path: Path, capsys) -> None:
    positions, faces = hoehenfeld(12)
    path = ply(tmp_path / "q.ply", positions, faces)
    # Rest eines hart abgebrochenen Laufs im Ausgabeordner: klare Meldung statt „nicht leer“.
    (tmp_path / "aus/.kacheln-auslagerung-abc123").mkdir(parents=True)
    with pytest.raises(ValueError, match=r"abgebrochenen Laufs.*kacheln-auslagerung-abc123"):
        kacheln(path, tmp_path / "aus", **BUDGET)
    assert (tmp_path / "aus/.kacheln-auslagerung-abc123").is_dir()  # nie selbst gelöscht
    # In einem eigenen Arbeitsordner: Warnung, der Lauf startet trotzdem.
    (tmp_path / "arbeit/.kacheln-auslagerung-alt").mkdir(parents=True)
    kacheln(path, tmp_path / "neu", arbeitsordner=tmp_path / "arbeit", **BUDGET)
    assert "WARNUNG Zwischenstände" in capsys.readouterr().err
    assert (tmp_path / "arbeit/.kacheln-auslagerung-alt").is_dir()


@pytest.mark.parametrize("art", ["ascii", "polygon"])
def test_langsamer_speicherweg_gewarnt(tmp_path: Path, art: str) -> None:
    positions, faces = hoehenfeld(24)
    if art == "ascii":
        path = tmp_path / "q.ply"
        zeilen = [f"{x} {y} {z}" for x, y, z in positions]
        zeilen += [f"3 {a} {b} {c}" for a, b, c in faces]
        path.write_text(
            f"ply\nformat ascii 1.0\nelement vertex {len(positions)}\nproperty double x\n"
            f"property double y\nproperty double z\nelement face {len(faces)}\n"
            "property list uchar int vertex_indices\nend_header\n" + "\n".join(zeilen) + "\n")
    else:
        # Binär, aber mit angehängten Bytes: keine festen Datensätze, also kein Auslagern.
        path = ply(tmp_path / "q.ply", positions, faces)
        with path.open("ab") as f:
            f.write(b"\0")
    report = kacheln(path, tmp_path / "aus", auslagern_ab=300, **BUDGET)
    warnung = [m["warning"] for m in report["measurements"] if m["phase"] == "warnung"]
    erwartet = "langsam und vollständig" if art == "ascii" else "Flächen wird vollständig"
    assert any(f"{erwartet} im Speicher" in w for w in warnung)
    klein = kacheln(path, tmp_path / "klein", auslagern_ab=10**6, **BUDGET)
    assert not any("im Speicher" in m.get("warning", "") for m in klein["measurements"])


def _blatt_farben(root: Path) -> np.ndarray:
    """COLOR_0 aller Blattkacheln (Knoten ohne Kinder), so wie sie in der GLB stehen."""
    import pygltflib as g

    def blaetter(node: dict) -> list[str]:
        kinder = node.get("children", [])
        if not kinder:
            return [node["content"]["uri"]] if "content" in node else []
        return [uri for kind in kinder for uri in blaetter(kind)]

    zeilen = []
    for uri in blaetter(json.loads((root / "tileset.json").read_text())["root"]):
        doc = g.GLTF2().load(str(root / uri))
        blob = doc.binary_blob()
        for prim in doc.meshes[0].primitives:
            acc = doc.accessors[prim.attributes.COLOR_0]
            view = doc.bufferViews[acc.bufferView]
            start = view.byteOffset + (acc.byteOffset or 0)
            zeilen.append(np.frombuffer(blob, "<f4", acc.count * 3, start).reshape(-1, 3))
    return np.concatenate(zeilen)


def test_ausgelagert_quellrahmen_und_farbraum_wie_speicherweg(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Quellrahmen und sRGB→linear gelten im Auslagerungsweg genauso wie im Speicher."""
    from scipy.spatial import cKDTree

    from scanview_import.farbraum import srgb_to_linear

    positions, faces = hoehenfeld(34)
    colors = np.random.default_rng(9).random((len(positions), 3)).astype(np.float32)
    path = ply(tmp_path / "quelle.ply", positions, faces, colors)
    # 90° um z mit Versatz: (x, y, z) → (-y, x, z) + t; von Hand: x' ∈ [-2033, -2000] + 100.
    rahmen = tmp_path / "rahmen.json"
    rahmen.write_text(json.dumps({"R": [[0, -1, 0], [1, 0, 0], [0, 0, 1]], "t": [100, 0, 0],
                                  "herkunft": "synthetisch"}))
    speicher = kacheln(path, tmp_path / "speicher", auslagern_ab=10**9, quellrahmen=rahmen,
                       **BUDGET)
    _klein(monkeypatch)
    aus = kacheln(path, tmp_path / "aus", auslagern_ab=500, quellrahmen=rahmen, **BUDGET)
    assert next(m for m in aus["measurements"] if m["phase"] == "lesen")["ausgelagert"] is True
    assert _dateien(tmp_path / "speicher") == _dateien(tmp_path / "aus")
    assert aus["sourceOptions"]["quellrahmen"] == speicher["sourceOptions"]["quellrahmen"]
    box = np.asarray(json.loads((tmp_path / "aus" / "tileset.json").read_text())["root"]
                     ["boundingVolume"]["box"])
    extent = np.abs(box[3:].reshape(3, 3)).sum(axis=0)
    np.testing.assert_allclose((box[:3] - extent)[:2], [-2033 + 100, 1000], atol=1e-3)
    np.testing.assert_allclose((box[:3] + extent)[:2], [-2000 + 100, 1033], atol=1e-3)
    # Farben: jede Blattfarbe ist die linear umgerechnete Quellfarbe, nicht die rohe sRGB-Farbe.
    blatt = _blatt_farben(tmp_path / "aus")
    abstand, _ = cKDTree(srgb_to_linear(colors).astype(np.float64)).query(blatt)
    assert abstand.max() < 1e-6
    roh, _ = cKDTree(colors.astype(np.float64)).query(blatt)
    assert roh.max() > 0.05
    # Negativkontrolle: ohne Quellrahmen andere Kacheln.
    ohne = kacheln(path, tmp_path / "ohne", auslagern_ab=500, **BUDGET)
    assert "quellrahmen" not in ohne["sourceOptions"]
    assert _dateien(tmp_path / "ohne") != _dateien(tmp_path / "aus")
