"""VR-Beleg: strikte Grenzen, Viewer/Token, Export und Geometrie-Änderungen."""
import csv
import dataclasses
import io
import json
import zipfile

import pytest
from conftest import csrf
from fadenwelt import BASIS, Welt, welt  # noqa: F401 — gemeinsame Rollen-/Token-Fixture

from scanview_server import export, genauigkeit, gitexport, inhalte, maengelliste, protokoll
from scanview_server.web import Ungueltig

VR = {"art": "vr", "zeigeunsicherheitM": [0.002, 0.003], "massstab": 100}
QUELLE = {"source": "mesh", "layerId": "modell"}
MESSUNG = {"kind": "distance", "points": [[0, 0, 0], [3, 4, 0]],
           "pointSources": [QUELLE, QUELLE], "erfassung": VR}
POI = {"title": "VR-Befund 1", "category": "Mangel", "note": "", "position": [1, 2, 3],
       "station": None, "positionSource": QUELLE,
       "erfassung": {**VR, "zeigeunsicherheitM": [0.002]}}


@pytest.mark.parametrize("wert", [None, {}, {**VR, "extra": 1}, {**VR, "art": "desktop"},
    {**VR, "massstab": True}, {**VR, "massstab": 1.0}, {**VR, "massstab": 10},
    {**VR, "zeigeunsicherheitM": []}, {**VR, "zeigeunsicherheitM": [0]},
    {**VR, "zeigeunsicherheitM": [0, 0, 0]}, {**VR, "zeigeunsicherheitM": [True, 0]},
    {**VR, "zeigeunsicherheitM": [False, 0]},
    *({**VR, "zeigeunsicherheitM": [x, 0]} for x in [-1, 10**1000, 5.00001, float("nan"),
                                                   float("inf"), "0.01"])])
def test_ungueltiger_beleg(wert):
    with pytest.raises(Ungueltig):
        inhalte.messung_pruefen({**MESSUNG, "erfassung": wert})


def test_legacy_und_grenzen():
    assert inhalte.messung_pruefen(MESSUNG)["erfassung"] == VR
    assert inhalte.poi_pruefen(POI)["erfassung"] == POI["erfassung"]
    alt = {k: v for k, v in MESSUNG.items() if k != "erfassung"}
    assert "erfassung" not in inhalte.messung_pruefen(alt)
    assert inhalte.messung_pruefen({**MESSUNG, "erfassung": {**VR,
        "zeigeunsicherheitM": [0, 0.05]}})["erfassung"]["zeigeunsicherheitM"] == [0, 0.05]
    with pytest.raises(Ungueltig):
        inhalte.poi_pruefen({**POI, "erfassung": VR})


@pytest.mark.parametrize(("tabelle", "daten", "feld", "neu"), [
    ("messungen", MESSUNG, "points", [[0, 0, 0], [9, 0, 0]]),
    ("messungen", MESSUNG, "pointSources", [None, None]),
    ("pois", POI, "position", [9, 0, 0]),
    ("pois", POI, "positionSource", None),
])
def test_aenderung_verwirft_beleg(tabelle, daten, feld, neu):
    assert "erfassung" not in inhalte._zusammenfuehren(tabelle, daten, {feld: neu})
    assert inhalte._zusammenfuehren(tabelle, daten, {"erfassung": daten["erfassung"]}) \
        == daten


def eintrag(daten, eid="M-vr"):
    return inhalte.Eintrag(id=eid, version=1, daten=daten, paket_revision=1,
                           erstellt_von=None, erstellt_am=1, geaendert_von=None,
                           geaendert_am=1, geaendert_von_name=None)


def test_exporte_csv_json_xlsx_und_legacy():
    m, p = eintrag(MESSUNG), eintrag(POI, "P-vr")
    for faden in (None, (("Status",), {"P-vr": ["offen"]})):
        text = export.csv_text([p], [m], faden)
        rows = list(csv.DictReader(io.StringIO(text.lstrip("\ufeff")), delimiter=";"))
        assert len(rows) == 2
        assert rows[0]["Erfassung"] == rows[1]["Erfassung"] == "in VR gemessen"
        assert rows[1]["Zeigeunsicherheit je Punkt [m]"] == "0,002 | 0,003"
        assert rows[1]["Erfassungsmaßstab"] == "1:100"
        assert None not in rows[0] and None not in rows[1]
    j = export.json_export("synthetisch", 1, "", "", [p], [m], 1)
    assert j["messungen"][0]["erfassung"] == VR
    assert j["pois"][0]["erfassung"] == POI["erfassung"]
    with zipfile.ZipFile(io.BytesIO(maengelliste.xlsx([p], "", 1, 1))) as z:
        xml = z.read("xl/worksheets/sheet1.xml").decode()
    assert "in VR gemessen" in xml and "Zeigeunsicherheit" in xml and "1:100" in xml
    alt = eintrag({k: v for k, v in MESSUNG.items() if k != "erfassung"})
    assert "Erfassung" not in export.csv_text([], [alt])


@pytest.mark.parametrize(("tabelle", "daten"), [("messungen", MESSUNG), ("pois", POI)])
def test_api_token_422_lesbar_und_keine_nachtraegliche_faelschung(welt: Welt, tabelle, daten):  # noqa: F811 — Fixture
    basis = f"{BASIS}/{tabelle}"
    r = welt.post("bear", basis, {"id": "VR-1", "daten": daten})
    assert r.status_code == 201, r.text
    token = welt.token("bear", "schreiben")
    assert token.get(basis).status_code == 200
    assert any(e["daten"].get("erfassung") == daten["erfassung"]
               for e in token.get(basis).json()[tabelle])
    for agent in (False, True):
        client = welt.token("bear", "schreiben", agent=agent)
        assert client.post(basis, json={"daten": daten}).status_code == 422
    assert token.patch(basis + "/VR-1", json={"version": 1,
        "daten": {"erfassung": daten["erfassung"]}}).status_code == 422
    bad = {**daten, "erfassung": {**daten["erfassung"], "massstab": False}}
    assert welt.post("bear", basis, {"daten": bad}).status_code == 422
    # Nur Metadaten ändern darf den vorhandenen Beleg behalten (Token hat nicht neu gemessen).
    if tabelle == "pois":
        r = token.patch(basis + "/VR-1", json={"version": 1, "daten": {"title": "Neu"}})
        assert r.status_code == 200 and r.json()["daten"]["erfassung"] == daten["erfassung"]
        version = 2
    else:
        version = 1
    feld = "points" if tabelle == "messungen" else "position"
    r = token.patch(basis + "/VR-1", json={"version": version, "daten": {feld: daten[feld]}})
    assert r.status_code == 200 and "erfassung" not in r.json()["daten"]
    conn = welt.conn()
    try:
        assert inhalte.geometrie_kanaele(conn, tabelle, "ost")["VR-1"] == "api"
        assert inhalte.geometrie_kanaele(conn, tabelle, "ost", "VR-1")["VR-1"] == "api"
    finally:
        conn.close()


@pytest.mark.parametrize(("tabelle", "daten", "feld", "punkte"), [
    ("messungen", MESSUNG, "points", [[0, 0, 0], [9, 0, 0]]),
    ("pois", POI, "position", [9, 0, 0]),
])
def test_beleg_allein_422_grundlage_unveraendert_und_git_export(
        welt: Welt, tabelle, daten, feld, punkte):  # noqa: F811 — Fixture
    basis = f"{BASIS}/{tabelle}"
    token = welt.token("bear", "schreiben")
    ohne = {k: v for k, v in daten.items() if k != "erfassung"}
    r = token.post(basis, json={"id": "VR-1", "daten": ohne})
    assert r.status_code == 201, r.text
    vorher = welt.c["bear"].get(basis).json()
    assert next(e for e in vorher[tabelle] if e["id"] == "VR-1")["grundlage"] == "angegeben"
    for zusatz in ({}, {feld: daten[feld]}):
        r = welt.c["bear"].patch(basis + "/VR-1", headers=csrf(),
            json={"version": 1, "daten": {"erfassung": daten["erfassung"], **zusatz}})
        assert r.status_code == 422, r.text
        assert f"geänderte {feld}" in r.text
        assert welt.c["bear"].get(basis).json() == vorher
    r = welt.c["bear"].patch(basis + "/VR-1", headers=csrf(),
        json={"version": 1, "daten": {**daten, feld: punkte}})
    assert r.status_code == 200 and r.json()["version"] == 2, r.text
    conn = welt.conn()
    try:
        assert inhalte.geometrie_kanaele(conn, tabelle, "ost", "VR-1") == {"VR-1": "web"}
        settings = dataclasses.replace(welt.client.app.state.settings, git_export=True)
        gitexport.exportieren(conn, settings)
        data = json.loads((settings.git_dir / "ost" / tabelle / "VR-1.json").read_text())
        assert data["erfassung"] == daten["erfassung"] and data[feld] == punkte
    finally:
        conn.close()


def test_token_und_vergleich_ohne_http(settings):
    """Derselbe Mutationskern wie die Routen, ohne ASGI-/Thread-Portal."""
    from scanview_server import db

    conn = db.connect(settings.db_path)
    db.migrate(conn)
    try:
        for tabelle, daten in (("messungen", MESSUNG), ("pois", POI)):
            with pytest.raises(Ungueltig, match="Token"):
                inhalte.anlegen(conn, tabelle, "synthetisch", "VR-token", daten,
                                nutzer_id=None, revision=1, kanal="api")
            inhalte.anlegen(conn, tabelle, "synthetisch", "VR-1", daten,
                            nutzer_id=None, revision=1)
            with pytest.raises(Ungueltig, match="Token"):
                inhalte.aendern(conn, tabelle, "synthetisch", "VR-1",
                                {"erfassung": daten["erfassung"]}, 1,
                                nutzer_id=None, kanal="api")
            feld = "points" if tabelle == "messungen" else "position"
            neu = [[0, 0, 0], [9, 0, 0]] if tabelle == "messungen" else [9, 0, 0]
            with pytest.raises(Ungueltig, match=f"geänderte {feld}"):
                inhalte.aendern(conn, tabelle, "synthetisch", "VR-1",
                                {"erfassung": {**daten["erfassung"], "massstab": 1}}, 1,
                                nutzer_id=None)
            inhalte.aendern(conn, tabelle, "synthetisch", "VR-1",
                            {**daten, feld: neu,
                             "erfassung": {**daten["erfassung"], "massstab": 1}}, 1,
                            nutzer_id=None)
            protokoll.ereignis(conn, kanal="api", nutzer_id=None, project_id="synthetisch",
                               art=f"{inhalte.ART[tabelle]}.geaendert", objekt_id="VR-1",
                               vorher=daten, nachher={**daten, "erfassung": {
                                   **daten["erfassung"], "massstab": 1}})
            assert inhalte.geometrie_kanaele(conn, tabelle, "synthetisch") == {"VR-1": "web"}
            assert inhalte.geometrie_kanaele(conn, tabelle, "synthetisch", "VR-1") \
                == {"VR-1": "web"}
        an = dataclasses.replace(settings, git_export=True)
        gitexport.exportieren(conn, an)
        for tabelle, daten in (("messungen", MESSUNG), ("pois", POI)):
            d = json.loads((an.git_dir / "synthetisch" / tabelle / "VR-1.json").read_text())
            assert d["erfassung"] == {**daten["erfassung"], "massstab": 1}
        # Per Token geänderte Punkte haben keinen alten VR-Beleg mehr.
        neu = inhalte.aendern(conn, "messungen", "synthetisch", "VR-1",
                             {"points": MESSUNG["points"]}, 2, nutzer_id=None, kanal="api")
        assert "erfassung" not in neu.daten
    finally:
        conn.close()


@pytest.mark.parametrize("massstab", [1, 100])
def test_physische_unsicherheitsgrenze(massstab):
    e = {**VR, "massstab": massstab, "zeigeunsicherheitM": [0.014 * massstab, 0.05 * massstab]}
    assert inhalte.messung_pruefen({**MESSUNG, "erfassung": e})["erfassung"] == e
    with pytest.raises(Ungueltig, match="Zeigeunsicherheit"):
        inhalte.messung_pruefen({**MESSUNG, "erfassung": {
            **e, "zeigeunsicherheitM": [0, 0.05001 * massstab]}})


@pytest.mark.parametrize(("tabelle", "daten", "feld"), [
    ("messungen", MESSUNG, "points"), ("pois", POI, "position"),
])
def test_belegwechsel_braucht_neue_koordinaten_im_mutationskern(settings, tabelle, daten, feld):
    from scanview_server import db

    conn = db.connect(settings.db_path)
    db.migrate(conn)
    ohne = {k: v for k, v in daten.items() if k != "erfassung"}
    ebene = genauigkeit.EbeneGenauigkeit(id="modell", titel="Modell", art="mesh",
                                         zeilen=(), hinweise=(), massstab_belegt=True)
    try:
        inhalte.anlegen(conn, tabelle, "synthetisch", "VR-1", ohne,
                        nutzer_id=None, revision=1, kanal="api")
        for zusatz in ({}, {feld: daten[feld]}):
            with pytest.raises(Ungueltig, match=f"geänderte {feld}"):
                inhalte.aendern(conn, tabelle, "synthetisch", "VR-1",
                                {"erfassung": daten["erfassung"], **zusatz}, 1, nutzer_id=None)
            alt = inhalte.liste(conn, tabelle, "synthetisch")[0]
            assert alt.version == 1 and alt.daten == ohne
            for eid in (None, "VR-1"):
                kanal = inhalte.geometrie_kanaele(conn, tabelle, "synthetisch", eid)["VR-1"]
                assert genauigkeit.grundlage(alt.daten, "mensch", (ebene,), kanal) == "angegeben"
        # Unveränderter Beleg im vollständigen Viewer-PATCH ist für Metadaten zulässig.
        neu = [[0, 0, 0], [9, 0, 0]] if tabelle == "messungen" else [9, 0, 0]
        e = inhalte.aendern(conn, tabelle, "synthetisch", "VR-1",
                            {**daten, feld: neu}, 1, nutzer_id=None)
        kopie = inhalte.aendern(conn, tabelle, "synthetisch", "VR-1",
                                e.daten, 2, nutzer_id=None)
        assert kopie.daten == e.daten
    finally:
        conn.close()
