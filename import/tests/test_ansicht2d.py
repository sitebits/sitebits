"""2D-Ansichten: Kachelpyramide, Deskriptor, Hinweis in project.json, Prüfung, Ablehnungen."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageFile

from scanview_import import ansicht2d
from scanview_import.ansicht2d import Abgelehnt, hinzufuegen, pruefe
from scanview_import.cli import main


def _paket(tmp_path: Path) -> Path:
    pkg = tmp_path / "paket"
    pkg.mkdir()
    m = {"schemaVersion": 2, "projectId": "paket", "revision": 3, "title": "Probe",
         "frame": {"originWorld": [0, 0, 0]}, "layers": [{"id": "punkte", "kind": "pointcloud"}]}
    (pkg / "project.json").write_text(json.dumps(m, indent=2))
    return pkg


def _bild(pfad: Path, b: int, h: int, modus: str = "RGB", **speichern: object) -> Path:
    rng = np.random.default_rng(7)
    baender = {"RGB": 3, "RGBA": 4, "L": 1}[modus]
    form = (h, b, baender) if baender > 1 else (h, b)
    a = rng.integers(0, 256, size=form, dtype=np.uint8)
    Image.fromarray(a, modus).save(pfad, **speichern)  # type: ignore[arg-type]
    return pfad


@pytest.mark.parametrize(("b", "h", "stufen", "anzahl"), [
    (1, 1, 1, 1), (256, 256, 1, 1), (257, 256, 2, 2 + 1), (600, 300, 3, 3 * 2 + 2 + 1),
    (1024, 1024, 3, 16 + 4 + 1),
])
def test_raster(b: int, h: int, stufen: int, anzahl: int) -> None:
    assert ansicht2d.stufen(b, h) == stufen
    assert len(list(ansicht2d.kacheln_soll(b, h))) == anzahl
    masse = ansicht2d.stufen_masse(b, h)
    assert masse[-1] == (b, h) and max(masse[0]) <= 256
    assert ansicht2d.aufloesungen(b, h)[-1] == 1


def test_hinzufuegen_schreibt_pyramide_deskriptor_und_hinweis(tmp_path: Path) -> None:
    pkg = _paket(tmp_path)
    vorher = json.loads((pkg / "project.json").read_text())
    # glatter Verlauf statt Rauschen: verlustbehaftetes WebP gibt ihn treu wieder.
    yy, xx = np.mgrid[0:300, 0:600]
    verlauf = np.stack([xx * 255 // 599, yy * 255 // 299, (xx + yy) % 256], axis=-1)
    quelle = tmp_path / "ortho.tif"
    Image.fromarray(verlauf.astype(np.uint8), "RGB").save(quelle)
    e = hinzufuegen(quelle, pkg, titel="Lageplan Nord", art="orthofoto", px_pro_m=50.0)
    assert e["id"] == "lageplan-nord" and e["kind"] == "orthophoto"
    assert (e["widthPx"], e["heightPx"]) == (600, 300)
    t = e["tiles"]
    assert t["levels"] == 3 and t["resolutions"] == [4, 2, 1] and t["count"] == 9
    # Orthofotos in eigenem Ordner: die Plattform legt ihn hinter die Freigabe (F20).
    assert t["url"] == "orthofotos/lageplan-nord/{z}/{x}/{y}.webp"
    assert e["path"] == "orthofotos/lageplan-nord/" and not (pkg / "ansichten2d").exists()
    # z = 0 ist die gröbste Stufe: ein Bild (150 x 75 sichtbar), aufgefüllt auf 256 px.
    with Image.open(pkg / "orthofotos/lageplan-nord/0/0/0.webp") as k:
        assert k.size == (256, 256) and k.format == "WEBP"
    # volle Stufe: Inhalt der Kachel (1, 0) entspricht dem Quellausschnitt (verlustbehaftet).
    with Image.open(quelle) as q, Image.open(pkg / "orthofotos/lageplan-nord/2/1/0.webp") as k:
        soll = np.asarray(q.crop((256, 0, 512, 256)), dtype=np.int16)
        ist = np.asarray(k.convert("RGB"), dtype=np.int16)
        assert np.abs(soll - ist).mean() < 6
    assert e["source"]["format"] == "TIFF" and len(e["source"]["sha256"]) == 64
    assert "name" not in e["source"] and e["georef"] is None
    d = json.loads((pkg / "ansichten2d.json").read_text())
    assert d["formatVersion"] == 1 and [v["id"] for v in d["views"]] == ["lageplan-nord"]
    nachher = json.loads((pkg / "project.json").read_text())
    assert nachher.pop("views2d") == {"url": "ansichten2d.json", "count": 1}
    assert nachher == vorher  # revision und alles andere unverändert
    assert not [p for p in pkg.iterdir() if p.name.startswith(".")]  # keine Arbeitsreste
    assert pruefe(pkg)["ok"] is True


def test_massstab_plan_und_jpg_mit_alpha_wird_png(tmp_path: Path) -> None:
    pkg = _paket(tmp_path)
    quelle = tmp_path / "plan.png"
    a = np.full((100, 300, 4), 200, dtype=np.uint8)
    a[:, :50, 3] = 0
    Image.fromarray(a, "RGBA").save(quelle)
    e = hinzufuegen(quelle, pkg, titel="Grundriss EG", art="plan", massstab="1:100", dpi=254,
                    id_="eg", fmt="jpg")
    assert e["tiles"]["format"] == "png" and e["kind"] == "plan"
    assert e["path"] == "ansichten2d/eg/" and (pkg / "ansichten2d/eg/0/0/0.png").is_file()
    assert e["pxPerM"] == pytest.approx(100.0)  # 254 dpi = 10 000 px/m auf Papier, 1:100
    assert e["scale"] == {"denominator": 100.0, "dpi": 254}
    # deckendes Alpha fällt weg: dann echte JPEG-Kacheln
    _bild(tmp_path / "voll.png", 50, 50, "RGB")
    e2 = hinzufuegen(tmp_path / "voll.png", pkg, titel="Schnitt", art="plan", fmt="jpg")
    assert e2["tiles"]["format"] == "jpg" and e2["pxPerM"] is None
    assert json.loads((pkg / "project.json").read_text())["views2d"]["count"] == 2
    assert pruefe(pkg)["ok"] is True


def test_metadaten_der_quelle_gelangen_nicht_ins_paket(tmp_path: Path) -> None:
    pkg = _paket(tmp_path)
    exif = Image.Exif()
    exif[0x010F] = "GeheimeKamera"
    quelle = _bild(tmp_path / "q.jpg", 300, 300, "RGB", exif=exif.tobytes())
    hinzufuegen(quelle, pkg, titel="Ortho", art="orthofoto", id_="o", fmt="jpg")
    kacheln = list((pkg / "orthofotos/o").rglob("*.jpg"))
    assert kacheln
    for k in kacheln:
        assert b"GeheimeKamera" not in k.read_bytes()
        with Image.open(k) as bild:
            assert not bild.getexif() and "icc_profile" not in bild.info


@pytest.mark.parametrize(("kw", "meldung"), [
    ({"titel": ""}, "Titel"),
    ({"art": "karte"}, "--art"),
    ({"px_pro_m": -1.0}, "--px-pro-m"),
    ({"px_pro_m": 1.0, "massstab": "1:10", "dpi": 300.0}, "nicht beides"),
    ({"massstab": "1:10"}, "nur zusammen"),
    ({"massstab": "10", "dpi": 300.0}, "1:N"),
    ({"id_": "../x"}, "--id"),
    ({"id_": "Gross"}, "--id"),
    ({"fmt": "png"}, "--format"),
])
def test_eingaben_abgelehnt(tmp_path: Path, kw: dict[str, object], meldung: str) -> None:
    pkg = _paket(tmp_path)
    quelle = _bild(tmp_path / "q.png", 20, 20)
    args: dict[str, object] = {"titel": "T", "art": "plan"} | kw
    with pytest.raises(Abgelehnt, match=meldung):
        hinzufuegen(quelle, pkg, **args)  # type: ignore[arg-type]
    assert not (pkg / "ansichten2d.json").exists() and not (pkg / "ansichten2d").exists()


def test_vorhandene_id_nie_ueberschrieben(tmp_path: Path) -> None:
    pkg = _paket(tmp_path)
    quelle = _bild(tmp_path / "q.png", 20, 20)
    hinzufuegen(quelle, pkg, titel="A", art="plan", id_="a")
    vorher = (pkg / "ansichten2d.json").read_bytes()
    with pytest.raises(Abgelehnt, match="gibt es schon"):
        hinzufuegen(quelle, pkg, titel="B", art="plan", id_="a")
    assert (pkg / "ansichten2d.json").read_bytes() == vorher
    # ohne --id: neue Kennung statt Überschreiben
    assert hinzufuegen(quelle, pkg, titel="A", art="plan")["id"] == "a-2"


@pytest.mark.filterwarnings("ignore::PIL.Image.DecompressionBombWarning")
def test_pixelgrenze_vor_dem_laden(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Negativkontrolle Dekompressionsbombe: Größe aus dem Kopf, abgelehnt ohne load()."""
    pkg = _paket(tmp_path)
    quelle = _bild(tmp_path / "gross.png", 300, 300)
    monkeypatch.setattr(ansicht2d, "MAX_PIXEL", 300 * 299)
    geladen: list[bool] = []
    monkeypatch.setattr(ImageFile.ImageFile, "load", lambda self: geladen.append(True))
    with pytest.raises(Abgelehnt, match="Grenze"):
        hinzufuegen(quelle, pkg, titel="T", art="plan")
    assert not geladen
    assert Image.MAX_IMAGE_PIXELS != 300 * 299  # Pillows Grenze wiederhergestellt


def test_speicherpruefung(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pkg = _paket(tmp_path)
    quelle = _bild(tmp_path / "q.png", 100, 100)
    monkeypatch.setattr(ansicht2d, "_verfuegbar_bytes", lambda: 1000)
    with pytest.raises(Abgelehnt, match="Arbeitsspeicher"):
        hinzufuegen(quelle, pkg, titel="T", art="plan")


@pytest.mark.parametrize("inhalt", [b"", b"kein bild", b"<svg xmlns='http://www.w3.org/2000/svg'/>"])
def test_kein_bild_abgelehnt(tmp_path: Path, inhalt: bytes) -> None:
    pkg = _paket(tmp_path)
    (tmp_path / "x.png").write_bytes(inhalt)
    with pytest.raises(Abgelehnt, match="kein lesbares"):
        hinzufuegen(tmp_path / "x.png", pkg, titel="T", art="plan")


def test_abgeschnittenes_png_abgelehnt_ohne_reste(tmp_path: Path) -> None:
    pkg = _paket(tmp_path)
    quelle = _bild(tmp_path / "q.png", 400, 400)
    (tmp_path / "kaputt.png").write_bytes(quelle.read_bytes()[:2000])
    with pytest.raises(Abgelehnt, match="beschädigt"):
        hinzufuegen(tmp_path / "kaputt.png", pkg, titel="T", art="plan")
    assert sorted(p.name for p in pkg.iterdir()) == ["project.json"]


def test_16bit_abgelehnt(tmp_path: Path) -> None:
    pkg = _paket(tmp_path)
    Image.fromarray(np.zeros((10, 10), dtype=np.uint16)).save(tmp_path / "t.png")
    with pytest.raises(Abgelehnt, match="8-bit"):
        hinzufuegen(tmp_path / "t.png", pkg, titel="T", art="plan")


def test_pruefung_findet_fehler(tmp_path: Path) -> None:
    """Negativkontrollen der Prüfung: fehlende, fremde, falsch große Kachel, falscher Zähler."""
    pkg = _paket(tmp_path)
    hinzufuegen(_bild(tmp_path / "q.png", 600, 300), pkg, titel="T", art="plan", id_="t")
    assert pruefe(pkg)["ok"] is True
    blatt = pkg / "ansichten2d/t"
    (blatt / "2/2/0.webp").unlink()
    (blatt / "9").mkdir()
    (blatt / "9/fremd.webp").write_bytes(b"x")
    Image.new("RGB", (10, 10)).save(blatt / "0/0/0.webp", "WEBP")
    fehler = pruefe(pkg)["ansichten"][0]["fehler"]
    assert any("fehlen" in f for f in fehler)
    assert any("unerwartete" in f for f in fehler)
    assert any("10×10" in f for f in fehler)  # noqa: RUF001 (Malzeichen)
    m = json.loads((pkg / "project.json").read_text())
    m["views2d"]["count"] = 5
    (pkg / "project.json").write_text(json.dumps(m))
    assert any("views2d" in str(e["fehler"]) for e in pruefe(pkg)["ansichten"])


@pytest.mark.parametrize(("b", "h"), [(513, 257), (1, 1000), (1025, 3), (257, 257)])
def test_ungerade_groessen_ende_zu_ende(tmp_path: Path, b: int, h: int) -> None:
    """reduce(2) rundet wie stufen_masse auf; an Kachelgrenzen (513 → 257 → 129) entscheidend."""
    pkg = _paket(tmp_path)
    e = hinzufuegen(_bild(tmp_path / "q.png", b, h), pkg, titel="T", art="plan", id_="t")
    assert e["tiles"]["count"] == len(list(ansicht2d.kacheln_soll(b, h)))
    assert pruefe(pkg)["ok"] is True


def test_pruefung_findet_reste(tmp_path: Path) -> None:
    pkg = _paket(tmp_path)
    hinzufuegen(_bild(tmp_path / "q.png", 20, 20), pkg, titel="T", art="plan", id_="t")
    (pkg / "ansichten2d/waise/0/0").mkdir(parents=True)
    (pkg / "orthofotos/t/0/0").mkdir(parents=True)  # Plan-Kennung im Orthofoto-Ordner: Rest
    (pkg / ".ansichten2d-neu-x").mkdir()
    fehler = " ".join(f for e in pruefe(pkg)["ansichten"] for f in e["fehler"])
    assert "waise" in fehler and ".ansichten2d-neu-x" in fehler
    assert "orthofotos/t/" in fehler


def test_kennung_gilt_ueber_beide_ordner(tmp_path: Path) -> None:
    """Ein Orthofoto-Ordner mit der Kennung sperrt sie auch für einen Plan (nie überschrieben)."""
    pkg = _paket(tmp_path)
    (pkg / "orthofotos/t").mkdir(parents=True)
    with pytest.raises(Abgelehnt, match="gibt es schon"):
        hinzufuegen(_bild(tmp_path / "q.png", 20, 20), pkg, titel="T", art="plan", id_="t")


def test_pruefung_lehnt_falschen_ordner_je_art_ab(tmp_path: Path) -> None:
    """Ein Orthofoto, dessen Eintrag auf ansichten2d/ zeigt, fiele aus der Freigabe heraus."""
    pkg = _paket(tmp_path)
    hinzufuegen(_bild(tmp_path / "q.png", 20, 20), pkg, titel="T", art="plan", id_="t")
    d = json.loads((pkg / "ansichten2d.json").read_text())
    d["views"][0]["kind"] = "orthophoto"
    (pkg / "ansichten2d.json").write_text(json.dumps(d))
    fehler = pruefe(pkg)["ansichten"][0]["fehler"]
    assert "path/kind ungültig" in fehler


def test_cli(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    pkg = _paket(tmp_path)
    quelle = _bild(tmp_path / "q.jpg", 300, 200, "RGB")
    assert main(["ansicht2d-hinzufuegen", str(quelle), str(pkg), "--titel", "Ortho",
                 "--art", "orthofoto", "--px-pro-m", "20"]) == 0
    assert json.loads(capsys.readouterr().out)["id"] == "ortho"
    assert main(["ansicht2d-pruefen", str(pkg)]) == 0
    capsys.readouterr()
    assert main(["ansicht2d-hinzufuegen", str(tmp_path / "fehlt.png"), str(pkg), "--titel",
                 "X", "--art", "plan"]) == 2
    err = capsys.readouterr().err
    assert err.startswith("Abgelehnt:") and str(tmp_path) not in err
