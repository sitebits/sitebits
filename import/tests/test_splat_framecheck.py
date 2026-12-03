"""Splat-frameCheck: Oberflächen-Splats im Grundriss der Referenz belegen die Lage (synthetisch)."""

import json
from pathlib import Path

import laspy
import numpy as np
import pytest
from scipy.spatial import cKDTree

from scanview_import.cli import main
from scanview_import.mesh_frame import sample_cloud
from scanview_import.splat_convert import MIN_COVERED_FRACTION, _cap, check_frame
from scanview_import.splat_source import Gaussians
from tests.test_splat_convert import fixture_package

ORIGIN = np.array([500000.0, 5800000.0, 40.0])
CLOUD = {"id": "punkte", "url": "cloud.las"}


def _cloud(pkg: Path, terrain_m: float = 0.1, size_m: float = 30) -> np.ndarray:
    """Sehr dichte Fläche (2 mm Raster, 2 m Kante) in einem Gelände (Raster terrain_m)."""
    g = np.arange(0, 2, 0.002)
    dense = np.column_stack([np.repeat(g, len(g)), np.tile(g, len(g)), np.zeros(len(g) ** 2)])
    t = np.arange(1 - size_m / 2, 1 + size_m / 2, terrain_m)
    terrain = np.column_stack([np.repeat(t, len(t)), np.tile(t, len(t)),
                               np.full(len(t) ** 2, -0.5)])
    xyz = np.concatenate([dense, terrain[(terrain[:, :2] < -0.5).any(1)
                                         | (terrain[:, :2] > 2.5).any(1)]])
    return _write_las(pkg, xyz)


def _write_las(pkg: Path, xyz: np.ndarray) -> np.ndarray:
    xyz = xyz + ORIGIN
    header = laspy.LasHeader(point_format=3, version="1.2")
    header.scales = [0.0001] * 3
    header.offsets = ORIGIN
    las = laspy.LasData(header)
    las.x, las.y, las.z = xyz.T
    pkg.mkdir()
    las.write(pkg / "cloud.las")
    return np.column_stack([las.x, las.y, las.z])


def _scene(n_surface: int = 5000, n_large: int = 3000, n_float: int = 100, n_clear: int = 1000,
           shift: float = 0.0) -> Gaussians:
    rng = np.random.default_rng(7)

    def plane(n: int, z: float) -> np.ndarray:
        return np.column_stack([rng.uniform(0.1, 1.9, (n, 2)), np.full(n, z)])

    surface = plane(n_surface, 0.0)
    surface[:, 2] += rng.normal(0, 0.001, n_surface) + shift
    parts = [  # (Zentren, größte Achse, Opacity)
        (surface, 0.005, 0.9),
        (plane(n_large, 0.3), 0.1, 0.9),  # große, unscharfe Splats über der Fläche
        # kleine Schwebe-Splats in der Höhenspanne der Wolke: bleiben drin, werden berichtet
        (plane(n_float, 0.4), 0.005, 0.9),
        (plane(n_clear, 0.6), 0.005, 0.1),  # durchsichtig
    ]
    centers = np.concatenate([p[0] for p in parts]) + ORIGIN
    scale = np.concatenate([np.full(len(p[0]), p[1]) for p in parts])
    n = len(centers)
    return Gaussians(
        centers,
        np.column_stack([scale, scale / 2, scale / 4]),
        np.tile([0.0, 0, 0, 1], (n, 1)),
        np.concatenate([np.full(len(p[0]), p[2]) for p in parts]),
        np.full((n, 3), 0.5),
    )


def _read(pkg: Path) -> np.ndarray:
    las = laspy.read(pkg / "cloud.las")
    return np.column_stack([las.x, las.y, las.z])


def _covered_sample(cloud: np.ndarray, g: Gaussians) -> np.ndarray:
    """Unabhängig nachgerechnet: Oberflächen-Splats in belegten 0,5-m-Zellen (nur xy, kein
    Höhenfilter wie im Import)."""
    eligible = g.centers[(g.opacities >= 0.5) & (g.scales.max(1) <= 0.02)]
    cells = {tuple(c) for c in np.floor(cloud[:, :2] / 0.5).astype(int)}
    inside = np.array([tuple(c) in cells for c in np.floor(eligible[:, :2] / 0.5).astype(int)])
    covered = eligible[inside]
    return covered[np.random.default_rng(42).choice(len(covered), len(covered), replace=False)]


def test_oberflaechen_splats_bestehen_wo_alle_deckenden_scheitern(tmp_path: Path) -> None:
    pkg = tmp_path / "pkg"
    _cloud(pkg)
    g = _scene()
    # Bisheriges Verhalten: jede deckende Gaussian zählt (keine Größengrenze).
    alt = check_frame(pkg, CLOUD, g, max_scale_m=10.0)
    assert not alt["ok"] and alt["p95M"] > 0.25
    neu = check_frame(pkg, CLOUD, g)
    assert neu["ok"], neu
    assert (neu["totalSplats"], neu["belowOpacity"], neu["excludedLargeSplats"],
            neu["eligibleSplats"]) == (9100, 1000, 3000, 5100)
    assert neu["samples"] == 5100 and neu["maxScaleM"] == 0.02
    # Schwebe-Splats werden nicht weggerechnet, sondern als Anteil berichtet.
    assert neu["maxM"] > 0.35
    assert neu["fractionBelow5cm"] == pytest.approx(5000 / 5100)
    assert neu["fractionBelow1cm"] == pytest.approx(5000 / 5100)
    assert neu["cloudSampling"] == "lokal" and neu["cloudCellCap"] is None
    assert (neu["outsideReference"], neu["coveredFraction"]) == (0, 1.0)
    assert neu["within"] == "referenceFootprint0.5m"
    assert neu["cloudHeightRangeM"] == pytest.approx([ORIGIN[2] - 0.5, ORIGIN[2]])
    assert neu["cloudSamples"] == neu["cloudCandidates"]
    assert neu == check_frame(pkg, CLOUD, g)  # deterministisch


def test_lokale_wolke_misst_wie_die_ganze_wolke(tmp_path: Path) -> None:
    pkg = tmp_path / "pkg"
    full = _cloud(pkg)
    g = _scene()
    check = check_frame(pkg, CLOUD, g)
    # Unabhängig: dieselbe Stichprobe gegen die vollständige Wolke.
    sel = _covered_sample(full, g)
    d = cKDTree(full - ORIGIN).query(sel - ORIGIN)[0]
    assert check["p50M"] == pytest.approx(np.quantile(d, 0.5), abs=1e-9)
    assert check["p95M"] == pytest.approx(np.quantile(d, 0.95), abs=1e-9)
    assert check["maxM"] == pytest.approx(d.max(), abs=1e-9)


def test_budget_duennt_zellen_gleichmaessig_statt_global(tmp_path: Path) -> None:
    pkg = tmp_path / "pkg"
    _cloud(pkg, terrain_m=0.025, size_m=40)  # Gelände überwiegt: 2,5 Mio gegen 1 Mio Punkte
    g = _scene()
    budget = 100_000
    check = check_frame(pkg, CLOUD, g, cloud_budget=budget)
    assert check["cloudCandidates"] > budget and check["cappedCells"] > 0
    assert 0.9 * budget < check["cloudSamples"] <= 1.05 * budget
    # Gleich viele global gezogene Punkte liegen größtenteils im Gelände: p50 bläht sich auf.
    sel = _covered_sample(_read(pkg), g)
    glob = sample_cloud(pkg / "cloud.las", count=check["cloudSamples"])
    d_glob = cKDTree(glob - ORIGIN).query(sel - ORIGIN)[0]
    assert check["p50M"] < 0.75 * np.quantile(d_glob, 0.5)


def test_cap_haelt_budget_und_schont_kleine_zellen() -> None:
    counts = np.array([5, 10, 1000, 4000])
    cap = _cap(counts, 1015)
    assert np.minimum(counts, cap).sum() <= 1015
    assert np.minimum(counts, cap + 1).sum() > 1015
    assert _cap(counts, 10_000) == 4000


def test_verschobene_splats_scheitern_weiter(tmp_path: Path) -> None:
    pkg = tmp_path / "pkg"
    _cloud(pkg)
    check = check_frame(pkg, CLOUD, _scene(shift=0.05))
    assert not check["ok"]
    assert check["p50M"] == pytest.approx(0.05, abs=0.003)
    assert check["fractionBelow1cm"] == 0


def test_nur_grosse_splats_klare_meldung(tmp_path: Path) -> None:
    pkg = tmp_path / "pkg"
    _cloud(pkg)
    meldung = r"nur 100 Oberflächen-Splats.*3000 zu groß.*--rahmen-splat"
    with pytest.raises(ValueError, match=meldung):
        check_frame(pkg, CLOUD, _scene(n_surface=0))
    with pytest.raises(ValueError, match="rahmen-splatgroesse"):
        check_frame(pkg, CLOUD, _scene(), max_scale_m=float("nan"))


def test_cli_reicht_splatgroesse_durch_und_laesst_paket_unberuehrt(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    pkg, source = fixture_package(tmp_path)  # Splats mit 1 cm größter Achse
    before = (pkg / "project.json").read_bytes()
    assert main(["add-splats", str(source), str(pkg), "--same-frame",
                 "--rahmen-splatgroesse", "0.005"]) == 1
    assert "nur 0 Oberflächen-Splats" in capsys.readouterr().err
    assert (pkg / "project.json").read_bytes() == before
    assert not (pkg / "layers/splats").exists()
    assert main(["add-splats", str(source), str(pkg), "--same-frame",
                 "--rahmen-splatgroesse", "0.02"]) == 0
    check = json.loads((pkg / "project.json").read_text())["layers"][-1]["frameCheck"]
    assert check["ok"] and check["maxScaleM"] == 0.02 and check["eligibleSplats"] == 1024


def _surface_splats(centers: np.ndarray) -> Gaussians:
    n = len(centers)
    return Gaussians(centers + ORIGIN, np.tile([0.005, 0.0025, 0.00125], (n, 1)),
                     np.tile([0.0, 0, 0, 1], (n, 1)), np.full(n, 0.9), np.full((n, 3), 0.5))


def test_splat_groesser_als_wolke_misst_nur_im_grundriss(tmp_path: Path) -> None:
    pkg = tmp_path / "pkg"
    _cloud(pkg, size_m=0)  # nur die dichte 2-m-Fläche, keine Umgebung
    rng = np.random.default_rng(3)
    surface = np.column_stack([rng.uniform(0.1, 1.9, (5000, 2)), rng.normal(0, 0.001, 5000)])
    # Umgebung, die der Splat zeigt, die Wolke aber nicht: Ring 2 bis 6 m neben der Fläche.
    ring = np.column_stack([rng.uniform(4, 8, (3000, 2)) * rng.choice([-1, 1], (3000, 2)),
                            np.zeros(3000)])
    # Über der Höhenspanne + 0,5 m: wird gezählt, aber mitgemessen (kein Höhenfilter).
    above = np.column_stack([rng.uniform(0.1, 1.9, (200, 2)), np.full(200, 0.6)])
    check = check_frame(pkg, CLOUD, _surface_splats(np.concatenate([surface, ring, above])))
    assert check["ok"], check
    assert check["eligibleSplats"] == 8200
    assert check["outsideReference"] == 3000
    assert check["outsideHeight"] == 200
    assert check["coveredFraction"] == pytest.approx(5200 / 8200)
    assert check["samples"] == 5200 and check["p95M"] < 0.005
    assert check["maxM"] > 0.4
    assert check["footprintCells"] == 16  # 2 m x 2 m in 0,5-m-Zellen


def test_ohne_ueberlappung_klare_ablehnung(tmp_path: Path) -> None:
    pkg = tmp_path / "pkg"
    _cloud(pkg)
    rng = np.random.default_rng(4)
    surface = np.column_stack([rng.uniform(0.1, 1.9, (5000, 2)), np.zeros(5000)])
    with pytest.raises(ValueError, match=r"überlappen zu wenig: nur 0 von 5000") as f:
        check_frame(pkg, CLOUD, _surface_splats(surface + [100, 0, 0]))
    # Die Meldung nennt nur den xy-Grundriss; die Höhenspanne filtert seit dem Umbau nicht mehr.
    assert "xy-Grundriss der Referenzwolke (0.5-m-Zellen)" in str(f.value)
    assert "Höhenspanne" not in str(f.value)
    # Knapp unter dem Mindestanteil: 1.000 von 4.050 im Grundriss.
    far = np.column_stack([rng.uniform(100, 110, (3050, 2)), np.zeros(3050)])
    assert 1000 / 4050 < MIN_COVERED_FRACTION
    with pytest.raises(ValueError, match=r"überlappen zu wenig: nur 1000 von 4050"):
        check_frame(pkg, CLOUD, _surface_splats(np.concatenate([surface[:1000], far])))


def _cube_cloud(pkg: Path) -> None:
    """1-m-Würfel auf Gelände: Deckel und vier Seiten dicht (3 mm), Boden locker (5 cm)."""
    g = np.arange(0, 1.0005, 0.003)
    a, b = np.repeat(g, len(g)), np.tile(g, len(g))
    one, zero = np.ones_like(a), np.zeros_like(a)
    faces = [np.column_stack(f) for f in (
        (a, b, one), (zero, a, b), (one, a, b), (a, zero, b), (a, one, b))]
    t = np.arange(-2, 3, 0.05)
    ground = np.column_stack([np.repeat(t, len(t)), np.tile(t, len(t)), np.zeros(len(t) ** 2)])
    ground = ground[((ground[:, :2] < -0.01) | (ground[:, :2] > 1.01)).any(1)]
    _write_las(pkg, np.concatenate([*faces, ground]))


def _cube_splats(n: int = 2000) -> np.ndarray:
    rng = np.random.default_rng(5)

    def u() -> np.ndarray:
        return rng.uniform(0, 1, n)

    one, zero = np.ones(n), np.zeros(n)
    faces = [np.column_stack(f) for f in (
        (u(), u(), one), (zero, u(), u()), (one, u(), u()), (u(), zero, u()), (u(), one, u()))]
    pts = np.concatenate(faces)
    return pts + rng.normal(0, 0.001, pts.shape)


def _rot_z(pts: np.ndarray, deg: float, center: np.ndarray) -> np.ndarray:
    c, s = np.cos(np.radians(deg)), np.sin(np.radians(deg))
    rel = pts[:, :2] - center
    return np.column_stack([center + rel @ np.array([[c, s], [-s, c]]), pts[:, 2]])


@pytest.mark.parametrize(("name", "expected_ok"), [
    ("richtig", True),
    ("seitlich5cm", False),
    ("drehung1grad", False),
    # 2 cm seitlich zeigt sich nur auf den zwei Seiten quer dazu (40 % der Fläche): p95 ≈ 20 mm
    # bleibt unter 25 mm. Grenze im README benannt.
    ("seitlich2cm", True),
])
def test_negativkontrollen_nicht_ebene_szene(tmp_path: Path, name: str, expected_ok: bool) -> None:
    pkg = tmp_path / "pkg"
    _cube_cloud(pkg)
    pts = _cube_splats()
    moved = {
        "richtig": pts,
        "seitlich5cm": pts + [0.05, 0, 0],
        # Drehzentrum 3 m neben der Würfelmitte: Versatz am Würfel ≈ 3 m x 1° ≈ 5,2 cm.
        "drehung1grad": _rot_z(pts, 1.0, np.array([-2.5, 0.5])),
        "seitlich2cm": pts + [0.02, 0, 0],
    }[name]
    check = check_frame(pkg, CLOUD, _surface_splats(moved))
    assert check["ok"] is expected_ok, (name, check["p50M"], check["p95M"])
    assert check["coveredFraction"] == 1.0
    if name == "seitlich5cm":
        assert check["p95M"] == pytest.approx(0.05, abs=0.003)
    if name == "drehung1grad":
        assert check["p95M"] > 0.045
    if name == "seitlich2cm":
        assert check["p95M"] == pytest.approx(0.02, abs=0.003)


def test_riesige_splat_ausdehnung_klare_meldung(tmp_path: Path) -> None:
    pkg = tmp_path / "pkg"
    _cloud(pkg, size_m=0)
    rng = np.random.default_rng(6)
    pts = np.column_stack([rng.uniform(0.1, 1.9, (2000, 2)), np.zeros(2000)])
    pts[0] = [20_000, 20_000, 0]  # ein einzelner Splat 28 km entfernt
    with pytest.raises(ValueError, match="zu groß für das Grundrissraster"):
        check_frame(pkg, CLOUD, _surface_splats(pts))


def _tower(pkg: Path, h: float = 20.0) -> np.ndarray:
    """Turm 1 x 1 x h m (Wände dicht), Dach, Boden ringsum; liefert passende Oberflächen-Splats."""
    s = np.arange(0, 1.0001, 0.005)
    z = np.arange(0, h + 0.0001, 0.005)
    a, b = np.repeat(s, len(z)), np.tile(z, len(s))
    walls = [np.column_stack(f) for f in ((a, np.zeros_like(a), b), (a, np.ones_like(a), b),
                                          (np.zeros_like(a), a, b), (np.ones_like(a), a, b))]
    g = np.arange(-2.5, 3.5, 0.01)
    ground = np.column_stack([np.repeat(g, len(g)), np.tile(g, len(g)), np.zeros(len(g) ** 2)])
    ground = ground[((ground[:, :2] < -0.005) | (ground[:, :2] > 1.005)).any(1)]
    _write_las(pkg, np.concatenate([*walls, ground]))
    rng = np.random.default_rng(6)
    n = 3000
    w = [np.column_stack(f) for f in (
        (rng.uniform(0, 1, n), np.zeros(n), rng.uniform(0, h, n)),
        (rng.uniform(0, 1, n), np.ones(n), rng.uniform(0, h, n)),
        (np.zeros(n), rng.uniform(0, 1, n), rng.uniform(0, h, n)),
        (np.ones(n), rng.uniform(0, 1, n), rng.uniform(0, h, n)))]
    gr = np.column_stack([rng.uniform(-2.5, 3.5, (12000, 2)), np.zeros(12000)])
    gr = gr[((gr[:, :2] < 0) | (gr[:, :2] > 1)).any(1)]
    p = np.concatenate([*w, gr])
    return p + rng.normal(0, 0.001, p.shape)


@pytest.mark.parametrize("dz", [-0.3, -0.55, -1.0, -2.0, 0.6])
def test_hoehenversatz_faellt_auch_weit_auf(tmp_path: Path, dz: float) -> None:
    """Gegenprobe der Prüfung 01.12.: Ein Höhenfilter ließ 0,55 bis 2 m Absenkung bestehen."""
    pkg = tmp_path / "pkg"
    pts = _tower(pkg)
    assert check_frame(pkg, CLOUD, _surface_splats(pts))["ok"]
    check = check_frame(pkg, CLOUD, _surface_splats(pts + [0, 0, dz]))
    assert not check["ok"], check
