"""--quellrahmen: Ähnlichkeitstransformation der Quelle vor Höhe und Lage (alles synthetisch).

Erwartete Koordinaten sind von Hand ausgerechnet (Würfelecken, Achstausch), nicht mit der
Formel des Codes nachgerechnet. Jede Identitätsprüfung hat eine Negativkontrolle: ohne den
vermerkten Block in ``sourceOptions`` scheitert ``verify``."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from scipy.spatial.transform import Rotation

from scanview_import.cli import main
from scanview_import.quellrahmen import aus_daten, lies
from scanview_import.splat_source import Gaussians, read_gaussians, write_gaussians
from scanview_import.splat_spz import write_spz

# y oben → z oben: (x, y, z) → (x, -z, y). Nicht symmetrisch, ein Transponierfehler fällt auf.
Y_NACH_Z = [[1.0, 0.0, 0.0], [0.0, 0.0, -1.0], [0.0, 1.0, 0.0]]
# 90° um z: (x, y, z) → (-y, x, z).
Z90 = [[0.0, -1.0, 0.0], [1.0, 0.0, 0.0], [0.0, 0.0, 1.0]]
# 180° um x: (x, y, z) → (x, -y, -z).
X180 = [[1.0, 0.0, 0.0], [0.0, -1.0, 0.0], [0.0, 0.0, -1.0]]


def datei(path: Path, daten: dict[str, Any]) -> Path:
    path.write_text(json.dumps(daten))
    return path


def lauf(*argv: str | Path) -> int:
    return main([str(a) for a in argv])


def manifest(pkg: Path) -> dict[str, Any]:
    return json.loads((pkg / "project.json").read_text())


def block_entfernen(pkg: Path, layer_kind: str) -> None:
    m = manifest(pkg)
    layer = next(lay for lay in m["layers"] if lay["kind"] == layer_kind)
    del layer["sourceOptions"]["quellrahmen"]
    (pkg / "project.json").write_text(json.dumps(m))


def matrix_verfaelschen(pkg: Path, layer_kind: str) -> None:
    """Nur die mitgespeicherte Gesamtmatrix ändern, die Teile bleiben: Block widersprüchlich."""
    m = manifest(pkg)
    layer = next(lay for lay in m["layers"] if lay["kind"] == layer_kind)
    layer["sourceOptions"]["quellrahmen"]["matrix4x4"][0][3] += 1.0
    (pkg / "project.json").write_text(json.dumps(m))


# --- Datei und Prüfung ------------------------------------------------------------------------


def test_teile_und_matrix_beschreiben_dieselbe_abbildung(tmp_path: Path) -> None:
    teile = lies(datei(tmp_path / "a.json", {
        "achsentausch_A": Y_NACH_Z, "massstab": 2, "t": [10, 20, 30],
        "herkunft": "Exportdialog: y oben, Zentimeter-Fehler korrigiert"}))
    matrix = lies(datei(tmp_path / "m.json", {
        "matrix4x4": [[2, 0, 0, 10], [0, 0, -2, 20], [0, 2, 0, 30], [0, 0, 0, 1]],
        "herkunft": "dieselbe Abbildung als Matrix"}))
    p = np.array([[1.0, 2.0, 3.0], [0.0, 0.0, 0.0]])
    # (1,2,3) → A: (1,-3,2) → ·2: (2,-6,4) → +t: (12,14,34)
    soll = np.array([[12.0, 14.0, 34.0], [10.0, 20.0, 30.0]])
    np.testing.assert_allclose(teile.anwenden(p), soll)
    np.testing.assert_allclose(matrix.anwenden(p), soll)
    assert teile.massstab == matrix.massstab == 2.0
    assert teile.sha256 is not None and len(teile.sha256) == 64 and teile.datei == "a.json"
    assert "scaleVerified" not in teile.block()  # Belegstand steht allein in provenance


def test_r_nach_a_und_reine_drehung_als_matrix_hat_massstab_genau_eins(tmp_path: Path) -> None:
    # Erst A (y→z), dann R (90° um z): (1,2,3) → (1,-3,2) → (3,1,2)
    q = aus_daten({"achsentausch_A": Y_NACH_Z, "R": Z90, "herkunft": "Test"})
    np.testing.assert_allclose(q.anwenden(np.array([[1.0, 2.0, 3.0]])), [[3.0, 1.0, 2.0]])
    c, s = np.cos(0.3), np.sin(0.3)
    m = aus_daten({"matrix4x4": [[c, -s, 0, 1], [s, c, 0, 2], [0, 0, 1, 3], [0, 0, 0, 1]],
                   "herkunft": "Test"})
    assert m.massstab == 1.0 and m.massstab_belegt
    x180 = aus_daten({"R": X180, "herkunft": "Test"})
    np.testing.assert_allclose(x180.anwenden(np.array([[1.0, 2.0, 3.0]])), [[1.0, -2.0, -3.0]])


@pytest.mark.parametrize(
    ("daten", "meldung"),
    [
        ({"R": [[1, 0.1, 0], [0, 1, 0], [0, 0, 1]], "herkunft": "x"}, "nicht orthonormal"),
        ({"achsentausch_A": [[1, 0, 0], [0, 0, 1], [0, 1, 0]], "herkunft": "x"},
         "keine Spiegelung"),
        ({"matrix4x4": [[-1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]],
          "herkunft": "x"}, "Spiegelung"),
        ({"matrix4x4": [[2, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]],
          "herkunft": "x"}, "nicht orthonormal"),
        ({"matrix4x4": [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 1, 1]],
          "herkunft": "x"}, "0 0 0 1"),
        ({"R": Z90}, "herkunft"),
        ({"R": Z90, "herkunft": "   "}, "herkunft"),
        ({"R": Z90, "herkunft": "x", "matrix4x4": np.eye(4).tolist()}, "nicht beides"),
        ({"R": Z90, "herkunft": "x", "masstab": 2}, "unbekannte Felder"),
        ({"massstab": 0, "herkunft": "x"}, "massstab muss zwischen"),
        # Riesige JSON-Ganzzahlen: float() und np.asarray werfen OverflowError, kein Traceback.
        ({"massstab": 10**400, "herkunft": "x"}, "massstab muss zwischen"),
        ({"t": [10**400, 0, 0], "herkunft": "x"}, "t muss 3"),
        ({"R": [[10**400, 0, 0], [0, 1, 0], [0, 0, 1]], "herkunft": "x"}, "R muss 3x3"),
        ({"matrix4x4": [[10**400, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]],
          "herkunft": "x"}, "matrix4x4 muss 4x4"),
        # Unplausible Maßstäbe, auch subnormal; ebenso über eine Matrix.
        ({"massstab": 1e-320, "herkunft": "x"}, "massstab muss zwischen"),
        ({"massstab": 1e300, "herkunft": "x"}, "massstab muss zwischen"),
        ({"massstab": 1e-7, "herkunft": "x"}, "massstab muss zwischen"),
        ({"matrix4x4": [[1e7, 0, 0, 0], [0, 1e7, 0, 0], [0, 0, 1e7, 0], [0, 0, 0, 1]],
          "herkunft": "x"}, "massstab muss zwischen"),
        ({"massstab": True, "herkunft": "x"}, "Zahl"),
        # Darstellbar, aber unplausibel groß: würde später in Ursprung/Rundung überlaufen.
        ({"t": [1e308, 0, 0], "herkunft": "x"}, "Werte über"),
        ({"t": [10**308, 0, 0], "herkunft": "x"}, "Werte über"),
        ({"t": [2e7, 0, 0], "herkunft": "x"}, "Werte über"),
        ({"matrix4x4": [[1, 0, 0, 1e200], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]],
          "herkunft": "x"}, "Werte über"),
        # Zu tief verschachtelt (4x4 braucht zwei Ebenen).
        ({"t": [[[[[1]]]]], "herkunft": "x"}, "t muss aus Zahlen"),
        ({"t": [1, 2], "herkunft": "x"}, "t muss 3"),
        # Nur echte JSON-Zahlen: np.asarray machte aus Text und true/false stillschweigend Zahlen.
        ({"t": ["1", 2, 3], "herkunft": "x"}, "t muss aus Zahlen"),
        ({"t": [True, 0, 0], "herkunft": "x"}, "t muss aus Zahlen"),
        ({"t": [None, 0, 0], "herkunft": "x"}, "t muss aus Zahlen"),
        ({"t": "1 2 3", "herkunft": "x"}, "t muss aus Zahlen"),
        ({"R": [[1, 0, 0], [0, 1, 0], [0, 0, "1"]], "herkunft": "x"}, "R muss aus Zahlen"),
        ({"achsentausch_A": [[True, False, False], [False, True, False], [False, False, True]],
          "herkunft": "x"}, "achsentausch_A muss aus Zahlen"),
        ({"matrix4x4": [["1", 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]],
          "herkunft": "x"}, "matrix4x4 muss aus Zahlen"),
        ({"R": [[1, 0, 0], [0, 1], [0, 0, 1]], "herkunft": "x"}, "R muss 3x3"),
        ({"herkunft": "x"}, "mindestens eines"),
        ([1, 2, 3], "JSON-Objekt"),
    ],
)
def test_ungueltige_beschreibung_klar_abgelehnt(daten: Any, meldung: str) -> None:
    with pytest.raises(ValueError, match=meldung):
        aus_daten(daten)


def test_vermerk_gesamtmatrix_muss_zu_den_teilen_passen() -> None:
    from scanview_import.quellrahmen import aus_optionen

    block = aus_daten({"achsentausch_A": Y_NACH_Z, "R": Z90, "massstab": 2, "t": [1, 2, 3],
                       "herkunft": "Test"}).block()
    # Rundreise über JSON wie im Paket: stimmig, gleiche Abbildung.
    zurueck = aus_optionen({"quellrahmen": json.loads(json.dumps(block))})
    assert zurueck is not None
    np.testing.assert_allclose(zurueck.anwenden(np.array([[1.0, 2.0, 3.0]])),
                               [[7.0, 4.0, 7.0]])  # (1,2,3) → (3,1,2) → ·2 → +t
    falsch = json.loads(json.dumps(block))
    falsch["matrix4x4"][2][3] += 0.01  # Versatz in der Matrix anders als t
    with pytest.raises(ValueError, match="passt nicht"):
        aus_optionen({"quellrahmen": falsch})
    falsch = json.loads(json.dumps(block))
    falsch["matrix4x4"][0][2] *= 1.001  # Maßstab in der Matrix anders als massstab
    with pytest.raises(ValueError, match="passt nicht"):
        aus_optionen({"quellrahmen": falsch})
    ohne = json.loads(json.dumps(block))
    del ohne["matrix4x4"]
    with pytest.raises(ValueError, match="matrix4x4 muss aus Zahlen"):
        aus_optionen({"quellrahmen": ohne})


def test_massstab_grenzen_sind_eingeschlossen() -> None:
    from scanview_import.quellrahmen import MASSSTAB_MAX, MASSSTAB_MIN

    for s in (MASSSTAB_MIN, MASSSTAB_MAX):
        assert aus_daten({"massstab": s, "herkunft": "x"}).massstab == s


def test_kaputte_datei(tmp_path: Path) -> None:
    (tmp_path / "k.json").write_text("{nicht json")
    with pytest.raises(ValueError, match="nicht lesbar"):
        lies(tmp_path / "k.json")
    # Ganzzahl über der Ziffern-Grenze von int(): ValueError aus json, gleiche Meldung.
    (tmp_path / "z.json").write_text('{"massstab": ' + "9" * 5000 + ', "herkunft": "x"}')
    with pytest.raises(ValueError, match="nicht lesbar"):
        lies(tmp_path / "z.json")


def test_riesige_ganzzahl_cli_und_verify_ohne_traceback(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    quelle = _glb(tmp_path / "koerper.glb")
    rahmen = tmp_path / "rahmen.json"
    rahmen.write_text('{"t": [1' + "0" * 400 + ', 0, 0], "herkunft": "x"}')
    pkg = tmp_path / "paket"
    assert lauf("neu-ohne-wolke", quelle, pkg, "--art", "mesh", "--quellrahmen", rahmen) == 2
    fehler = capsys.readouterr().err
    assert "Traceback" not in fehler and "t muss 3" in fehler and str(tmp_path) not in fehler
    assert not pkg.exists()
    # Dasselbe über einen von Hand geänderten Vermerk: verify lehnt ab statt abzustürzen.
    datei(rahmen, {"t": [1, 2, 3], "herkunft": "x"})
    assert lauf("neu-ohne-wolke", quelle, pkg, "--art", "mesh", "--quellrahmen", rahmen) == 0
    text = (pkg / "project.json").read_text()
    m = json.loads(text)
    m["layers"][0]["sourceOptions"]["quellrahmen"]["massstab"] = 10**400
    (pkg / "project.json").write_text(json.dumps(m))
    capsys.readouterr()
    assert lauf("verify", quelle, pkg) == 1
    fehler = capsys.readouterr().err
    assert "Traceback" not in fehler and "massstab muss zwischen" in fehler


# --- Mesh ohne Wolke (GLB: der Leser liefert schon z oben) -------------------------------------


def _glb(path: Path) -> Path:
    from test_neu_ohne_wolke import glb

    # glTF-Körper x∈[0,2], y∈[0,1], z∈[0,3]; der Leser macht daraus (x,-z,y):
    # x∈[0,2], y∈[-3,0], z∈[0,1].
    return glb(path)


def test_mesh_neu_mit_quellrahmen_und_verify(tmp_path: Path) -> None:
    quelle = _glb(tmp_path / "koerper.glb")
    rahmen = datei(tmp_path / "rahmen.json", {"R": Z90, "t": [100, 200, 10],
                                              "herkunft": "synthetisch, 90° um z"})
    pkg = tmp_path / "paket"
    assert lauf("neu-ohne-wolke", quelle, pkg, "--art", "mesh", "--quellrahmen", rahmen) == 0
    m = manifest(pkg)
    layer = m["layers"][0]
    # (-y, x, z) + t: x∈[0,3]+100, y∈[0,2]+200, z∈[0,1]+10
    np.testing.assert_allclose(layer["boundsWorld"], [[100, 200, 10], [103, 202, 11]], atol=1e-3)
    block = layer["sourceOptions"]["quellrahmen"]
    assert block["herkunft"] == "synthetisch, 90° um z" and block["datei"] == "rahmen.json"
    assert block["massstab"] == 1.0 and "scaleVerified" not in block  # behauptet nichts
    assert len(block["sha256"]) == 64
    assert layer["provenance"]["scaleVerified"] is False  # ohne Wolke ohnehin Modellmaß
    assert layer["provenance"]["scaleSource"] != "quellrahmen"
    # Nachprüfen wiederholt die vermerkte Transformation ohne die Datei.
    rahmen.unlink()
    assert lauf("verify", quelle, pkg) == 0
    # Negativkontrolle: ohne Vermerk misst verify gegen die rohe Quelle und scheitert.
    block_entfernen(pkg, "mesh")
    assert lauf("verify", quelle, pkg) == 2


def test_mesh_massstab_erzwingt_modellmass(tmp_path: Path) -> None:
    quelle = _glb(tmp_path / "koerper.glb")
    rahmen = datei(tmp_path / "rahmen.json", {"massstab": 2.5, "herkunft": "Zoll-Export"})
    pkg = tmp_path / "paket"
    assert lauf("neu-ohne-wolke", quelle, pkg, "--art", "mesh", "--quellrahmen", rahmen) == 0
    layer = manifest(pkg)["layers"][0]
    np.testing.assert_allclose(layer["boundsWorld"], [[0, -7.5, 0], [5, 0, 2.5]], atol=1e-3)
    assert layer["provenance"]["scaleVerified"] is False
    assert layer["provenance"]["scaleSource"] == "quellrahmen"
    assert "scaleVerified" not in layer["sourceOptions"]["quellrahmen"]
    assert lauf("verify", quelle, pkg) == 0
    # Widersprüchlicher Vermerk (Matrix ≠ Teile) wird abgelehnt, nicht still angewandt.
    gut = (pkg / "project.json").read_text()
    matrix_verfaelschen(pkg, "mesh")
    assert lauf("verify", quelle, pkg) == 1
    (pkg / "project.json").write_text(gut)
    # Negativkontrolle: ohne Vermerk fehlt der Maßstab 2,5, verify misst gegen die rohe Quelle.
    block_entfernen(pkg, "mesh")
    assert lauf("verify", quelle, pkg) == 2


def test_ohne_quellrahmen_kein_block(tmp_path: Path) -> None:
    quelle = _glb(tmp_path / "koerper.glb")
    assert lauf("neu-ohne-wolke", quelle, tmp_path / "p", "--art", "mesh") == 0
    assert "quellrahmen" not in manifest(tmp_path / "p")["layers"][0]["sourceOptions"]


def test_ungueltiger_quellrahmen_schreibt_kein_paket(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    quelle = _glb(tmp_path / "koerper.glb")
    rahmen = datei(tmp_path / "r.json", {"R": Z90})
    assert lauf("neu-ohne-wolke", quelle, tmp_path / "p", "--art", "mesh",
                "--quellrahmen", rahmen) == 2
    assert "herkunft" in capsys.readouterr().err
    assert not (tmp_path / "p").exists()


# --- Splats ohne Wolke ------------------------------------------------------------------------


def _wolke(n: int = 2000) -> Gaussians:
    rng = np.random.default_rng(3)
    return Gaussians(
        rng.uniform(-2, 2, (n, 3)),
        np.tile([0.01, 0.02, 0.04], (n, 1)),
        np.tile([0.0, 0, 0, 1], (n, 1)),
        np.full(n, 0.8),
        rng.uniform(0.1, 0.9, (n, 3)),
    )


def test_splats_neu_mit_aehnlichkeit_und_verify(tmp_path: Path) -> None:
    g = _wolke()
    quelle = tmp_path / "s.spz"
    write_spz(quelle, g, np.zeros(3))
    roh = read_gaussians(quelle)
    rahmen = datei(tmp_path / "rahmen.json", {
        "matrix4x4": [[0, 0, 2, 50], [2, 0, 0, 60], [0, 2, 0, 70], [0, 0, 0, 1]],
        "herkunft": "synthetisch: Achsen zyklisch, Maßstab 2"})
    pkg = tmp_path / "paket"
    assert lauf("neu-ohne-wolke", quelle, pkg, "--art", "splats", "--quellrahmen", rahmen) == 0
    m = manifest(pkg)
    out = read_gaussians(pkg / m["layers"][0]["url"])
    zentren = out.centers + np.asarray(m["frame"]["originWorld"])
    # (x, y, z) → 2·(z, x, y) + (50, 60, 70)
    soll = 2 * roh.centers[:, [2, 0, 1]] + [50, 60, 70]
    assert np.abs(zentren - soll).max() < 0.01
    # Größen mit dem Maßstab, Achsen mitgedreht: Achse z (0,04) liegt danach auf x.
    np.testing.assert_allclose(np.sort(out.scales[0]), [0.02, 0.04, 0.08], rtol=0.05)
    achsen = Rotation.from_quat(out.quaternions[0]).as_matrix()
    lang = achsen[:, int(np.argmax(out.scales[0]))]
    assert abs(lang[0]) > 0.99
    block = m["layers"][0]["sourceOptions"]["quellrahmen"]
    assert block["massstab"] == pytest.approx(2.0) and "scaleVerified" not in block
    rahmen.unlink()
    assert lauf("verify", quelle, pkg) == 0
    block_entfernen(pkg, "splats")
    assert lauf("verify", quelle, pkg) == 1


# --- add-splats --same-frame mit Wolke --------------------------------------------------------


def test_add_splats_quellrahmen_bringt_y_oben_in_den_paketrahmen(tmp_path: Path) -> None:
    from test_splat_convert import fixture_package

    from scanview_import.splat_convert import add_splats

    pkg, source = fixture_package(tmp_path)
    welt = read_gaussians(source)
    t = np.array([500000.0, 5800000.0, 40.0])
    # Quelle lokal mit y oben: (x, y, z)_welt minus t → (x, z, -y)
    lokal = welt.centers - t
    write_gaussians(source, replace(welt, centers=lokal[:, [0, 2, 1]] * [1, 1, -1]), np.zeros(3))
    original = (pkg / "project.json").read_bytes()
    # Negativkontrolle: richtige Verschiebung, aber ohne Achstausch → frameCheck schlägt an.
    falsch = datei(tmp_path / "falsch.json", {"t": t.tolist(), "herkunft": "Achstausch fehlt"})
    with pytest.raises(ValueError, match="frameCheck"):
        add_splats(source, pkg, same_frame=True, quellrahmen=falsch)
    assert (pkg / "project.json").read_bytes() == original
    with pytest.raises(ValueError):  # ganz ohne Quellrahmen: weit außerhalb, ebenfalls abgelehnt
        add_splats(source, pkg, same_frame=True)
    assert (pkg / "project.json").read_bytes() == original
    rahmen = datei(tmp_path / "rahmen.json", {"achsentausch_A": Y_NACH_Z, "t": t.tolist(),
                                              "herkunft": "Rekonstruktion lokal, y oben"})
    result = add_splats(source, pkg, same_frame=True, quellrahmen=rahmen)
    layer = result["layers"][-1]
    assert layer["frameCheck"]["ok"] is True and layer["frameCheck"]["p95M"] < 0.001
    assert layer["sourceOptions"]["quellrahmen"]["achsentausch_A"] == Y_NACH_Z


def test_add_splats_quellrahmen_nur_mit_same_frame(tmp_path: Path) -> None:
    from scanview_import.splat_convert import add_splats

    rahmen = datei(tmp_path / "r.json", {"R": Z90, "herkunft": "x"})
    with pytest.raises(ValueError, match="nur mit --same-frame"):
        add_splats(tmp_path / "s.ply", tmp_path, colmap=tmp_path / "c", cameras=tmp_path / "k",
                   quellrahmen=rahmen)


# --- add (Mesh) mit Wolke ---------------------------------------------------------------------


def test_add_mesh_quellrahmen_und_verify(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from test_mesh_frame import package

    _, pkg, _ = package(tmp_path)
    welt = np.array([[5800000, 400000, 10], [5800001, 400000, 10], [5800000, 400002, 10],
                     [5800000.2, 400000.4, 13]], dtype=np.float64)
    t = np.array([5800000.0, 400000.0, 10.0])
    # Lokal mit y oben: (x, y, z) minus t → (x, z, -y); A = Y_NACH_Z bildet zurück ab.
    lokal = (welt - t)[:, [0, 2, 1]] * [1, 1, -1]
    obj = tmp_path / "lokal.obj"
    obj.write_text("".join(f"v {x:.6f} {y:.6f} {z:.6f}\n" for x, y, z in lokal)
                   + "f 1 3 2\nf 1 2 4\nf 2 3 4\nf 3 1 4\n")
    rahmen = datei(tmp_path / "rahmen.json", {"achsentausch_A": Y_NACH_Z, "t": t.tolist(),
                                              "herkunft": "Modellierer, y oben, lokal"})
    args = ["add", "--same-frame", "--unit", "m", "--dreiecke", "0", obj, pkg]
    assert lauf(*args, "--quellrahmen", rahmen, "--up", "z") == 1  # zwei Achsangaben
    assert "--up und --quellrahmen" in capsys.readouterr().err
    assert lauf(*args, "--quellrahmen", rahmen) == 0
    layer = manifest(pkg)["layers"][1]
    assert layer["frameCheck"]["ok"] is True
    np.testing.assert_allclose(layer["boundsWorld"], [welt.min(0), welt.max(0)], atol=1e-3)
    assert lauf("verify", obj, pkg) == 0
    # Zweite Mesh-Ebene aus derselben Quelle per --ebene-id: Quellrahmen wirkt und wird vermerkt.
    assert lauf(*args, "--quellrahmen", rahmen, "--ebene-id", "zweite", "--titel", "Zweite") == 0
    zweite = next(lay for lay in manifest(pkg)["layers"] if lay["id"] == "zweite")
    assert zweite["title"] == "Zweite" and zweite["frameCheck"]["ok"] is True
    assert zweite["sourceOptions"]["quellrahmen"]["herkunft"] == "Modellierer, y oben, lokal"
    np.testing.assert_allclose(zweite["boundsWorld"], [welt.min(0), welt.max(0)], atol=1e-3)
    assert lauf("verify", "--ebene", "zweite", obj, pkg) == 0
    m = manifest(pkg)
    del next(lay for lay in m["layers"] if lay["id"] == "zweite")["sourceOptions"]["quellrahmen"]
    (pkg / "project.json").write_text(json.dumps(m))
    assert lauf("verify", "--ebene", "zweite", obj, pkg) == 2
    block_entfernen(pkg, "mesh")
    assert lauf("verify", "--ebene", "mesh", obj, pkg) == 2


# --- kacheln -----------------------------------------------------------------------------------


def test_kacheln_quellrahmen_vor_der_hierarchie(tmp_path: Path) -> None:
    from scanview_import.kacheln import kacheln

    obj = tmp_path / "netz.obj"
    # y oben, lokal: Fläche x∈[0,2], y (Höhe) ∈[0,1], z∈[-3,0]
    obj.write_text("v 0 0 0\nv 2 0 0\nv 2 1 -3\nv 0 1 -3\nf 1 2 3\nf 1 3 4\n")
    rahmen = datei(tmp_path / "rahmen.json", {"achsentausch_A": Y_NACH_Z,
                                              "t": [368000, 5807000, 50],
                                              "herkunft": "synthetisch"})
    out = tmp_path / "aus"
    report = kacheln(obj, out, crs="EPSG:25833", hoehe="DHHN2016", jobs=1, quellrahmen=rahmen)
    box = np.asarray(json.loads((out / "tileset.json").read_text())["root"]["boundingVolume"]
                     ["box"])
    extent = np.abs(box[3:].reshape(3, 3)).sum(axis=0)
    # (x, -z, y) + t: x∈[0,2], y∈[0,3], z∈[0,1] versetzt
    np.testing.assert_allclose([box[:3] - extent, box[:3] + extent],
                               [[368000, 5807000, 50], [368002, 5807003, 51]], atol=1e-3)
    assert report["sourceOptions"]["quellrahmen"]["herkunft"] == "synthetisch"
    # Negativkontrolle: ohne Quellrahmen bleibt die rohe Lage, kein Block.
    roh = kacheln(obj, tmp_path / "roh", crs="EPSG:25833", hoehe="DHHN2016", jobs=1)
    assert "quellrahmen" not in roh["sourceOptions"]


def test_kacheln_gepackt_massstab_und_verify(tmp_path: Path) -> None:
    from scanview_import.manifest_io import read_manifest

    obj = tmp_path / "netz.obj"
    obj.write_text("v 0 0 0\nv 2 0 0\nv 2 1 -3\nv 0 1 -3\nf 1 2 3\nf 1 3 4\n")
    rahmen = datei(tmp_path / "rahmen.json", {"achsentausch_A": Y_NACH_Z, "massstab": 2,
                                              "t": [368000, 5807000, 50],
                                              "herkunft": "synthetisch, halbe Größe"})
    out = tmp_path / "aus"
    assert lauf("kacheln", obj, out, "--jobs", "1", "--crs", "EPSG:25833", "--hoehe",
                "DHHN2016", "--packen", "--quellrahmen", rahmen) == 0
    layer = read_manifest(out / "paket")["layers"][0]
    # 2·(x, -z, y) + t: x∈[0,4], y∈[0,6], z∈[0,2] versetzt
    np.testing.assert_allclose(layer["boundsWorld"],
                               [[368000, 5807000, 50], [368004, 5807006, 52]], atol=1e-3)
    assert layer["provenance"]["scaleVerified"] is False
    assert layer["provenance"]["scaleSource"] == "quellrahmen"
    assert layer["sourceOptions"]["quellrahmen"]["massstab"] == 2.0
    paket = out / "paket"
    assert lauf("verify", obj, paket) == 0
    # Widersprüchlicher Vermerk fällt auch bei Kacheln auf.
    gut = (paket / "project.json").read_text()
    matrix_verfaelschen(paket, "mesh-tiles")
    assert lauf("verify", obj, paket) == 1
    (paket / "project.json").write_text(gut)
    # Grenze (README): verify misst Kacheln nicht gegen die Quelle nach und wendet den
    # Quellrahmen nicht erneut an; ein entfernter Block bleibt deshalb unbemerkt.
    block_entfernen(paket, "mesh-tiles")
    assert lauf("verify", obj, paket) == 0


def test_kacheln_gepackt_massstab_eins_bleibt_unit_m(tmp_path: Path) -> None:
    from scanview_import.manifest_io import read_manifest

    # Negativkontrolle zu scaleSource "quellrahmen": Maßstab 1 ändert das Maß nicht.
    obj = tmp_path / "netz.obj"
    obj.write_text("v 0 0 0\nv 2 0 0\nv 2 1 -3\nv 0 1 -3\nf 1 2 3\nf 1 3 4\n")
    rahmen = datei(tmp_path / "rahmen.json", {"achsentausch_A": Y_NACH_Z,
                                              "t": [368000, 5807000, 50],
                                              "herkunft": "synthetisch, nur Achsen"})
    out = tmp_path / "aus"
    assert lauf("kacheln", obj, out, "--jobs", "1", "--crs", "EPSG:25833", "--hoehe",
                "DHHN2016", "--packen", "--quellrahmen", rahmen) == 0
    layer = read_manifest(out / "paket")["layers"][0]
    assert layer["provenance"]["scaleSource"] == "unit:m"
    assert "scaleVerified" not in layer["sourceOptions"]["quellrahmen"]


# --- Python-API: up und Quellrahmen schließen sich aus ---------------------------------------


def test_api_up_und_quellrahmen_schliessen_sich_aus(tmp_path: Path) -> None:
    from scanview_import.mesh_convert import add_mesh, convert_mesh

    quelle = _glb(tmp_path / "koerper.glb")
    rahmen = datei(tmp_path / "r.json", {"R": Z90, "herkunft": "x"})
    pkg = tmp_path / "p"
    with pytest.raises(ValueError, match="--up und --quellrahmen"):
        convert_mesh(quelle, pkg, up="y", quellrahmen=rahmen)
    assert not pkg.exists()
    with pytest.raises(ValueError, match="--up und --quellrahmen"):
        add_mesh(quelle, pkg, same_frame=True, up="z", quellrahmen=rahmen)
    # Gegenprobe: jedes allein wird nicht von dieser Regel abgelehnt.
    convert_mesh(quelle, pkg, quellrahmen=rahmen, dreiecke=0)
    assert manifest(pkg)["layers"][0]["sourceOptions"]["quellrahmen"]["herkunft"] == "x"


def test_tief_verschachtelte_datei_ohne_traceback(tmp_path: Path) -> None:
    """20 000 offene Klammern bleiben unter der Größengrenze, sprengen aber die Rekursion."""
    datei = tmp_path / "tief.json"
    datei.write_text("[" * 20000 + "]" * 20000, encoding="utf-8")
    with pytest.raises(ValueError, match="nicht lesbar"):
        lies(datei)


def test_riesige_matrix_ohne_numpy_warnung(recwarn: pytest.WarningsRecorder) -> None:
    with pytest.raises(ValueError):
        aus_daten({"matrix4x4": [[1e200, 0, 0, 0], [0, 1e200, 0, 0], [0, 0, 1e200, 0],
                                             [0, 0, 0, 1]], "herkunft": "x"})
    assert not [w for w in recwarn if issubclass(w.category, RuntimeWarning)]
