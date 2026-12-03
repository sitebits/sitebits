"""2D-Ansichten (Orthofotos, Pläne; experimentell): Kacheln und Deskriptor über /data mit
derselben Zugriffsprüfung wie jede Paketdatei, Liste der Blätter in `paket_lesen`.

Negativtests: fremdes Projekt (NT-TRENNUNG), Arbeitsordner, fremde Endungen und Pfadtricks unter
`ansichten2d/` (NT-PFADE). Gäste: `test_teilen.py::test_gast_ansichten2d_nie` (NT-FREIGABE).
Orthofotos (`orthofotos/<id>/`) liegen hinter der Freigabe wie Fotos (F20, NT-FREIGABE), Pläne
nicht."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from projektwelt import KIRCHE, OST, Konto, projektwelt, verbindung  # noqa: F401  (Fixture)
from test_authz import authz, mit_paketen  # noqa: F401  (Fixture)

from scanview_server import ansichten2d, freigabe, katalog, paket
from scanview_server.routen_api import _ziel_aus_uri

BLATT: dict[str, Any] = {
    "id": "eg", "title": "Grundriss EG", "kind": "plan", "path": "ansichten2d/eg/",
    "tiles": {"scheme": "xyz-pixel", "url": "ansichten2d/eg/{z}/{x}/{y}.webp", "format": "webp",
              "tileSizePx": 256, "levels": 2, "resolutions": [2, 1], "count": 3,
              "sizeBytes": 30},
    "widthPx": 400, "heightPx": 200, "pxPerM": 100.0,
    "scale": {"denominator": 100, "dpi": 254},
    "source": {"format": "PNG", "sizeBytes": 1, "sha256": "a" * 64}, "georef": None,
}


def _daten(c: TestClient) -> Path:
    return Path(c.app.state.settings.data_dir)  # type: ignore[attr-defined]


ORTHO: dict[str, Any] = BLATT | {
    "id": "luft", "title": "Luftbild", "kind": "orthophoto", "path": "orthofotos/luft/",
    "tiles": BLATT["tiles"] | {"url": "orthofotos/luft/{z}/{x}/{y}.webp"}}
ORTHO_KACHELN = ("orthofotos/luft/0/0/0.webp", "orthofotos/luft/1/0/0.webp",
                 "orthofotos/luft/1/1/0.webp")


def _hinweis(d: Path, anzahl: int | None) -> None:
    m = json.loads((d / "project.json").read_text())
    if anzahl is None:
        m.pop("views2d", None)
    else:
        m["views2d"] = {"url": "ansichten2d.json", "count": anzahl}
    (d / "project.json").write_text(json.dumps(m))


def _ansichten(d: Path, views: list[Any] | None = None, *, roh: str | None = None) -> None:
    for rel in ORTHO_KACHELN:
        (d / rel).parent.mkdir(parents=True, exist_ok=True)
        (d / rel).write_bytes(b"RIFF ortho " + rel.encode())
    for rel in ("ansichten2d/eg/0/0/0.webp", "ansichten2d/eg/1/0/0.webp",
                "ansichten2d/eg/1/1/0.webp", ".ansichten2d-neu-og/0/0/0.webp",
                "ansichten2d/eg/.neu/0.webp", "ansichten2d/eg/info.xml",
                "ansichten2d/eg/blatt.svg", "ansichten2d/eg/blatt.html"):
        (d / rel).parent.mkdir(parents=True, exist_ok=True)
        (d / rel).write_bytes(b"RIFF")
    v = [BLATT] if views is None else views
    text = roh if roh is not None else json.dumps({"formatVersion": 1, "views": v})
    (d / "ansichten2d.json").write_text(text)
    _hinweis(d, len(v) or None)


@pytest.fixture
def welt(projektwelt: dict[str, Konto]) -> dict[str, Konto]:  # noqa: F811
    _ansichten(_daten(projektwelt["betrachter"].c) / "ost")
    return projektwelt


def test_mitglied_laedt_kacheln_und_deskriptor(welt: dict[str, Konto]) -> None:
    c = welt["betrachter"].c
    for rel in ("ansichten2d.json", "ansichten2d/eg/0/0/0.webp", "ansichten2d/eg/1/1/0.webp"):
        assert freigabe.ebene_von(rel) is None  # nicht hinter dem Panorama-/Foto-Tor
        assert authz(c, f"/data/ost/{rel}") == 200, rel
    assert authz(c, "/data/ost/ansichten2d/eg/1/0/0.webp?v=1", method="HEAD") == 200


def test_fremdes_projekt_und_ohne_sitzung(welt: dict[str, Konto]) -> None:
    """NT-TRENNUNG: Konto ohne Rolle in „ost“ bekommt weder Kachel noch Deskriptor."""
    fremd = welt["leitung_kirche"].c
    assert authz(fremd, "/data/ost/ansichten2d.json") == 404
    assert authz(fremd, "/data/ost/ansichten2d/eg/0/0/0.webp") == 404
    assert fremd.get(f"{OST}/paket").status_code == 404
    anonym = TestClient(fremd.app)
    assert authz(anonym, "/data/ost/ansichten2d/eg/0/0/0.webp") == 401


@pytest.mark.parametrize("rel", [
    ".ansichten2d-neu-og/0/0/0.webp",          # Arbeitsordner des Imports
    "ansichten2d/eg/.neu/0.webp",              # versteckter Unterordner
    "ansichten2d/eg/info.xml",                 # keine Paket-Endung
    "ansichten2d/eg/blatt.svg",                # aktive Inhalte
    "ansichten2d/eg/blatt.html",
    "ansichten2d/eg/0,0,256,256/256,/0/default.jpg",  # IIIF-Level-0-Form: bewusst nicht
    "ansichten2d/eg/../../kirche/cloud.copc.laz",
    "ansichten2d/eg/%2e%2e/%2e%2e/project.json",
    "ansichten2d//eg/0/0/0.webp",
])
def test_pfade_unter_ansichten2d_404(welt: dict[str, Konto], rel: str) -> None:
    """NT-PFADE: auch für ein Mitglied 404."""
    c = welt["betrachter"].c
    assert authz(c, "/data/ost/ansichten2d/eg/0/0/0.webp") == 200
    assert authz(c, f"/data/ost/{rel}") == 404


def test_iiif_pfade_scheitern_an_der_pfadpruefung() -> None:
    """Begründung für XYZ statt IIIF Level 0: Kommas lässt _ziel_aus_uri nicht zu."""
    assert _ziel_aus_uri("/data/ost/ansichten2d/eg/0,0,256,256/256,/0/default.jpg") is None
    rel = "ansichten2d/eg/3/2/1.webp"
    assert _ziel_aus_uri(f"/data/ost/{rel}") == ("ost", rel)


def test_paket_lesen_listet_blaetter_ohne_pfade(welt: dict[str, Konto]) -> None:
    for wer in ("betrachter", "rueckmelder", "leitung"):
        p = welt[wer].get(f"{OST}/paket").json()
        assert p["ansichten2d"] == [{
            "id": "eg", "titel": "Grundriss EG", "art": "plan", "breitePx": 400,
            "hoehePx": 200, "pxProM": 100.0, "massstab": {"n": 100, "dpi": 254},
            "stufen": 2, "kacheln": 3}], wer
    text = json.dumps(welt["betrachter"].get(f"{OST}/paket").json())
    assert "ansichten2d/eg" not in text and "a" * 64 not in text
    # Paket ohne Blätter: leere Liste
    assert welt["bearbeiter"].get(f"{KIRCHE}/paket").json()["ansichten2d"] == []


@pytest.mark.parametrize(("inhalt", "erwartet"), [
    ('{"formatVersion": 1, "views": [', []),
    ("[]", []),
    ('{"formatVersion": 2, "views": []}', []),
    ("[" * 100_000, []),
])
def test_kaputter_deskriptor_leere_liste(welt: dict[str, Konto], inhalt: str,
                                         erwartet: list[Any]) -> None:
    _ansichten(_daten(welt["betrachter"].c) / "ost", roh=inhalt)
    r = welt["betrachter"].get(f"{OST}/paket")
    assert r.status_code == 200 and r.json()["ansichten2d"] == erwartet
    assert r.json()["ebenen"]  # der Rest der Antwort bleibt


def test_ungueltige_eintraege_fallen_weg(welt: dict[str, Konto]) -> None:
    schlecht: list[Any] = [
        "kein objekt", BLATT | {"id": "../x"}, BLATT | {"kind": "karte"},
        BLATT | {"widthPx": True}, BLATT | {"title": 5}, BLATT | {"tiles": None},
        BLATT,  # doppelt: zählt einmal
        # gleiche Regel wie der Browser (deskriptor.ts): kaputte Maßstabsangaben verwerfen das Blatt
        BLATT | {"id": "og", "pxPerM": float("inf")},
        BLATT | {"id": "ug", "scale": {"denominator": -1, "dpi": 1}},
        BLATT | {"id": "dg", "tiles": BLATT["tiles"] | {"resolutions": [4, 1]}},
        BLATT | {"id": "kg", "tiles": BLATT["tiles"] | {"scheme": "iiif"}},
        BLATT | {"id": "sg", "tiles": BLATT["tiles"] | {"format": "svg"}},
        BLATT | {"id": "lg", "tiles": BLATT["tiles"] | {"levels": 3, "resolutions": [4, 2, 1]}},
        BLATT | {"id": "zg", "tiles": BLATT["tiles"] | {"count": 0}},
        BLATT | {"id": "ok", "pxPerM": None, "scale": None},
    ]
    _ansichten(_daten(welt["betrachter"].c) / "ost", [BLATT, *schlecht])
    liste = welt["betrachter"].get(f"{OST}/paket").json()["ansichten2d"]
    assert [a["id"] for a in liste] == ["eg", "ok"]
    assert liste[1]["pxProM"] is None and liste[1]["massstab"] is None


def test_deskriptor_zu_gross_oder_symlink(tmp_path: Path) -> None:
    (tmp_path / "ansichten2d.json").write_text(" " * (ansichten2d.MAX_JSON + 1))
    assert paket.ansichten2d(tmp_path) == []
    ziel = tmp_path / "echt.json"
    ziel.write_text(json.dumps({"formatVersion": 1, "views": [BLATT]}))
    assert paket.ansichten2d(tmp_path / "x") == []  # fehlt
    (tmp_path / "ansichten2d.json").unlink()
    (tmp_path / "ansichten2d.json").symlink_to(ziel)
    assert paket.ansichten2d(tmp_path) == []


def test_katalog_mit_vielen_kacheldateien(tmp_path: Path) -> None:
    """Katalog-Neuladen läuft über jede Datei (_groesse_ohne_links); 20 000 Kacheln bleiben im
    Sekundenbereich. Gemessene Werte stehen in betrieb.md und sicherheitsarchitektur.md; hier nur
    die obere Schranke."""
    d = tmp_path / "gross"
    d.mkdir()
    (d / "project.json").write_text(json.dumps({"schemaVersion": 2, "projectId": "gross",
                                                "layers": []}))
    for z in range(4):
        for x in range(50):
            o = d / "ansichten2d" / "eg" / str(z) / str(x)
            o.mkdir(parents=True)
            for y in range(100):
                (o / f"{y}.webp").write_bytes(b"")
    k = katalog.Katalog(tmp_path)
    t = time.perf_counter()
    k.laden()
    dauer = time.perf_counter() - t
    assert k.get("gross") is not None
    assert dauer < 10, dauer
    assert sum(len(f) for _, _, f in os.walk(d)) == 20_001


def test_projektkarte_zeigt_schalter_ansichten2d(welt: dict[str, Konto]) -> None:
    """Link „2D-Ansichten“ auf der Projektkarte nur mit Hinweis und gültigem Deskriptor."""
    c = welt["betrachter"].c
    c.app.state.katalog.laden()  # type: ignore[attr-defined]
    karten = {k["id"]: k for k in welt["betrachter"].get("/api/projekte").json()["projekte"]}
    assert karten["ost"]["ansichten2d"] is True
    assert welt["betrachter"].get(OST).json()["ansichten2d"] is True
    leitung = {k["id"]: k for k in welt["leitung_kirche"].get("/api/projekte").json()["projekte"]}
    assert leitung["kirche"]["ansichten2d"] is False
    assert "ost" not in leitung  # NT-TRENNUNG: fremde Projekte verraten auch den Schalter nicht


def test_katalog_schalter_ohne_deskriptor_oder_als_ordner(tmp_path: Path) -> None:
    d = tmp_path / "blatt"
    d.mkdir()
    (d / "project.json").write_text(json.dumps({"schemaVersion": 2, "projectId": "blatt",
                                                "layers": []}))
    assert katalog._karte(d).ansichten2d is False
    _hinweis(d, 1)
    (d / "ansichten2d.json").mkdir()  # Ordner statt Datei zählt nicht
    assert katalog._karte(d).ansichten2d is False
    (d / "ansichten2d.json").rmdir()
    for kaputt in ("{}", '{"formatVersion": 1, "views": []}',
                   json.dumps({"formatVersion": 1, "views": [BLATT | {"kind": "karte"}]})):
        (d / "ansichten2d.json").write_text(kaputt)
        assert katalog._karte(d).ansichten2d is False, kaputt
    (d / "ansichten2d.json").write_text(json.dumps({"formatVersion": 1, "views": [BLATT]}))
    assert katalog._karte(d).ansichten2d is True
    _hinweis(d, None)  # ohne Hinweis kein Link (wie parseViews2d im Viewer)
    assert katalog._karte(d).ansichten2d is False


# --- Orthofotos hinter der Freigabe (F20) ---------------------------------------------------------


@pytest.fixture
def ortho(projektwelt: dict[str, Konto]) -> dict[str, Konto]:  # noqa: F811
    _ansichten(_daten(projektwelt["betrachter"].c) / "ost", [BLATT, ORTHO])
    projektwelt["betrachter"].c.app.state.katalog.laden()  # type: ignore[attr-defined]
    return projektwelt


def _freigeben(w: dict[str, Konto], wer: str = "admin", art: str = "personenfrei") -> int:
    return w[wer].schreibe("POST", f"{OST}/freigaben/orthofotos", {"art": art}).status_code


def test_orthofoto_ohne_freigabe_nur_ab_bearbeiter(ortho: dict[str, Konto]) -> None:
    """NT-FREIGABE: Orthofoto-Kacheln ohne Freigabe für Betrachter und Rückmelder 404, auch
    Sicherungskopien; Bearbeiter, Leitung und Admin sehen den Prüfstand. Pläne und Deskriptor
    bleiben für jede Rolle sichtbar."""
    for rel in ORTHO_KACHELN:
        assert freigabe.ebene_von(rel) == "orthofotos"
        for wer in ("betrachter", "rueckmelder"):
            assert authz(ortho[wer].c, f"/data/ost/{rel}") == 404, (wer, rel)
        for wer in ("bearbeiter", "leitung"):
            assert authz(ortho[wer].c, f"/data/ost/{rel}") == 200, (wer, rel)
    for rel in ("ansichten2d.json", "ansichten2d/eg/0/0/0.webp"):
        assert authz(ortho["betrachter"].c, f"/data/ost/{rel}") == 200, rel
    for rel in ("orthofotos.alt/luft/0/0/0.webp", "Orthofotos/luft/0/0/0.webp",
                "ortho-original/luft.webp"):
        assert freigabe.ebene_von(rel) == "orthofotos", rel


def test_orthofoto_nach_freigabe_sichtbar_und_an_hash_gebunden(ortho: dict[str, Konto]) -> None:
    """Freigabe als „personenfrei“ (Admin) macht genau die heutigen Kacheln sichtbar; eine danach
    ausgetauschte Kachel ist wieder 404. „anonymisiert“ scheitert (kein Anonymisierungsblock),
    die Projektleitung darf „personenfrei“ nicht erklären."""
    t = ortho["betrachter"].c
    assert _freigeben(ortho, "leitung", "anonymisiert") == 409
    assert _freigeben(ortho, "leitung", "personenfrei") == 409
    assert _freigeben(ortho, "betrachter") == 403
    assert _freigeben(ortho) == 201
    for rel in ORTHO_KACHELN:
        assert authz(t, f"/data/ost/{rel}") == 200, rel
    stand = {e["ebene"]: e for e in ortho["leitung"].get(f"{OST}/freigaben").json()["ebenen"]}
    assert stand["orthofotos"]["freigabe"]["dateien"] == 3
    assert stand["orthofotos"]["torAktiv"] is True
    d = _daten(t) / "ost"
    (d / ORTHO_KACHELN[0]).write_bytes(b"RIFF ausgetauscht")
    assert authz(t, f"/data/ost/{ORTHO_KACHELN[0]}") == 404
    assert authz(t, f"/data/ost/{ORTHO_KACHELN[1]}") == 200
    # Nicht in der Freigabe (später hinzugefügt oder Sicherungskopie): 404.
    (d / "orthofotos/luft/1/0/1.webp").write_bytes(b"RIFF neu")
    assert authz(t, "/data/ost/orthofotos/luft/1/0/1.webp") == 404


def test_orthofoto_tor_unabhaengig_vom_panoramaschalter(ortho: dict[str, Konto]) -> None:
    """Schaltet die Projektleitung „Panoramen nur freigegeben zeigen“ ab, bleiben Orthofotos zu."""
    d = _daten(ortho["betrachter"].c) / "ost"
    for nur in (False, True):
        assert freigabe.tor_aktiv(d, "orthofotos", nur) is True
    conn = verbindung(ortho["betrachter"].c)
    try:
        assert freigabe.gesperrt(conn, d, "ost", ORTHO_KACHELN[0], "betrachter", False) is True
    finally:
        conn.close()


def test_orthofoto_kaputter_deskriptor_bleibt_zu(ortho: dict[str, Konto]) -> None:
    """Fail closed: unlesbarer Deskriptor → Ebene nicht freigebbar, Kacheln weiter 404."""
    d = _daten(ortho["betrachter"].c) / "ost"
    (d / "ansichten2d.json").write_text('{"formatVersion": 1, "views": [')
    assert authz(ortho["betrachter"].c, f"/data/ost/{ORTHO_KACHELN[0]}") == 404
    assert _freigeben(ortho) == 409
    m = freigabe.manifest(d, "orthofotos")
    assert m.vorhanden and m.fehler and not m.dateien


def test_orthofoto_freigabe_liest_nur_orthofoto_blaetter(tmp_path: Path) -> None:
    """Dateiliste: nur Bilddateien unter orthofotos/<id>/ der Orthofoto-Blätter, keine Pläne,
    keine Symlinks, keine fremden Endungen; ohne Orthofoto-Blatt keine Ebene."""
    d = tmp_path / "p"
    d.mkdir()
    (d / "project.json").write_text(json.dumps({"schemaVersion": 2, "layers": []}))
    (d / "ansichten2d.json").write_text(json.dumps({"formatVersion": 1, "views": [BLATT]}))
    assert freigabe.manifest(d, "orthofotos").vorhanden is False
    _ansichten(d, [BLATT, ORTHO])
    (d / "orthofotos/luft/0/info.xml").write_text("x")
    (d / "orthofotos/luft/0/link.webp").symlink_to(d / ORTHO_KACHELN[0])
    m = freigabe.manifest(d, "orthofotos")
    assert m.vorhanden and m.pflicht and m.fehler is None
    assert sorted(m.dateien) == sorted(ORTHO_KACHELN)


def test_paket_lesen_und_projekt_ohne_orthofoto_fuer_betrachter(ortho: dict[str, Konto]) -> None:
    """`paket_lesen` lässt nicht freigegebene Orthofotos für Betrachter weg, `GET /projekte/{pid}`
    meldet `orthofotos_sichtbar`; der Link der Projektkarte gilt für jede Rolle (Pläne)."""
    def ids(wer: str) -> list[str]:
        return [a["id"] for a in ortho[wer].get(f"{OST}/paket").json()["ansichten2d"]]
    assert ids("betrachter") == ["eg"] and ids("rueckmelder") == ["eg"]
    assert ids("bearbeiter") == ["eg", "luft"]
    assert ortho["betrachter"].get(OST).json()["orthofotos_sichtbar"] is False
    assert ortho["bearbeiter"].get(OST).json()["orthofotos_sichtbar"] is True
    assert ortho["betrachter"].get(OST).json()["ansichten2d"] is True
    assert _freigeben(ortho) == 201
    assert ids("betrachter") == ["eg", "luft"]
    assert ortho["betrachter"].get(OST).json()["orthofotos_sichtbar"] is True
