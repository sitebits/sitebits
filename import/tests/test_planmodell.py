"""Planmodell (provenance.kind "design") als erklärte, nie messbare Mesh-Ebene (ADR 0019)."""

import json
from pathlib import Path

import numpy as np
import pygltflib as g
import pytest
from test_mesh_frame import package

from scanview_import.cli import main
from scanview_import.mesh_source import read_mesh

GRUND = "Planstand Entwurf, Koordinaten aus dem Lageplan übernommen"


def _baum(root: Path) -> dict[str, bytes]:
    return {str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*"))
            if p.is_file()}


def quader(path: Path, versatz=(0.0, 0.0, 0.0), faktor: float = 1.0) -> Path:
    """Quader ohne Material neben der Testwolke (5 800 000 / 400 000 / 10), mit o/g-Zeilen."""
    lo = np.array([5_800_000.0, 400_000.0, 10.0]) + versatz
    ecken = [lo + np.array([x, y, z]) * faktor * [3, 3, 4]
             for z in (0, 1) for y in (0, 1) for x in (0, 1)]
    flaechen = [(1, 3, 2), (2, 3, 4), (5, 6, 7), (6, 8, 7), (1, 2, 5), (2, 6, 5),
                (3, 7, 4), (4, 7, 8), (1, 5, 3), (3, 5, 7), (2, 4, 6), (4, 8, 6)]
    zeilen = ["o Wand", "g Bauteil_1"] + [f"v {e[0]:.3f} {e[1]:.3f} {e[2]:.3f}" for e in ecken]
    zeilen += [f"f {a} {b} {c}" for a, b, c in flaechen]
    path.write_text("\n".join(zeilen) + "\n")
    return path


def ziel(tmp_path: Path) -> Path:
    """Paket mit Wolke samt Hülle (die Testwolke aus test_mesh_frame)."""
    _, pkg, m = package(tmp_path)
    m["layers"][0]["boundsWorld"] = [[5_800_000, 400_000, 10], [5_800_001, 400_002, 13]]
    (pkg / "project.json").write_text(json.dumps(m))
    return pkg


def _material(glb: Path) -> list[g.Material]:
    return g.GLTF2().load(str(glb)).materials


def test_planmodell_obj_erklaert_durchsichtig_und_pruefbar(tmp_path: Path) -> None:
    from scanview_import.mesh_verify import verify_mesh
    from scanview_import.planmodell import add_planmodell

    pkg = ziel(tmp_path)
    src = quader(tmp_path / "plan.obj")
    wolke = (pkg / "cloud.las").read_bytes()
    m = add_planmodell(src, pkg, f"  {GRUND} ", unit="m", dreiecke=0, mobil_dreiecke=500)
    layer = m["layers"][1]
    assert layer["id"] == "planmodell" and layer["kind"] == "mesh" and layer["format"] == "gltf"
    assert layer["provenance"] == {"kind": "design", "interpolated": False,
                                   "scaleVerified": False, "scaleSource": "unit:cli"}
    assert layer["frameCheck"] == {"declared": True, "reason": GRUND}
    assert layer["verify"]["ok"] is True
    vermerk = layer["sourceOptions"]["planmodell"]
    assert vermerk["farbe"] == "#7FA7C9" and vermerk["deckkraft"] == 0.35
    assert "lage" not in layer["sourceOptions"]
    assert (pkg / "cloud.las").read_bytes() == wolke
    # Alle Stufen durchsichtig (BLEND, Alpha 0,35) und blaugrau, damit der Bestand durchscheint.
    for stufe in ("model", "preview", "mobile"):
        glb = pkg / f"layers/planmodell/{stufe}.glb"
        mats = _material(glb)
        assert [mat.alphaMode for mat in mats] == ["BLEND"]
        assert mats[0].pbrMetallicRoughness.baseColorFactor[3] == pytest.approx(0.35)
        netz = read_mesh(glb)
        assert netz.alphas is not None and netz.alphas[0] == pytest.approx(0.35)
        # Einheitlich blaugrau (gleicher Weg wie Vertexfarben von Scan-Meshes): COLOR_0 ist linear,
        # read_mesh rechnet an der glTF-Grenze nach sRGB zurück. Ohne Linearisierung beim Schreiben
        # käme hier ein hellerer Wert an (der Viewer zeigte die Farbe zu hell).
        assert netz.colors is not None and np.ptp(netz.colors, axis=0).max() < 1e-6
        assert np.abs(netz.colors[0, :3] * 255 - [0x7F, 0xA7, 0xC9]).max() < 1
    # verify liest die Quelle nach, wendet die vermerkte Darstellung an und prüft keine Deckung.
    rep = verify_mesh(src, pkg, ebene="planmodell")
    assert rep["ok"] is True and rep["sourceIdentityOk"] is True
    assert rep["frameCheck"] == {"declared": True, "reason": GRUND}
    assert rep["stages"]["model"]["alpha"]["ok"] is True
    falsch = tmp_path / "falsch.obj"
    falsch.write_text(src.read_text() + "# andere Datei\n")
    assert verify_mesh(falsch, pkg, ebene="planmodell")["sourceIdentityOk"] is False
    # Ein Planmodell ist kein Anker für add-kacheln.
    from scanview_import.kacheln.einhaengen import ist_anker
    assert ist_anker(layer) is False


def test_planmodell_farbe_und_deckkraft(tmp_path: Path) -> None:
    from scanview_import.mesh_verify import verify_mesh
    from scanview_import.planmodell import add_planmodell

    pkg = ziel(tmp_path)
    src = quader(tmp_path / "plan.obj")
    for falsch in ({"planfarbe": "rot"}, {"planfarbe": "#12345"}, {"deckkraft": 0.0},
                   {"deckkraft": 1.5}, {"deckkraft": float("nan")}):
        with pytest.raises(ValueError, match=r"planfarbe|deckkraft"):
            add_planmodell(src, pkg, GRUND, unit="m", **falsch)
    for leer in (None, "", "   "):
        with pytest.raises(ValueError, match=r"rahmen-erklaert|Begründung"):
            add_planmodell(src, pkg, leer, unit="m")
    m = add_planmodell(src, pkg, GRUND, unit="m", dreiecke=0, mobil_dreiecke=0,
                       planfarbe="#ff0000", deckkraft=0.3, ebene="soll", titel="Soll")
    layer = m["layers"][1]
    assert (layer["id"], layer["title"]) == ("soll", "Soll")
    assert layer["sourceOptions"]["planmodell"]["farbe"] == "#FF0000"
    netz = read_mesh(pkg / layer["url"])
    assert netz.alphas is not None and netz.alphas[0] == pytest.approx(0.3)
    assert np.allclose(netz.colors, [1, 0, 0])
    assert verify_mesh(src, pkg, ebene="soll")["ok"] is True


@pytest.mark.parametrize(
    ("art", "kwargs"),
    [("fern", {"versatz": (10_000.0, 0.0, 0.0)}),
     ("hoehe", {"versatz": (0.0, 0.0, 200.0)}),
     ("millimeter", {"faktor": 1000.0})],
)
def test_planmodell_huellentor(tmp_path: Path, art: str, kwargs: dict) -> None:
    from scanview_import.planmodell import add_planmodell

    pkg = ziel(tmp_path)
    vorher = _baum(pkg)
    src = quader(tmp_path / "plan.obj", **kwargs)
    with pytest.raises(ValueError, match="Hüllentor Planmodell"):
        add_planmodell(src, pkg, GRUND, unit="m", dreiecke=0)
    assert _baum(pkg) == vorher
    # Ein geplanter Anbau neben dem Bestand liegt im großzügigen Paketbereich.
    anbau = quader(tmp_path / "anbau.obj", versatz=(15.0, 0.0, 0.0))
    add_planmodell(anbau, pkg, GRUND, unit="m", dreiecke=0, mobil_dreiecke=0)


def _blend_glb(path: Path, alpha: float) -> Path:
    """GLB mit einem durchsichtigen Material (über den eigenen Schreiber)."""
    from scanview_import.mesh_gltf import write_glb

    mesh = read_mesh(quader(path.with_suffix(".obj")), unit="m")
    mesh.alphas = [alpha]
    origin = mesh.positions.min(axis=0)
    write_glb(mesh, path, origin, {}, node_origin=True)
    return path


def test_gltf_blend_nur_fuer_planmodelle(tmp_path: Path) -> None:
    from scanview_import.mesh_convert import add_mesh, convert_mesh
    from scanview_import.planmodell import add_planmodell

    glb = _blend_glb(tmp_path / "glas.glb", 0.25)
    assert read_mesh(glb).alphas[0] == pytest.approx(0.25)
    pkg = ziel(tmp_path)
    vorher = _baum(pkg)
    with pytest.raises(ValueError, match="nur für Planmodelle"):
        add_mesh(glb, pkg, same_frame=True, dreiecke=0)
    with pytest.raises(ValueError, match="nur für Planmodelle"):
        convert_mesh(glb, tmp_path / "neu", dreiecke=0)
    assert _baum(pkg) == vorher and not (tmp_path / "neu").exists()
    with pytest.raises(ValueError, match="planfarbe"):
        add_planmodell(glb, pkg, GRUND, planfarbe="#00FF00")
    m = add_planmodell(glb, pkg, GRUND, dreiecke=0, mobil_dreiecke=0)
    assert m["layers"][1]["sourceOptions"]["planmodell"] == {
        "farbe": None, "deckkraft": None, "huellentor": m["layers"][1]["sourceOptions"]
        ["planmodell"]["huellentor"]}
    assert read_mesh(pkg / m["layers"][1]["url"]).alphas[0] == pytest.approx(0.25)
    # --deckkraft wirkt bei glTF zusätzlich auf die Materialdeckkraft.
    m = add_planmodell(glb, pkg, GRUND, dreiecke=0, mobil_dreiecke=0, deckkraft=0.5,
                       ebene="plan-b")
    assert read_mesh(pkg / m["layers"][2]["url"]).alphas[0] == pytest.approx(0.125)


def test_gltf_mask_abgelehnt(tmp_path: Path) -> None:
    glb = _blend_glb(tmp_path / "maske.glb", 0.5)
    doc = g.GLTF2().load(str(glb))
    doc.materials[0].alphaMode = "MASK"
    doc.save(str(tmp_path / "maske2.glb"))
    with pytest.raises(ValueError, match="MASK"):
        read_mesh(tmp_path / "maske2.glb")


def test_cli_planmodell(tmp_path: Path, capsys) -> None:
    pkg = ziel(tmp_path)
    src = quader(tmp_path / "plan.obj")
    basis = ["add", str(src), str(pkg), "--unit", "m", "--dreiecke", "0",
             "--mobil-dreiecke", "0"]
    vorher = _baum(pkg)
    # Pflicht und Ausschlüsse: nichts geschrieben.
    assert main([*basis, "--planmodell"]) == 1
    assert "--rahmen-erklaert" in capsys.readouterr().err
    assert main([*basis, "--same-frame", "--rahmen-erklaert", GRUND]) == 1
    assert "nur mit --planmodell" in capsys.readouterr().err
    assert main([*basis, "--same-frame", "--deckkraft", "0.5"]) == 1
    assert main([*basis, "--planmodell", "--rahmen-erklaert", GRUND,
                 "--rahmen-grenze", "20,150"]) == 1
    assert "nicht mit --planmodell" in capsys.readouterr().err
    # --same-frame verlangt eine Deckungsprüfung, die das Planmodell nicht macht: klare Absage.
    assert main([*basis, "--planmodell", "--rahmen-erklaert", GRUND, "--same-frame"]) == 1
    assert "--same-frame nicht mit --planmodell" in capsys.readouterr().err
    assert _baum(pkg) == vorher
    assert main([*basis, "--planmodell", "--rahmen-erklaert", GRUND, "--titel", "Entwurf",
                 "--planfarbe", "#A0B0C0", "--deckkraft", "0.4"]) == 0
    m = json.loads(capsys.readouterr().out)
    layer = m["layers"][1]
    assert (layer["id"], layer["title"]) == ("planmodell", "Entwurf")
    assert layer["provenance"]["kind"] == "design"
    assert main(["verify", str(src), str(pkg), "--ebene", "planmodell"]) == 0
    rep = json.loads(capsys.readouterr().out)
    assert rep["ok"] is True and rep["frameCheck"]["declared"] is True


def test_sonne_waehlt_ohne_id_kein_planmodell() -> None:
    pytest.importorskip("pandas")
    from scanview_import.sonne.rechnung import mesh_ebene

    m = {"layers": [{"id": "plan", "kind": "mesh", "provenance": {"kind": "design"}},
                    {"id": "mesh", "kind": "mesh", "provenance": {"kind": "other"}}]}
    assert mesh_ebene(m, None)["id"] == "mesh"
    assert mesh_ebene(m, "plan")["id"] == "plan"
    with pytest.raises(ValueError, match="keine"):
        mesh_ebene({"layers": m["layers"][:1]}, None)


def test_planmodell_quellrahmen_vor_huellentor_und_verify(tmp_path: Path) -> None:
    """Quellrahmen wirkt beim Planmodell vor Hüllentor und Darstellung; verify wendet ihn an."""
    from scanview_import.mesh_verify import verify_mesh
    from scanview_import.planmodell import add_planmodell

    pkg = ziel(tmp_path)
    # 10 km daneben: ohne Quellrahmen schlägt das Hüllentor an (siehe test_planmodell_huellentor).
    src = quader(tmp_path / "plan.obj", versatz=(10_000.0, 0.0, 0.0))
    rahmen = tmp_path / "rahmen.json"
    rahmen.write_text(json.dumps({"t": [-10_000.0, 0.0, 0.0], "herkunft": "synthetisch"}))
    with pytest.raises(ValueError, match="--up und --quellrahmen"):
        add_planmodell(src, pkg, GRUND, unit="m", up="z", quellrahmen=rahmen)
    m = add_planmodell(src, pkg, GRUND, unit="m", dreiecke=0, mobil_dreiecke=0,
                       quellrahmen=rahmen, ebene="soll", titel="Soll")
    layer = m["layers"][1]
    assert layer["id"] == "soll" and layer["title"] == "Soll"
    assert layer["sourceOptions"]["quellrahmen"]["t"] == [-10_000.0, 0.0, 0.0]
    assert layer["provenance"]["kind"] == "design"
    assert layer["provenance"]["scaleSource"] == "unit:cli"  # Maßstab 1: kein Quellrahmen-Maß
    assert verify_mesh(src, pkg, ebene="soll")["ok"] is True
    # Negativkontrolle: ohne den Vermerk misst verify gegen die rohe Lage und scheitert.
    roh = json.loads((pkg / "project.json").read_text())
    del roh["layers"][1]["sourceOptions"]["quellrahmen"]
    (pkg / "project.json").write_text(json.dumps(roh))
    assert verify_mesh(src, pkg, ebene="soll")["ok"] is False


def test_cli_add_ebene_id_mit_quellrahmen(tmp_path: Path) -> None:
    """add --ebene-id --titel --quellrahmen: zweite Mesh-Ebene, Quellrahmen vermerkt."""
    from test_quellrahmen import Y_NACH_Z

    pkg = ziel(tmp_path)
    src = quader(tmp_path / "plan.obj")
    # Dieselbe Geometrie in y oben (x, z, -y) schreiben; der Quellrahmen bringt sie zurück.
    zeilen = []
    for zeile in src.read_text().splitlines():
        if zeile.startswith("v "):
            x, y, z = (float(w) for w in zeile.split()[1:])
            zeile = f"v {x:.3f} {z:.3f} {-y:.3f}"
        zeilen.append(zeile)
    yoben = tmp_path / "yoben.obj"
    yoben.write_text("\n".join(zeilen) + "\n")
    rahmen = tmp_path / "rahmen.json"
    rahmen.write_text(json.dumps({"achsentausch_A": Y_NACH_Z, "herkunft": "synthetisch"}))
    assert main(["add", str(yoben), str(pkg), "--planmodell", "--rahmen-erklaert", GRUND,
                 "--unit", "m", "--dreiecke", "0", "--mobil-dreiecke", "0",
                 "--ebene-id", "soll-y", "--titel", "Soll y", "--quellrahmen", str(rahmen)]) == 0
    layer = json.loads((pkg / "project.json").read_text())["layers"][1]
    assert layer["id"] == "soll-y" and layer["title"] == "Soll y"
    assert layer["sourceOptions"]["quellrahmen"]["herkunft"] == "synthetisch"
    lo, hi = np.asarray(layer["boundsWorld"])
    np.testing.assert_allclose(lo, [5_800_000, 400_000, 10], atol=1e-3)
    np.testing.assert_allclose(hi, [5_800_003, 400_003, 14], atol=1e-3)
