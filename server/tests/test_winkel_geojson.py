"""Gemeinsame Rechenfälle mit Viewer und API-Export inklusive Rechte/Präzision."""

import csv
import io
import json
from pathlib import Path

import pytest
from conftest import csrf
from fastapi.testclient import TestClient
from nutzer import person
from pakete import lege_paket

from scanview_server import geojson, inhalte
from scanview_server.messarten import MIN_EDGE_M, winkel
from scanview_server.web import Ungueltig

FAELLE = json.loads(
    (Path(__file__).parents[2] / "web/tests/fixtures/winkel-geojson.json").read_text())
P = "/api/v1/projekte/probe"


@pytest.fixture
def paket(client: TestClient) -> TestClient:
    lege_paket(client.app.state.settings.data_dir, "probe")
    datei = client.app.state.settings.data_dir / "probe/project.json"
    m = json.loads(datei.read_text())
    m["frame"] = {"crs": {"wkt": "EPSG:25833", "verticalDatum": "dhhn2016"}}
    datei.write_text(json.dumps(m))
    client.app.state.katalog.laden()
    return client


@pytest.mark.parametrize("fall", FAELLE["winkel"], ids=lambda f: f["name"])
def test_winkel(fall):
    daten = inhalte.messung_pruefen({"kind": "angle", "points": fall["punkte"]})
    grad, neigungen = winkel(daten["points"])
    assert grad == pytest.approx(fall["grad"], abs=1e-10)
    assert neigungen == pytest.approx(fall["neigungen"], abs=1e-10)


@pytest.mark.parametrize("punkte", [[[1, 0, 0], [0, 0, 0], [1, 0, 0]], [], [[0, 0, 0], [1, 0, 0]],
    [[1, 0, 0], [0, 0, 0], [0, 1, 0], [1, 1, 0]],
    [[0, 0, 0], [0, 0, 0], [1, 0, 0]],
    [[1, 0, 0], [0, 0, 0], [0, MIN_EDGE_M / 2, 0]],
    [[float("nan"), 0, 0], [0, 0, 0], [0, 1, 0]],
    [[True, 0, 0], [0, 0, 0], [0, 1, 0]],
])
def test_winkel_ungueltig(punkte):
    with pytest.raises(Ungueltig):
        inhalte.messung_pruefen({"kind": "angle", "points": punkte})


@pytest.mark.parametrize("fall", FAELLE["crs"])
def test_epsg(fall):
    assert geojson.epsg_code(fall["wkt"]) == fall["epsg"]
    c = geojson.collection([], fall["wkt"], "dhhn2016")
    assert c["features"] == []
    assert c["properties"]["hoehensystem"] == "dhhn2016"
    if fall["epsg"]:
        assert c["crs"]["properties"]["name"] == f'urn:ogc:def:crs:EPSG::{fall["epsg"]}'
    else:
        assert "crs" not in c
        assert c["properties"]["crs_wkt"] == fall["wkt"]
        assert geojson.WKT_HINWEIS in c["properties"]["hinweise"]


def test_export_geometrien_und_winkel(paket):
    _, c = person(paket, "editor@example.test", grants={"probe": "bearbeiter"})
    punkte = [[370000.123456789, 5800000.987654321, 40.123456789],
              [370001.123456789, 5800000.987654321, 40.123456789],
              [370001.123456789, 5800001.987654321, 40.123456789]]
    poi = {"title": 'Tür „Süd“; A', "category": "Befund", "note": "Zeile\nzwei",
           "position": punkte[0], "station": None}
    assert c.post(f"{P}/pois", headers=csrf(), json={"id": "P1", "daten": poi}).status_code == 201
    for art in inhalte.PUNKTE:
        daten = {"kind": art, "points": punkte[:2] if art in ("distance", "height") else punkte}
        if art == "angle":
            daten["erfassung"] = {"art": "vr", "massstab": 1,
                                   "zeigeunsicherheitM": [0.001, 0.002, 0.003]}
        r = c.post(f"{P}/messungen", headers=csrf(), json={"id": art, "daten": daten})
        assert r.status_code == 201, r.text
    r = c.get(f"{P}/export.geojson")
    assert r.status_code == 200
    assert r.headers["content-type"] == "application/geo+json"
    assert ".geojson" in r.headers["content-disposition"]
    d = r.json()
    assert d["type"] == "FeatureCollection"
    assert d["crs"]["properties"]["name"] == "urn:ogc:def:crs:EPSG::25833"
    assert d["properties"]["hoehensystem"] == "dhhn2016"
    f = {f["id"]: f for f in d["features"]}
    assert len(f) == 6
    assert f["P1"]["geometry"] == {"type": "Point", "coordinates": punkte[0]}
    assert f["P1"]["properties"]["title"] == poi["title"]
    assert f["P1"]["properties"]["note"] == poi["note"]
    assert f["area"]["geometry"] == {"type": "Polygon", "coordinates": [[*punkte, punkte[0]]]}
    for art in ("distance", "polyline", "height", "angle"):
        assert f[art]["geometry"]["type"] == "LineString"
        assert f[art]["geometry"]["coordinates"] == (
            punkte[:2] if art in ("distance", "height") else punkte)
    a = f["angle"]["properties"]
    assert a["messwerte"]["winkel"] == {"wert": 90, "einheit": "°"}
    assert a["herkunft"] == "mensch" and a["pruefstand"] == "gueltig"
    assert a["grundlage"] == "angegeben"
    assert a["erfassung"]["zeigeunsicherheitM"] == [0.001, 0.002, 0.003]
    assert any("in VR gemessen" in h for h in a["hinweise"])
    j = c.get(f"{P}/export.json").json()
    a = next(m for m in j["messungen"] if m["kind"] == "angle")
    assert a["angleDeg"] == 90 and a["unit"] == "°"
    zeilen = list(csv.DictReader(io.StringIO(c.get(f"{P}/export.csv").text.lstrip("\ufeff")),
                                  delimiter=";"))
    a = next(z for z in zeilen if z["ID"] == "angle")
    assert a["Winkel [°]"] == "90,000" and a["Neigung 1 [°]"] == "0,000"
    assert a["Erfassung"] == "in VR gemessen"


def test_geojson_rechte_erlaubnis_und_leeres_projekt(paket):
    assert paket.get(f"{P}/export.geojson").status_code == 401
    _, bet = person(paket, "viewer@example.test", grants={"probe": "betrachter"})
    assert bet.get(f"{P}/export.geojson").status_code == 403
    _, bearb = person(paket, "editor@example.test", grants={"probe": "bearbeiter"})
    assert bearb.get(f"{P}/export.geojson").json()["features"] == []
    _, leitung = person(paket, "leitung@example.test", grants={"probe": "projektleitung"})
    r = leitung.patch(f"{P}/einstellungen", headers=csrf(), json={"exportBearbeiter": False})
    assert r.status_code == 200
    assert bearb.get(f"{P}/export.geojson").status_code == 403
    assert leitung.get(f"{P}/export.geojson").status_code == 200


@pytest.fixture
def direkt(settings):
    """Echte Route/DB/Sitzung ohne ASGI-Thread oder Socket (auch im Sandbox-Tor)."""
    from fastapi import Request

    from scanview_server import db, konten, projektverwaltung
    from scanview_server.web import COOKIE, create_app

    lege_paket(settings.data_dir, "probe")
    datei = settings.data_dir / "probe/project.json"
    m = json.loads(datei.read_text())
    m["frame"] = {"crs": {"wkt": "EPSG:25833", "verticalDatum": "dhhn2016"}}
    datei.write_text(json.dumps(m))
    app = create_app(settings)
    conn = db.connect(settings.db_path)
    anfragen, nutzer = {}, {}
    for rolle in ("bearbeiter", "betrachter", "projektleitung"):
        t = konten.einladung_anlegen(conn, email=f"{rolle}@example.test", name=rolle,
                                     grants={"probe": rolle})
        n = konten.einladung_einloesen(conn, t, lambda _c, _u: None)
        nutzer[rolle] = n.id
        token = konten.sitzung_anlegen(conn, n.id)
        anfragen[rolle] = Request({"type": "http", "app": app, "method": "GET",
                                  "path": f"{P}/export.geojson",
                                  "headers": [(b"cookie", f"{COOKIE}={token}".encode())]})
    anfragen["gast"] = Request({"type": "http", "app": app, "method": "GET",
                                "path": f"{P}/export.geojson", "headers": []})
    projektverwaltung.einrichten(conn, "probe", "bauprojekt", von=nutzer["projektleitung"])
    yield conn, anfragen, nutzer
    conn.close()
    app.state.rechenplaetze.beenden()


def test_geojson_route_direkt(direkt):
    from scanview_server import faden
    from scanview_server.routen_export import export_csv, export_geojson, export_json

    conn, anfragen, nutzer = direkt
    punkte = [[370000.123456789, 5800000.987654321, 40.123456789],
              [370001.123456789, 5800000.987654321, 40.123456789],
              [370001.123456789, 5800001.987654321, 40.123456789]]
    leer = json.loads(export_geojson("probe", anfragen["bearbeiter"], conn).body)
    assert leer["features"] == []
    for art in inhalte.PUNKTE:
        daten = {"kind": art, "points": punkte[:2] if art in ("distance", "height") else punkte}
        if art == "angle":
            daten["erfassung"] = {"art": "vr", "massstab": 1,
                                   "zeigeunsicherheitM": [0.001, 0.002, 0.003]}
        inhalte.anlegen(conn, "messungen", "probe", art, inhalte.messung_pruefen(daten),
                        nutzer_id=nutzer["bearbeiter"], revision=1)
    roh = inhalte.messung_pruefen({"kind": "angle", "points": punkte})
    offen = inhalte.anlegen(conn, "messungen", "probe", "offen", roh,
                            nutzer_id=nutzer["bearbeiter"], revision=1, kanal="api", ki=True)
    angenommen = inhalte.anlegen(conn, "messungen", "probe", "angenommen", roh,
                                  nutzer_id=nutzer["bearbeiter"], revision=1, kanal="api", ki=True)
    inhalte.annehmen(conn, "messungen", "probe", angenommen.id, angenommen.version,
                     nutzer_id=nutzer["projektleitung"], kanal="web", token_name=None)
    poi = inhalte.poi_pruefen({"title": 'Tür „Süd“; A', "note": "Zeile\nzwei",
                               "position": punkte[0]})
    inhalte.anlegen(conn, "pois", "probe", "P1", poi,
                    nutzer_id=nutzer["bearbeiter"], revision=1)
    for intern in (False, True):
        faden.einfuegen(conn, "probe", "P1", art="kommentar", text="intern" if intern else "offen",
                        wert=None, intern=intern, nutzer=nutzer["projektleitung"],
                        kanal="web", token_name=None, now=1)
    r = export_geojson("probe", anfragen["bearbeiter"], conn)
    assert r.media_type == "application/geo+json"
    assert ".geojson" in r.headers["content-disposition"]
    d = json.loads(r.body)
    assert d["type"] == "FeatureCollection"
    assert d["crs"]["properties"]["name"] == "urn:ogc:def:crs:EPSG::25833"
    assert d["properties"]["hoehensystem"] == "dhhn2016"
    from scanview_server.api_modelle import GeojsonSammlung

    GeojsonSammlung.model_validate(d)
    features = {f["id"]: f for f in d["features"]}
    assert offen.id not in features and len(features) == 7
    assert features[angenommen.id]["properties"]["herkunft"] == "ki"
    assert features[angenommen.id]["properties"]["pruefstand"] == "gueltig"
    assert features["P1"]["geometry"] == {"type": "Point", "coordinates": punkte[0]}
    assert features["P1"]["properties"]["title"] == poi["title"]
    assert features["P1"]["properties"]["note"] == poi["note"]
    assert features["area"]["geometry"] == {
        "type": "Polygon", "coordinates": [[*punkte, punkte[0]]]}
    for art in ("distance", "polyline", "height", "angle"):
        assert features[art]["geometry"] == {"type": "LineString", "coordinates": (
            punkte[:2] if art in ("distance", "height") else punkte)}
    a = features["angle"]["properties"]
    assert a["messwerte"]["winkel"] == {"wert": 90, "einheit": "°"}
    assert a["erfassung"]["zeigeunsicherheitM"] == [0.001, 0.002, 0.003]
    assert any("in VR gemessen" in h for h in a["hinweise"])
    normal = json.loads(export_json("probe", anfragen["bearbeiter"], conn).body)
    winkel_json = next(m for m in normal["messungen"] if m["id"] == "angle")
    assert winkel_json["angleDeg"] == 90 and winkel_json["unit"] == "°"
    assert winkel_json["inclinationsDeg"] == [0, 0]
    for k in ("status", "zustaendig", "frist", "faden"):
        assert features["P1"]["properties"][k] == normal["pois"][0][k]
    assert [e["text"] for e in features["P1"]["properties"]["faden"]] == ["offen"]
    csv_text = bytes(export_csv("probe", anfragen["bearbeiter"], conn).body).decode()
    zeilen = list(csv.DictReader(io.StringIO(csv_text.lstrip("\ufeff")), delimiter=";"))
    a = next(z for z in zeilen if z["ID"] == "angle")
    assert a["Winkel [°]"] == "90,000" and a["Neigung 1 [°]"] == "0,000"
    assert a["Erfassung"] == "in VR gemessen"
    assert conn.execute("SELECT 1 FROM lesezugriffe WHERE art='export' AND objekt='geojson'"
                        " AND project_id='probe'").fetchone()


def test_geojson_rechte_direkt(direkt):
    from starlette.exceptions import HTTPException

    from scanview_server.routen_export import export_geojson

    conn, anfragen, _ = direkt
    for rolle, code in (("gast", 401), ("betrachter", 403)):
        with pytest.raises(HTTPException) as e:
            export_geojson("probe", anfragen[rolle], conn)
        assert e.value.status_code == code
    conn.execute("UPDATE projekte SET export_bearbeiter=0 WHERE project_id='probe'")
    with pytest.raises(HTTPException) as e:
        export_geojson("probe", anfragen["bearbeiter"], conn)
    assert e.value.status_code == 403
    assert export_geojson("probe", anfragen["projektleitung"], conn).status_code == 200


def test_winkel_gitexport_direkt(direkt):
    from dataclasses import replace

    from scanview_server import gitexport

    conn, anfragen, nutzer = direkt
    daten = inhalte.messung_pruefen({"kind": "angle", "points": [[1, 0, 0], [0, 0, 0], [0, 1, 0]]})
    e = inhalte.anlegen(conn, "messungen", "probe", "M1", daten,
                        nutzer_id=nutzer["bearbeiter"], revision=1, kanal="api", ki=True)
    settings = replace(anfragen["bearbeiter"].app.state.settings, git_export=True)
    datei = settings.git_dir / "probe/messungen/M1.json"
    gitexport.exportieren(conn, settings)
    assert not datei.exists()
    inhalte.annehmen(conn, "messungen", "probe", e.id, e.version,
                     nutzer_id=nutzer["projektleitung"], kanal="web", token_name=None)
    gitexport.exportieren(conn, settings)
    assert json.loads(datei.read_text()) == daten



def test_winkel_hinweis_paritaet_und_erfassung():
    from scanview_server import genauigkeit

    ebenen = genauigkeit.ebenen([{"id": "mesh", "title": "Modell", "kind": "mesh",
        "provenance": {"scaleVerified": False, "interpolated": True, "scaleSource": "Längenmaß"}}])
    sources = [{"source": "mesh", "layerId": "mesh"}] * 3
    e = FAELLE["hinweise"]["erfassung"]
    assert genauigkeit.mess_hinweise(sources, {g.id: g.hinweise for g in ebenen}, e) == (
        FAELLE["hinweise"]["erwartet"])
    daten = {"kind": "angle", "points": [[1, 0, 0], [0, 0, 0], [0, 1, 0]],
             "pointSources": sources, "erfassung": e}
    assert inhalte.messung_pruefen(daten) == daten
    for patch in ({"pointSources": sources[:2]},
                  {"erfassung": {**e, "zeigeunsicherheitM": [0, 0]}}):
        with pytest.raises(Ungueltig):
            inhalte.messung_pruefen({**daten, **patch})


@pytest.mark.parametrize("kind", ["distance", "angle"])
def test_extremkoordinaten_http_422(paket, kind):
    _, c = person(paket, "editor@example.test", grants={"probe": "bearbeiter"})
    punkte = [[-1e308, 0, 0], [1e308, 0, 0], [0, 1, 0]]
    r = c.post(f"{P}/messungen", headers=csrf(), json={
        "id": "extrem", "daten": {"kind": kind, "points": punkte[:2 if kind == "distance" else 3]}})
    assert r.status_code == 422
    assert "100.000.000" in r.json()["fehler"]


@pytest.mark.parametrize("kind", ["distance", "angle"])
def test_extremkoordinaten_route_422_direkt(direkt, kind):
    from scanview_server.routen_inhalte import NeuIn, router

    conn, anfragen, _ = direkt
    request = anfragen["bearbeiter"]
    route = next(r for r in router.routes if r.operation_id == "messungen_anlegen")
    punkte = [[-1e308, 0, 0], [1e308, 0, 0], [0, 1, 0]]
    with pytest.raises(Ungueltig) as e:
        route.endpoint("probe", NeuIn(id="extrem", daten={
            "kind": kind, "points": punkte[:2 if kind == "distance" else 3]}), request, conn)
    # Der registrierte Handler enthält kein await; direkt ausführen, ohne Eventloop-Sockets.
    handler = request.app.exception_handlers[Ungueltig](request, e.value)
    with pytest.raises(StopIteration) as fertig:
        handler.send(None)
    assert fertig.value.value.status_code == 422
    assert inhalte.liste(conn, "messungen", "probe") == []


@pytest.mark.parametrize("wert", [1e8, -1e8, 4500000, 5800000, 33500000])
def test_koordinatengrenze_gueltig(wert):
    assert inhalte.poi_pruefen({"title": "Grenze", "position": [wert, 0, 0]})[
        "position"] == [wert, 0, 0]
    assert inhalte.messung_pruefen({"kind": "distance", "points": [[0, 0, 0], [wert, 0, 0]]})


@pytest.mark.parametrize("wert", [1e8 + 0.01, -1e8 - 0.01, 1e308, -1e308])
def test_koordinatengrenze_ungueltig(wert):
    with pytest.raises(Ungueltig, match=r"100\.000\.000"):
        inhalte.poi_pruefen({"title": "Grenze", "position": [wert, 0, 0]})
    for kind in ("distance", "angle"):
        points = [[wert, 0, 0], [0, 0, 0], [0, 1, 0]][:2 if kind == "distance" else 3]
        with pytest.raises(Ungueltig, match=r"100\.000\.000"):
            inhalte.messung_pruefen({"kind": kind, "points": points})


def test_abgeleitete_werte_muessen_endlich_sein(monkeypatch):
    from scanview_server import messarten

    monkeypatch.setattr(messarten.math, "dist", lambda *_: float("inf"))
    with pytest.raises(Ungueltig, match="endlich"):
        inhalte.messung_pruefen({"kind": "distance", "points": [[0, 0, 0], [1, 0, 0]]})
    monkeypatch.setattr(messarten.math, "hypot", lambda *_: float("inf"))
    with pytest.raises(Ungueltig, match="endlich"):
        inhalte.messung_pruefen({"kind": "angle", "points": [[1, 0, 0], [0, 0, 0], [0, 1, 0]]})


def test_altdaten_export_bleibt_200_direkt(direkt):
    from scanview_server.routen_export import export_geojson, export_json

    conn, anfragen, nutzer = direkt
    for art in inhalte.PUNKTE:
        punkte = [[1, 0, 0], [0, 0, 0], [0, 1, 0]][:2 if art in ("distance", "height") else 3]
        daten = inhalte.messung_pruefen({"kind": art, "points": punkte})
        inhalte.anlegen(conn, "messungen", "probe", art, daten,
                       nutzer_id=nutzer["bearbeiter"], revision=1)
        alt = {"kind": art, "points": [[-1e308, 0, 0], [1e308, 0, 0], [0, 1, 0]][:len(punkte)]}
        conn.execute("UPDATE messungen SET daten=? WHERE project_id='probe' AND id=?",
                     (json.dumps(alt), art))
    daten = {"kind": "distance", "points": [[0, 0, 0], [3, 4, 0]]}
    inhalte.anlegen(conn, "messungen", "probe", "gut", daten,
                   nutzer_id=nutzer["bearbeiter"], revision=1)
    r = export_geojson("probe", anfragen["bearbeiter"], conn)
    assert r.status_code == 200
    d = json.loads(r.body)
    assert len(d["features"]) == 6
    for f in d["features"]:
        p = f["properties"]
        if f["id"] == "gut":
            assert p["messwerte"]["laenge"]["wert"] == 5
            assert geojson.MESSWERT_HINWEIS not in p["hinweise"]
        else:
            assert p["messwerte"] and all(v["wert"] is None for v in p["messwerte"].values())
            assert geojson.MESSWERT_HINWEIS in p["hinweise"]
        if f["id"] == "angle":
            assert p["angleDeg"] is None and p["inclinationsDeg"] == [None, None]
    assert export_json("probe", anfragen["bearbeiter"], conn).status_code == 200


def test_geojson_property_paritaet_direkt(direkt):
    from scanview_server.routen_export import export_geojson

    conn, anfragen, nutzer = direkt
    faelle = json.loads((Path(__file__).parents[2] /
                        "web/tests/fixtures/geojson-paritaet.json").read_text())
    # Ohne Befund-Fäden entspricht der gespeicherte Inhalt dem lokalen Speicher.
    conn.execute("UPDATE projekte SET befund_faeden=0 WHERE project_id='probe'")
    for fall in faelle:
        roh = dict(fall["daten"])
        eid = roh.pop("id")
        tabelle = "messungen" if "kind" in roh else "pois"
        inhalte.anlegen(conn, tabelle, "probe", eid, inhalte.pruefen(tabelle, roh),
                       nutzer_id=nutzer["bearbeiter"], revision=1)
    r = export_geojson("probe", anfragen["bearbeiter"], conn)
    assert r.status_code == 200
    features = {f["id"]: f for f in json.loads(r.body)["features"]}
    for fall in faelle:
        assert features[fall["daten"]["id"]] == fall["feature"]


@pytest.mark.parametrize("feld", ["areaM2", "planarityM"])
def test_altdaten_nichtendliche_flaechenwerte_direkt(direkt, feld):
    from scanview_server.routen_export import export_geojson

    conn, anfragen, nutzer = direkt
    daten = {"kind": "area", "points": [[0, 0, 0], [1, 0, 0], [0, 1, 0]],
             "areaM2": 0.5, "planarityM": 0}
    inhalte.anlegen(conn, "messungen", "probe", "flaeche", inhalte.messung_pruefen(daten),
                   nutzer_id=nutzer["bearbeiter"], revision=1)
    daten[feld] = float("inf")
    conn.execute("UPDATE messungen SET daten=? WHERE project_id='probe' AND id='flaeche'",
                 (json.dumps(daten),))
    r = export_geojson("probe", anfragen["bearbeiter"], conn)
    assert r.status_code == 200
    p = json.loads(r.body)["features"][0]["properties"]
    assert p[feld] is None
    assert geojson.MESSWERT_HINWEIS in p["hinweise"]
    assert all(v["wert"] is None for v in p["messwerte"].values())
