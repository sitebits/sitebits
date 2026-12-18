"""Nur-Lese-Links (F28): Anlegen nur Projektleitung, Gast sieht nur Wolke, Meshes und Gaussian Splat
seines Projekts, Widerruf/Ablauf/Schalter wirken sofort, Link-Passwort mit Sperre (ADR 0016)."""

from __future__ import annotations

import json
import logging
import os
import struct
from pathlib import Path
from typing import cast

import pytest
from conftest import ORIGIN, csrf
from fastapi import FastAPI
from fastapi.testclient import TestClient
from projektwelt import OST, Konto, ereignisse, projektwelt, verbindung  # noqa: F401
from test_authz import mit_paketen  # noqa: F401
from test_db import _bis

from scanview_server import db, teilen

TEILEN = f"{OST}/teilen"


def _glb(daten: dict[str, object]) -> bytes:
    j = json.dumps(daten).encode()
    j += b" " * ((4 - len(j) % 4) % 4)
    return b"glTF" + struct.pack("<II", 2, 20 + len(j)) + struct.pack("<I4s", len(j), b"JSON") + j


def _paket_ausbauen(c: TestClient, pid: str = "ost", *, mesh_uri: str = "model.bin") -> Path:
    """Ergänzt das Testpaket um Mesh (glb mit externem Buffer), Fotos und Panoramen."""
    d = Path(c.app.state.settings.data_dir) / pid  # type: ignore[attr-defined]
    (d / "layers/mesh").mkdir(parents=True)
    (d / "layers/mesh/model.glb").write_bytes(_glb({"buffers": [{"uri": mesh_uri,
                                                                  "byteLength": 4}]}))
    (d / "layers/mesh/model.bin").write_bytes(b"\0" * 4)
    (d / "layers/mesh/preview.glb").write_bytes(_glb({"buffers": [{"byteLength": 4}]}))
    (d / "fotos/F0001").mkdir(parents=True)
    (d / "fotos/F0001/512.jpg").write_bytes(b"\xff\xd8")
    (d / "images.json").write_text("{}")
    (d / "stations.json").write_text("{}")
    (d / "panos/S001").mkdir(parents=True)
    (d / "panos/S001/0.jpg").write_bytes(b"\xff\xd8")
    m = json.loads((d / "project.json").read_text())
    m["layers"] += [
        {"id": "mesh", "kind": "mesh", "format": "gltf", "title": "Mesh",
         "url": "layers/mesh/model.glb", "previewUrl": "layers/mesh/preview.glb",
         "triangleCount": 1, "boundsWorld": [[0, 0, 0], [1, 1, 1]], "positionStepM": 0.001},
        {"id": "fotos", "kind": "images", "title": "Fotos", "url": "images.json", "count": 1},
    ]
    m["conversion"] = {"geheim": "interne Werkzeugpfade"}
    (d / "project.json").write_text(json.dumps(m))
    st = (d / "project.json").stat()
    os.utime(d / "project.json", ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000_000))
    return d


def _erlauben(leitung: Konto, an: bool = True) -> None:
    r = leitung.schreibe("PATCH", f"{OST}/einstellungen", {"nurLeseLinks": an})
    assert r.status_code == 200, r.text
    assert r.json()["einstellungen"]["nurLeseLinks"] is an


def _anlegen(leitung: Konto, **koerper: object) -> tuple[dict[str, object], str]:
    r = leitung.schreibe("POST", TEILEN, {"name": "Gast Ost", **koerper})
    assert r.status_code == 201, r.text
    return r.json()["link"], r.json()["token"]


def _gast(c: TestClient) -> TestClient:
    return TestClient(c.app, base_url=ORIGIN)


def _austausch(g: TestClient, token: str, passwort: str | None = None) -> int:
    koerper: dict[str, str] = {"token": token}
    if passwort is not None:
        koerper["passwort"] = passwort
    return g.post("/auth/teilen", json=koerper, headers=csrf()).status_code


def _authz(c: TestClient, uri: str, **kopf: str) -> int:
    return c.get("/api/authz", headers={"X-Forwarded-Uri": uri, "X-Forwarded-Method": "GET",
                                        **kopf}).status_code


@pytest.fixture
def welt(projektwelt: dict[str, Konto]) -> dict[str, Konto]:  # noqa: F811
    _paket_ausbauen(projektwelt["leitung"].c)
    return projektwelt


def test_schalter_standard_aus_und_anlegen_dann_403(welt: dict[str, Konto]) -> None:
    r = welt["leitung"].schreibe("POST", TEILEN, {"name": "x"})
    assert r.status_code == 403 and r.json()["fehler"] == teilen.AUSGESCHALTET
    assert welt["leitung"].get(TEILEN).json() == {"erlaubt": False, "links": []}


@pytest.mark.parametrize("wer,status", [("bearbeiter", 403), ("betrachter", 403),
                                        ("rueckmelder", 403), ("leitung_kirche", 404)])
def test_nur_projektleitung_verwaltet(welt: dict[str, Konto], wer: str, status: int) -> None:
    _erlauben(welt["leitung"])
    assert welt[wer].schreibe("POST", TEILEN, {"name": "x"}).status_code == status
    assert welt[wer].get(TEILEN).status_code == status


def test_admin_darf_anlegen(welt: dict[str, Konto]) -> None:
    _erlauben(welt["leitung"])
    assert welt["admin"].schreibe("POST", TEILEN, {"name": "x"}).status_code == 201


def test_anlegen_braucht_frische_sitzung(welt: dict[str, Konto]) -> None:
    _erlauben(welt["leitung"])
    conn = verbindung(welt["leitung"].c)
    conn.execute("UPDATE sessions SET created_at = created_at - 3600")
    conn.close()
    r = welt["leitung"].schreibe("POST", TEILEN, {"name": "x"})
    assert r.status_code == 403 and "neu anmelden" in r.json()["fehler"]


@pytest.mark.parametrize("koerper", [{"name": ""}, {"name": "x", "tage": 0},
                                     {"name": "x", "tage": 91}, {"name": "x", "passwort": "abc"},
                                     {"name": "x", "passwort": " abcd"}, {"name": "x", "frei": 1}])
def test_ungueltige_eingaben_422(welt: dict[str, Konto], koerper: dict[str, object]) -> None:
    _erlauben(welt["leitung"])
    assert welt["leitung"].schreibe("POST", TEILEN, koerper).status_code == 422


def test_gast_sieht_nur_wolke_und_mesh(welt: dict[str, Konto]) -> None:
    _erlauben(welt["leitung"])
    link, token = _anlegen(welt["leitung"], tage=7)
    assert "token" not in link and link["passwort"] is False
    g = _gast(welt["leitung"].c)
    r = g.post("/auth/teilen", json={"token": token}, headers=csrf())
    assert r.status_code == 200 and r.json() == {"projekt": "ost"}
    kopf = r.headers["set-cookie"]
    assert kopf.startswith(f"{teilen.GAST_COOKIE}=") and "HttpOnly" in kopf and "Secure" in kopf
    s = g.get("/api/sitzung").json()
    assert s["nutzer"] is None and s["gast"]["projekt"] == "ost" and s["gast"]["name"] == "Gast Ost"
    for pfad in ("cloud.copc.laz", "topview.png", "layers/mesh/model.glb",
                 "layers/mesh/preview.glb", "layers/mesh/model.bin"):
        assert _authz(g, f"/data/ost/{pfad}") == 200, pfad
    assert _authz(g, "/data/ost/cloud.copc.laz", Range="bytes=0-99") == 200
    for pfad in ("project.json", "stations.json", "images.json", "fotos/F0001/512.jpg",
                 "panos/S001/0.jpg", "layers/mesh/model.glb.bak", "Cloud.copc.laz",
                 "layers/mesh/../mesh/model.glb", "layers/%2e%2e/cloud.copc.laz",
                 "layers%2fmesh/model.glb"):
        assert _authz(g, f"/data/ost/{pfad}") == 404, pfad
    assert _authz(g, "/data/kirche/cloud.copc.laz") == 404  # anderes Projekt, gleiches Cookie
    assert _authz(g, "/data/ost/cloud.copc.laz", Range="bytes=0-9,20-29") == 404
    assert g.get("/api/authz", headers={"X-Forwarded-Uri": "/data/ost/cloud.copc.laz",
                                        "X-Forwarded-Method": "POST"}).status_code == 404
    # Kein Weg in die Projekt-API: der Gast ist keine Rolle.
    for pfad in ("/api/v1/projekte", f"{OST}", f"{OST}/pois", f"{OST}/messungen",
                 f"{OST}/befunde", "/api/v1/sitzung", "/api/projekte", TEILEN,
                 f"{OST}/dokumente", f"{OST}/dokumente/{'0' * 32}"):
        assert g.get(pfad).status_code == 401, pfad
    # Dokumentablage (experimentell): auch schreibend kein Weg für Gäste.
    assert g.post(f"{OST}/dokumente", content=b"%PDF-1.7\n", headers={
        **csrf(), "Content-Type": "application/pdf"}).status_code == 401


def test_gast_manifest_bereinigt(welt: dict[str, Konto]) -> None:
    _erlauben(welt["leitung"])
    _, token = _anlegen(welt["leitung"])
    g = _gast(welt["leitung"].c)
    assert g.get("/api/teilen/manifest").status_code == 401
    assert _austausch(g, token) == 200
    r = g.get("/api/teilen/manifest")
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    m = r.json()
    assert [x["kind"] for x in m["layers"]] == ["pointcloud", "mesh"]
    assert "conversion" not in m and m["topview"]["url"] == "topview.png"
    assert m["projectId"] == "ost" and m["schemaVersion"] == 2


@pytest.mark.parametrize("art", ["datei", "fehlt", "symlink", "verzeichnis"])
def test_gast_sofortbild_nur_feste_datei(welt: dict[str, Konto], art: str) -> None:
    """Der Gast erhält nur die optionale Paketvorschau, keine freie Bild-/Pfadfreigabe."""
    leitung = welt["leitung"]
    d = Path(cast(FastAPI, leitung.c.app).state.settings.data_dir) / "ost"
    bild = d / "vorschau.webp"
    if art == "datei":
        bild.write_bytes(b"synthetische Vorschau")
    elif art == "symlink":
        bild.symlink_to(d / "topview.png")
    elif art == "verzeichnis":
        bild.mkdir()
    (d / "privat.webp").write_bytes(b"synthetisches privates Bild")
    (d / "vorschau.webp.bak").write_bytes(b"synthetische Sicherung")
    _erlauben(leitung)
    _, token = _anlegen(leitung)
    g = _gast(leitung.c)
    assert _authz(g, "/data/ost/vorschau.webp") == 401
    assert _austausch(g, token) == 200
    assert _authz(g, "/data/ost/vorschau.webp") == (200 if art == "datei" else 404)
    for pfad in ("privat.webp", "vorschau.webp.bak", "Vorschau.webp", "project.json"):
        assert _authz(g, f"/data/ost/{pfad}") == 404
    assert _authz(g, "/data/anderes/vorschau.webp") == 404


def test_konto_vorschau_braucht_projektrolle(welt: dict[str, Konto]) -> None:
    leitung = welt["leitung"]
    d = Path(cast(FastAPI, leitung.c.app).state.settings.data_dir) / "ost"
    (d / "vorschau.webp").write_bytes(b"synthetische Vorschau")
    assert _authz(leitung.c, "/data/ost/vorschau.webp") == 200
    assert _authz(welt["betrachter"].c, "/data/ost/vorschau.webp") == 200
    assert _authz(welt["leitung_kirche"].c, "/data/ost/vorschau.webp") == 404
    assert _authz(_gast(leitung.c), "/data/ost/vorschau.webp") == 401


def test_gast_ansichten2d_nie(welt: dict[str, Konto]) -> None:
    """2D-Ansichten (Orthofotos, Pläne) gehen nie an Gäste: weder Deskriptor noch Kacheln, und
    der Hinweis `views2d` aus project.json fehlt im Gast-Manifest (fail closed, NT-FREIGABE)."""
    d = Path(welt["leitung"].c.app.state.settings.data_dir) / "ost"  # type: ignore[attr-defined]
    (d / "ansichten2d/eg/0/0").mkdir(parents=True)
    (d / "ansichten2d/eg/0/0/0.webp").write_bytes(b"RIFF")
    (d / "orthofotos/luft/0/0").mkdir(parents=True)
    (d / "orthofotos/luft/0/0/0.webp").write_bytes(b"RIFF")
    (d / "ansichten2d.json").write_text('{"formatVersion": 1, "views": []}')
    m = json.loads((d / "project.json").read_text())
    m["views2d"] = {"url": "ansichten2d.json", "count": 1}
    (d / "project.json").write_text(json.dumps(m))
    st = (d / "project.json").stat()
    os.utime(d / "project.json", ns=(st.st_atime_ns, st.st_mtime_ns + 2_000_000_000))
    _erlauben(welt["leitung"])
    _, token = _anlegen(welt["leitung"])
    g = _gast(welt["leitung"].c)
    assert _austausch(g, token) == 200
    assert _authz(g, "/data/ost/cloud.copc.laz") == 200  # Gegenprobe: Gast ist gültig
    for pfad in ("ansichten2d.json", "ansichten2d/eg/0/0/0.webp", "orthofotos/luft/0/0/0.webp"):
        assert _authz(g, f"/data/ost/{pfad}") == 404, pfad
    gm = g.get("/api/teilen/manifest").json()
    assert "views2d" not in gm and "ansichten2d" not in json.dumps(gm)
    gp = teilen.gast_paket(d)
    assert gp is not None and not any(p.startswith(("ansichten2d", "orthofotos"))
                                      for p in gp.dateien)


@pytest.mark.parametrize(("ebenen", "erwartet"), [
    (["punkte", "mesh"], ["punkte", "mesh"]),                 # nur erlaubte Ebenen: unverändert
    (["standpunkte", "punkte", "splat", "fotos"], ["punkte"]),  # gefiltert/unbekannt fällt weg
    (["standpunkte", "splat", "fotos"], None),                  # nichts übrig: Schlüssel weg
    ([], []),                                                   # schon leer („alles aus“): bleibt
])
def test_gast_startansicht_ebenen_gekuerzt(
    welt: dict[str, Konto], ebenen: list[str], erwartet: list[str] | None,
) -> None:
    """initialView.layers darf nur Ebenen nennen, die der Gast bekommt; sonst lehnt der Viewer das
    Manifest ab. Gekürzt wird eine Kopie, project.json bleibt bytegleich."""
    d = Path(cast(FastAPI, welt["leitung"].c.app).state.settings.data_dir) / "ost"
    m = json.loads((d / "project.json").read_text())
    m["layers"].append({"id": "splat", "kind": "splats", "format": "spz", "title": "Splat",
                        "url": "layers/splat/a.spz"})
    m["initialView"] = {"target": [1, 2, 3], "distance": 10, "position": [4, 5, 6],
                        "layers": ebenen}
    (d / "project.json").write_text(json.dumps(m))
    st = (d / "project.json").stat()
    os.utime(d / "project.json", ns=(st.st_atime_ns, st.st_mtime_ns + 2_000_000_000))
    vorher = (d / "project.json").read_bytes()
    _erlauben(welt["leitung"])
    _, token = _anlegen(welt["leitung"])
    g = _gast(welt["leitung"].c)
    assert _austausch(g, token) == 200
    iv = g.get("/api/teilen/manifest").json()["initialView"]
    rest = {"target": [1, 2, 3], "distance": 10, "position": [4, 5, 6]}
    assert iv == (rest if erwartet is None else {**rest, "layers": erwartet})
    assert (d / "project.json").read_bytes() == vorher
    assert json.loads(vorher)["initialView"]["layers"] == ebenen


def _mobilstufe_eintragen(c: TestClient, *, datei: bool) -> None:
    d = Path(c.app.state.settings.data_dir) / "ost"  # type: ignore[attr-defined]
    if datei:
        (d / "layers/mesh/mobile.glb").write_bytes(_glb({"buffers": [{"byteLength": 4}]}))
    m = json.loads((d / "project.json").read_text())
    mesh = next(x for x in m["layers"] if x["kind"] == "mesh")
    mesh |= {"mobileUrl": "layers/mesh/mobile.glb", "mobileSizeBytes": 40,
             "mobileTriangleCount": 1}
    (d / "project.json").write_text(json.dumps(m))
    st = (d / "project.json").stat()
    os.utime(d / "project.json", ns=(st.st_atime_ns, st.st_mtime_ns + 2_000_000_000))


@pytest.mark.parametrize("datei", [True, False])
def test_gast_mobilstufe_optional(welt: dict[str, Konto], datei: bool) -> None:
    """Mobilstufe ist für Gäste erreichbar; fehlt die Datei, bleibt das Mesh ohne sie sichtbar."""
    _mobilstufe_eintragen(welt["leitung"].c, datei=datei)
    _erlauben(welt["leitung"])
    _, token = _anlegen(welt["leitung"])
    g = _gast(welt["leitung"].c)
    assert _austausch(g, token) == 200
    mesh = next(x for x in g.get("/api/teilen/manifest").json()["layers"] if x["kind"] == "mesh")
    assert ("mobileUrl" in mesh) is datei and ("mobileSizeBytes" in mesh) is datei
    assert _authz(g, "/data/ost/layers/mesh/mobile.glb") == (200 if datei else 404)
    assert _authz(g, "/data/ost/layers/mesh/model.glb") == 200


def test_widerruf_wirkt_sofort(welt: dict[str, Konto]) -> None:
    _erlauben(welt["leitung"])
    link, token = _anlegen(welt["leitung"])
    g = _gast(welt["leitung"].c)
    assert _austausch(g, token) == 200
    assert _authz(g, "/data/ost/cloud.copc.laz") == 200
    r = welt["leitung"].schreibe("DELETE", f"{TEILEN}/{link['id']}")
    assert r.status_code == 200 and r.json()["link"]["widerrufen"] is not None
    assert _authz(g, "/data/ost/cloud.copc.laz") == 401
    assert g.get("/api/sitzung").status_code == 401
    assert g.get("/api/teilen/manifest").status_code == 401
    assert _austausch(_gast(welt["leitung"].c), token) == 404
    # Zweiter Widerruf ändert nichts, fremder/unbekannter Link 404.
    assert welt["leitung"].schreibe("DELETE", f"{TEILEN}/{link['id']}").status_code == 200
    assert welt["leitung"].schreibe("DELETE", f"{TEILEN}/9999").status_code == 404
    arten = [e["art"] for e in ereignisse(welt["leitung"].c, "teilen.")]
    assert arten == ["teilen.angelegt", "teilen.widerrufen"]


def test_ablauf_und_schalter_aus_wirken_sofort(welt: dict[str, Konto]) -> None:
    _erlauben(welt["leitung"])
    link, token = _anlegen(welt["leitung"])
    g = _gast(welt["leitung"].c)
    assert _austausch(g, token) == 200
    _erlauben(welt["leitung"], False)
    assert _authz(g, "/data/ost/cloud.copc.laz") == 401
    assert _austausch(_gast(welt["leitung"].c), token) == 404
    _erlauben(welt["leitung"], True)
    assert _authz(g, "/data/ost/cloud.copc.laz") == 200
    conn = verbindung(welt["leitung"].c)
    conn.execute("UPDATE teilen_links SET erstellt_am = erstellt_am - 100,"
                 " ablauf = erstellt_am - 99 WHERE id=?", (link["id"],))
    conn.close()
    assert _authz(g, "/data/ost/cloud.copc.laz") == 401
    assert _austausch(_gast(welt["leitung"].c), token) == 404


def test_passwort(welt: dict[str, Konto]) -> None:
    _erlauben(welt["leitung"])
    link, token = _anlegen(welt["leitung"], passwort="hof1")
    assert link["passwort"] is True
    g = _gast(welt["leitung"].c)
    r = g.post("/auth/teilen", json={"token": token}, headers=csrf())
    assert r.status_code == 401 and r.json()["passwort"] is True
    assert teilen.GAST_COOKIE not in g.cookies
    assert _austausch(g, token, "falsch") == 401
    assert _austausch(g, token, "hof1") == 200
    assert _authz(g, "/data/ost/cloud.copc.laz") == 200


def test_passwort_sperre_nach_fuenf_fehlversuchen(welt: dict[str, Konto]) -> None:
    _erlauben(welt["leitung"])
    _, token = _anlegen(welt["leitung"], passwort="hof1")
    g = _gast(welt["leitung"].c)
    assert [_austausch(g, token, f"nein{i}") for i in range(5)] == [401] * 5
    assert _austausch(g, token, "hof1") == 429


def test_austausch_braucht_csrf_und_gueltiges_token(welt: dict[str, Konto]) -> None:
    _erlauben(welt["leitung"])
    _, token = _anlegen(welt["leitung"])
    g = _gast(welt["leitung"].c)
    assert g.post("/auth/teilen", json={"token": token}).status_code == 403
    for falsch in ("x", token[:-1] + ("A" if token[-1] != "A" else "B"), token + "A", "ä" * 43):
        assert _austausch(g, falsch) == 404


def test_angemeldet_ohne_rolle_oeffnet_link(welt: dict[str, Konto]) -> None:
    _erlauben(welt["leitung"])
    _, token = _anlegen(welt["leitung"])
    k = welt["leitung_kirche"].c  # Konto auf der Instanz, aber keine Rolle in „ost“
    assert _austausch(k, token) == 200
    assert _authz(k, "/data/ost/cloud.copc.laz") == 200
    assert _authz(k, "/data/ost/stations.json") == 404
    s = k.get("/api/sitzung").json()
    assert s["nutzer"]["name"] == "Kai Kirche" and s["gast"]["projekt"] == "ost"
    # Die eigene Rolle bleibt unberührt.
    assert _authz(k, "/data/kirche/stations.json") == 200


def test_liste_ohne_geheimnisse(welt: dict[str, Konto]) -> None:
    _erlauben(welt["leitung"])
    _, token = _anlegen(welt["leitung"], passwort="hof1")
    text = welt["leitung"].get(TEILEN).text
    assert token not in text and "argon2" not in text and "token_hash" not in text


def test_token_nie_im_log(welt: dict[str, Konto], caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    _erlauben(welt["leitung"])
    _, token = _anlegen(welt["leitung"], passwort="hof1")
    g = _gast(welt["leitung"].c)
    _austausch(g, token, "falsch")
    _austausch(g, token, "hof1")
    _authz(g, "/data/ost/cloud.copc.laz")
    gast_cookie = g.cookies.get(teilen.GAST_COOKIE) or ""
    assert gast_cookie and token not in caplog.text and gast_cookie not in caplog.text


def test_abrufgrenze_je_link(welt: dict[str, Konto]) -> None:
    _erlauben(welt["leitung"])
    _, token = _anlegen(welt["leitung"])
    g = _gast(welt["leitung"].c)
    assert _austausch(g, token) == 200
    welt["leitung"].c.app.state.teilen_drosseln.abrufe = teilen.Fenster(3)  # type: ignore[attr-defined]
    assert [_authz(g, "/data/ost/cloud.copc.laz") for _ in range(4)] == [200, 200, 200, 429]


def test_austausch_drossel_je_ip(welt: dict[str, Konto]) -> None:
    welt["leitung"].c.app.state.teilen_drosseln.austausch_ip = teilen.Fenster(2)  # type: ignore[attr-defined]
    g = _gast(welt["leitung"].c)
    assert [_austausch(g, "x" * 43) for _ in range(3)] == [404, 404, 429]


@pytest.mark.parametrize("uri", ["../../kirche/cloud.copc.laz", "/etc/passwd", "%2e%2e/x.bin",
                                 "https://fremd.test/x.bin", "fehlt.bin", ".versteckt.bin",
                                 "../../fotos/F0001/512.jpg", "../../images.json"])
def test_mesh_mit_unzulaessigem_verweis_faellt_raus(
    mit_paketen: TestClient, projektwelt: dict[str, Konto], uri: str,  # noqa: F811
) -> None:
    _paket_ausbauen(projektwelt["leitung"].c, mesh_uri=uri)
    _erlauben(projektwelt["leitung"])
    _, token = _anlegen(projektwelt["leitung"])
    g = _gast(projektwelt["leitung"].c)
    assert _austausch(g, token) == 200
    assert [x["kind"] for x in g.get("/api/teilen/manifest").json()["layers"]] == ["pointcloud"]
    assert _authz(g, "/data/ost/layers/mesh/model.glb") == 404
    assert _authz(g, "/data/ost/cloud.copc.laz") == 200


def test_paketpfad_normierung() -> None:
    assert teilen._paketpfad("layers/mesh/model.glb", "model.bin") == "layers/mesh/model.bin"
    assert teilen._paketpfad("layers/mesh/model.glb", "../tex/a.ktx2") == "layers/tex/a.ktx2"
    for ref in ("", "/x", "..\\x", "a%20b.bin", "../../../x", "data:x", "a//.b"):
        assert teilen._paketpfad("layers/mesh/model.glb", ref) is None, ref


def test_fehlversuch_im_fail2ban_format(
    welt: dict[str, Konto], caplog: pytest.LogCaptureFixture,
) -> None:
    import re
    _erlauben(welt["leitung"])
    _, token = _anlegen(welt["leitung"], passwort="hof1")
    caplog.set_level(logging.WARNING, logger="scanview.anmeldung")
    _austausch(_gast(welt["leitung"].c), token, "falsch")
    muster = re.compile(r"scanview Anmeldung fehlgeschlagen \(Konto-Schl\S+ [0-9a-f]+\) von \S+$")
    assert any(muster.search(r.getMessage()) for r in caplog.records)


def test_punktwolke_mit_fotopfad_faellt_raus(
    mit_paketen: TestClient, projektwelt: dict[str, Konto],  # noqa: F811
) -> None:
    d = _paket_ausbauen(projektwelt["leitung"].c)
    m = json.loads((d / "project.json").read_text())
    m["layers"][0]["url"] = "fotos/F0001/512.jpg"
    (d / "project.json").write_text(json.dumps(m))
    st = (d / "project.json").stat()
    os.utime(d / "project.json", ns=(st.st_atime_ns, st.st_mtime_ns + 2_000_000_000))
    _erlauben(projektwelt["leitung"])
    _, token = _anlegen(projektwelt["leitung"])
    g = _gast(projektwelt["leitung"].c)
    assert _austausch(g, token) == 200
    m = g.get("/api/teilen/manifest")  # Wolke fällt raus, das Mesh bleibt
    assert m.status_code == 200 and [e["kind"] for e in m.json()["layers"]] == ["mesh"]
    assert _authz(g, "/data/ost/fotos/F0001/512.jpg") == 404


def test_ip_flut_sperrt_andere_nicht(welt: dict[str, Konto]) -> None:
    app = welt["leitung"].c.app
    app.state.teilen_drosseln.austausch_ip = teilen.Fenster(2)  # type: ignore[attr-defined]
    app.state.teilen_drosseln.austausch_global = teilen.Fenster(3)  # type: ignore[attr-defined]
    g = _gast(welt["leitung"].c)
    assert [_austausch(g, "x" * 43) for _ in range(10)] == [404, 404] + [429] * 8
    # Die abgewiesenen Anfragen derselben IP belegen das globale Fenster nicht: ein Platz ist frei.
    assert app.state.teilen_drosseln.austausch_global.erlaubt("alle")  # type: ignore[attr-defined]


@pytest.fixture
def kachelpaket(welt: dict[str, Konto]) -> Path:
    d = Path(welt["leitung"].c.app.state.settings.data_dir) / "ost"
    k = d / "layers/kacheln"
    k.mkdir(parents=True)
    for name in ("grob", "fein", "mehr", "unreferenziert"):
        (k / f"{name}.glb").write_bytes(_glb({"buffers": [{"uri": "daten.bin"}]}))
    (k / "daten.bin").write_bytes(b"\0" * 4)
    (k / "packen-log.json").write_text('{"intern": true}')
    (k / "tileset.json").write_text(json.dumps({
        "asset": {"version": "1.1"},
        "root": {"content": {"uri": "grob.glb"}, "children": [
            {"content": {"uri": "fein.glb"}, "contents": [{"uri": "mehr.glb"}]}]},
    }))
    m = json.loads((d / "project.json").read_text())
    m["layers"].append({
        "id": "kacheln", "kind": "mesh-tiles", "format": "3dtiles", "title": "Kacheln",
        "url": "layers/kacheln/tileset.json", "triangleCount": 3,
        "boundsWorld": [[0, 0, 0], [1, 1, 1]], "positionStepM": 0.001,
        "crs": "EPSG:25833", "heightSystem": "DHHN2016", "startVisible": False,
        "provenance": {"kind": "photogrammetry", "interpolated": False,
                       "scaleVerified": True, "scaleSource": "control-points"},
    })
    (d / "project.json").write_text(json.dumps(m))
    return d


def _kachelgast(welt: dict[str, Konto]) -> TestClient:
    _erlauben(welt["leitung"])
    _, token = _anlegen(welt["leitung"])
    g = _gast(welt["leitung"].c)
    assert _austausch(g, token) == 200
    return g


def _kacheln_gesperrt(g: TestClient, caplog: pytest.LogCaptureFixture) -> None:
    m = g.get("/api/teilen/manifest")
    assert m.status_code == 200
    assert [e["kind"] for e in m.json()["layers"]] == ["pointcloud", "mesh"]
    for name in ("tileset.json", "grob.glb", "fein.glb", "mehr.glb", "daten.bin"):
        assert _authz(g, f"/data/ost/layers/kacheln/{name}") == 404
    assert _authz(g, "/data/ost/cloud.copc.laz") == 200
    assert "Mesh-Kacheln kacheln ausgelassen" in caplog.text


def test_gast_kacheln_exakte_positivliste(welt: dict[str, Konto], kachelpaket: Path) -> None:
    g = _kachelgast(welt)
    manifest = g.get("/api/teilen/manifest").json()
    erwartet = json.loads((kachelpaket / "project.json").read_text())["layers"][-1]
    assert manifest["layers"][-1] == erwartet
    for name in ("tileset.json", "grob.glb", "fein.glb", "mehr.glb", "daten.bin"):
        assert _authz(g, f"/data/ost/layers/kacheln/{name}") == 200
    for name in ("packen-log.json", "unreferenziert.glb"):
        assert _authz(g, f"/data/ost/layers/kacheln/{name}") == 404


@pytest.mark.parametrize("uri", [
    "../../../ausbruch.glb", "%2e%2e/fein.glb", "/fremd.glb",
    "https://example.test/fein.glb", "https:fein.glb", "../../fotos/F0001/512.jpg",
    "../../images.json", "../../panos/S001/0.jpg", "fehlt.glb", "extern.json",
])
@pytest.mark.parametrize("feld", ["content", "contents"])
def test_gast_kacheln_unzulaessiger_verweis(
    welt: dict[str, Konto], kachelpaket: Path, uri: str, feld: str,
    caplog: pytest.LogCaptureFixture,
) -> None:
    k = kachelpaket / "layers/kacheln"
    # Auch ein vorhandenes externes Tileset bleibt gesperrt.
    (k / "extern.json").write_text('{"root": {}}')
    inhalt = {"uri": uri}
    kind = {feld: [inhalt] if feld == "contents" else inhalt}
    (k / "tileset.json").write_text(json.dumps({
        "root": {"content": {"uri": "grob.glb"}, "children": [kind]},
    }))
    _kacheln_gesperrt(_kachelgast(welt), caplog)


@pytest.mark.parametrize("fehler", [
    "tiefe", "knoten", "inhalte", "bytes", "json", "json-tiefe", "wurzel",
    "kinder", "inhalt", "uri", "contents", "implizit", "glb", "glb-verweis",
])
def test_gast_kacheln_kaputt_oder_zu_gross(
    welt: dict[str, Konto], kachelpaket: Path, fehler: str,
    caplog: pytest.LogCaptureFixture,
) -> None:
    k = kachelpaket / "layers/kacheln"
    knoten: dict[str, object] = {"content": {"uri": "grob.glb"}}
    if fehler == "tiefe":
        for _ in range(teilen._TILESET_TIEFE_MAX + 1):
            knoten = {"children": [knoten]}
    elif fehler == "knoten":
        knoten["children"] = [{}] * teilen._TILESET_KNOTEN_MAX
    elif fehler == "inhalte":
        knoten["contents"] = [{"uri": "fein.glb"}] * teilen._TILESET_INHALTE_MAX
    elif fehler == "kinder":
        knoten["children"] = {}
    elif fehler == "inhalt":
        knoten["content"] = None
    elif fehler == "uri":
        knoten["content"] = {"uri": 7}
    elif fehler == "contents":
        knoten["contents"] = {}
    elif fehler == "implizit":
        knoten["implicitTiling"] = {}
    elif fehler == "glb":
        (k / "grob.glb").write_bytes(b"kaputt")
    elif fehler == "glb-verweis":
        (k / "grob.glb").write_bytes(_glb({"images": [{"uri": "../../fotos/F0001/512.jpg"}]}))
    roh = json.dumps({"root": knoten})
    if fehler == "bytes":
        roh = ' ' * (teilen.MAX_PROJECT_JSON + 1)
    roh = {"json": '{kaputt', "json-tiefe": '[' * 2000 + '0' + ']' * 2000,
           "wurzel": '[]'}.get(fehler, roh)
    (k / "tileset.json").write_text(roh)
    _kacheln_gesperrt(_kachelgast(welt), caplog)


@pytest.mark.parametrize("ziel", ["tileset", "kachel", "verzeichnis", "buffer"])
def test_gast_kacheln_symlink_abgelehnt(
    welt: dict[str, Konto], kachelpaket: Path, ziel: str,
    caplog: pytest.LogCaptureFixture, tmp_path: Path,
) -> None:
    k = kachelpaket / "layers/kacheln"
    if ziel == "verzeichnis":
        (tmp_path / "kachel.glb").write_bytes(_glb({}))
        (k / "extern").symlink_to(tmp_path, target_is_directory=True)
        (k / "tileset.json").write_text('{"root":{"content":{"uri":"extern/kachel.glb"}}}')
    else:
        name = {"tileset": "tileset.json", "kachel": "grob.glb", "buffer": "daten.bin"}[ziel]
        datei = k / name
        extern = tmp_path / name
        extern.write_bytes(datei.read_bytes())
        datei.unlink()
        datei.symlink_to(extern)
    _kacheln_gesperrt(_kachelgast(welt), caplog)


def test_gast_kacheln_paketaustausch_erneuert_cache(
    welt: dict[str, Konto], kachelpaket: Path,
) -> None:
    g = _kachelgast(welt)
    assert _authz(g, "/data/ost/layers/kacheln/grob.glb") == 200
    (kachelpaket / "layers/kacheln/tileset.json").write_text(
        '{"root":{"content":{"uri":"unreferenziert.glb"}}}')
    manifest = kachelpaket / "project.json"
    m = json.loads(manifest.read_text())
    m["revision"] += 1
    manifest.write_text(json.dumps(m))
    st = manifest.stat()
    os.utime(manifest, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000_000))
    assert _authz(g, "/data/ost/layers/kacheln/grob.glb") == 404
    assert _authz(g, "/data/ost/layers/kacheln/unreferenziert.glb") == 200


def _ebenen_setzen(d: Path, behalten: tuple[str, ...]) -> None:
    m = json.loads((d / "project.json").read_text())
    m["layers"] = [e for e in m["layers"] if e["kind"] in behalten]
    (d / "project.json").write_text(json.dumps(m))
    st = (d / "project.json").stat()
    os.utime(d / "project.json", ns=(st.st_atime_ns, st.st_mtime_ns + 3_000_000_000))


def test_gast_reines_mesh_paket(
    mit_paketen: TestClient, projektwelt: dict[str, Konto],  # noqa: F811
) -> None:
    """Demo-Pakete ohne Punktwolke (nur glTF-Mesh) haben eine Gast-Ansicht (04.11.2026: 6 von 7
    Leipzig-Links zeigten „project.json nicht gefunden“)."""
    d = _paket_ausbauen(projektwelt["leitung"].c)
    _ebenen_setzen(d, ("mesh",))
    _erlauben(projektwelt["leitung"])
    _, token = _anlegen(projektwelt["leitung"])
    g = _gast(projektwelt["leitung"].c)
    assert _austausch(g, token) == 200
    m = g.get("/api/teilen/manifest")
    assert m.status_code == 200 and [e["kind"] for e in m.json()["layers"]] == ["mesh"]
    for pfad in ("layers/mesh/model.glb", "layers/mesh/preview.glb", "layers/mesh/model.bin"):
        assert _authz(g, f"/data/ost/{pfad}") == 200, pfad
    for pfad in ("cloud.copc.laz", "project.json", "fotos/F0001/512.jpg"):
        assert _authz(g, f"/data/ost/{pfad}") == 404, pfad


def test_gast_ohne_zeigbare_ebene_keine_ansicht(
    mit_paketen: TestClient, projektwelt: dict[str, Konto],  # noqa: F811
) -> None:
    d = _paket_ausbauen(projektwelt["leitung"].c)
    _ebenen_setzen(d, ("images",))
    _erlauben(projektwelt["leitung"])
    _, token = _anlegen(projektwelt["leitung"])
    g = _gast(projektwelt["leitung"].c)
    assert _austausch(g, token) == 200
    assert g.get("/api/teilen/manifest").status_code == 404
    assert _authz(g, "/data/ost/topview.png") == 404


# --- Gaussian Splat für Gäste -------------------------------------------------------------


def _rad(meta: object, *, magic: bytes = b"RAD0", laenge: int | None = None) -> bytes:
    """Synthetischer RAD-Kopf wie splat_rad.py: Magic, u32-Länge, JSON, auf 8 Byte gepolstert."""
    j = json.dumps(meta).encode()
    return magic + struct.pack("<I", len(j) if laenge is None else laenge) + j + b" " * (
        (8 - len(j) % 8) % 8)


def _splat_ebene(fmt: str, url: str) -> dict[str, object]:
    return {"id": "splats", "kind": "splats", "title": "Sichtschicht", "format": fmt, "url": url,
            "splatCount": 2400, "sizeBytes": 100, "shDegree": 0,
            "chunkCount": 2 if fmt == "rad" else 1,
            **({"lodMethod": "bhatt-lod"} if fmt == "rad" else {}),
            "boundsWorld": [[0, 0, 0], [1, 1, 1]],
            "frameCheck": {"ok": True, "samples": 1000, "p50M": 0.001, "p95M": 0.002}}


def _splats_eintragen(c: TestClient, ebene: dict[str, object]) -> Path:
    d = Path(cast(FastAPI, c.app).state.settings.data_dir) / "ost"
    (d / "layers/splats").mkdir(parents=True, exist_ok=True)
    (d / "layers/splats/conversion-report.json").write_text('{"ok": true}')
    m = json.loads((d / "project.json").read_text())
    m["layers"].append(ebene)
    (d / "project.json").write_text(json.dumps(m))
    st = (d / "project.json").stat()
    os.utime(d / "project.json", ns=(st.st_atime_ns, st.st_mtime_ns + 4_000_000_000))
    return d


def _rad_paket(c: TestClient, meta: object | None = None, **kopf: object) -> Path:
    d = _splats_eintragen(c, _splat_ebene("rad", "layers/splats/model-lod.rad"))
    rad = d / "layers/splats/model-lod.rad"
    if meta is None:
        meta = {"version": 1, "type": "gsplat", "chunks": [
            {"filename": "model-lod-0.radc", "bytes": 4},
            {"filename": "model-lod-1.radc", "bytes": 4}]}
    rad.write_bytes(_rad(meta, **kopf))  # type: ignore[arg-type]
    for name in ("model-lod-0.radc", "model-lod-1.radc", "uebrig.radc"):
        (d / "layers/splats" / name).write_bytes(b"RADC")
    return d


def _splatgast(welt: dict[str, Konto]) -> tuple[TestClient, list[str]]:
    g = _kachelgast(welt)
    m = g.get("/api/teilen/manifest")
    assert m.status_code == 200
    return g, [e["kind"] for e in m.json()["layers"]]


@pytest.mark.parametrize("fmt", ["spz", "ply"])
def test_gast_splats_einzeldatei(welt: dict[str, Konto], fmt: str) -> None:
    d = _splats_eintragen(welt["leitung"].c, _splat_ebene(fmt, f"layers/splats/model.{fmt}"))
    (d / f"layers/splats/model.{fmt}").write_bytes(b"\0" * 8)
    (d / "layers/splats/anderes.spz").write_bytes(b"\0" * 8)
    g, arten = _splatgast(welt)
    assert arten == ["pointcloud", "mesh", "splats"]
    assert _authz(g, f"/data/ost/layers/splats/model.{fmt}") == 200
    # Nur genau die eine Datei: keine Präfixe, kein Prüfbericht.
    for name in ("anderes.spz", "conversion-report.json"):
        assert _authz(g, f"/data/ost/layers/splats/{name}") == 404, name


def test_gast_splats_rad_mit_chunks(welt: dict[str, Konto]) -> None:
    _rad_paket(welt["leitung"].c)
    g, arten = _splatgast(welt)
    assert arten == ["pointcloud", "mesh", "splats"]
    for name in ("model-lod.rad", "model-lod-0.radc", "model-lod-1.radc"):
        assert _authz(g, f"/data/ost/layers/splats/{name}") == 200, name
    assert _authz(g, "/data/ost/layers/splats/model-lod.rad", Range="bytes=0-99") == 200
    for name in ("uebrig.radc", "conversion-report.json"):
        assert _authz(g, f"/data/ost/layers/splats/{name}") == 404, name


def _chunk(name: str) -> dict[str, object]:
    return {"version": 1, "chunks": [{"filename": "model-lod-0.radc"}, {"filename": name}]}


@pytest.mark.parametrize(("fall", "meta", "kopf"), [
    ("ausbrechender Chunkname", _chunk("../x.radc"), {}),
    ("Unterordner", _chunk("unter/x.radc"), {}),
    ("falsche Endung", _chunk("model-lod-1.bin"), {}),
    ("versteckter Chunk", _chunk(".model.radc"), {}),
    ("Chunk fehlt", _chunk("fehlt.radc"), {}),
    ("falsches Magic", None, {"magic": b"RADC"}),
    ("Länge über 1 MB", None, {"laenge": 1_000_001}),
    ("Länge über Dateiende", None, {"laenge": 5000}),
    ("Version 2", {"version": 2, "chunks": [{"filename": "model-lod-0.radc"}]}, {}),
    ("keine Chunks", {"version": 1, "chunks": []}, {}),
    ("Chunks keine Liste", {"version": 1, "chunks": "model-lod-0.radc"}, {}),
    ("Metadaten keine Abbildung", [1], {}),
    ("zu viele Chunks", {"version": 1, "chunks": [{"filename": f"c{i}.radc"} for i in range(4097)]},
     {}),
])
def test_gast_splats_rad_kaputt_faellt_raus(
    welt: dict[str, Konto], caplog: pytest.LogCaptureFixture, fall: str, meta: object | None,
    kopf: dict[str, object],
) -> None:
    """Fail closed: jeder Formfehler nimmt den ganzen Gaussian Splat aus der Gast-Ansicht, Wolke und
    Mesh bleiben."""
    _rad_paket(welt["leitung"].c, meta, **kopf)
    g, arten = _splatgast(welt)
    assert arten == ["pointcloud", "mesh"], fall
    for name in ("model-lod.rad", "model-lod-0.radc"):
        assert _authz(g, f"/data/ost/layers/splats/{name}") == 404, (fall, name)
    assert _authz(g, "/data/ost/cloud.copc.laz") == 200
    assert "Gaussian Splat splats ausgelassen" in caplog.text


def test_gast_splats_rad_symlink_chunk_und_zu_gross(welt: dict[str, Konto], tmp_path: Path) -> None:
    d = _rad_paket(welt["leitung"].c)
    aussen = tmp_path / "aussen.radc"
    aussen.write_bytes(b"RADC")
    (d / "layers/splats/model-lod-1.radc").unlink()
    (d / "layers/splats/model-lod-1.radc").symlink_to(aussen)
    g, arten = _splatgast(welt)
    assert arten == ["pointcloud", "mesh"]
    assert _authz(g, "/data/ost/layers/splats/model-lod-1.radc") == 404
    # Kopfdatei über 1 MB (gültiger Kopf, danach Polster): auch das fällt heraus.
    (d / "layers/splats/model-lod-1.radc").unlink()
    (d / "layers/splats/model-lod-1.radc").write_bytes(b"RADC")
    rad = d / "layers/splats/model-lod.rad"
    rad.write_bytes(rad.read_bytes() + b" " * 1_000_000)
    st = (d / "project.json").stat()
    os.utime(d / "project.json", ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000_000))
    arten = [e["kind"] for e in g.get("/api/teilen/manifest").json()["layers"]]
    assert arten == ["pointcloud", "mesh"]


@pytest.mark.parametrize(("fmt", "url"), [
    ("spz", "layers/splats/model.ply"),     # Endung passt nicht zum Format
    ("gsplat", "layers/splats/model.spz"),  # unbekanntes Format
    (None, "layers/splats/model.spz"),      # Platzhalter ohne Format: Viewer zeigt ihn nicht
    ("spz", "../kirche/model.spz"),         # verlässt das Paket
    ("spz", "fotos/F0001/model.spz"),       # Fotopfad
])
def test_gast_splats_unzulaessig(welt: dict[str, Konto], fmt: str | None, url: str) -> None:
    ebene = _splat_ebene("spz", url) | {"format": fmt}
    if fmt is None:
        del ebene["format"]
    d = _splats_eintragen(welt["leitung"].c, ebene)
    for name in ("model.spz", "model.ply"):
        (d / "layers/splats" / name).write_bytes(b"\0" * 8)
    (d / "fotos/F0001/model.spz").write_bytes(b"\0" * 8)
    g, arten = _splatgast(welt)
    assert arten == ["pointcloud", "mesh"]
    for pfad in ("layers/splats/model.spz", "layers/splats/model.ply", "fotos/F0001/model.spz"):
        assert _authz(g, f"/data/ost/{pfad}") == 404, pfad


def test_gast_startansicht_im_splat(welt: dict[str, Konto]) -> None:
    """`add-splats --startebene` schreibt layers=['splats', <Panoramen>]: Gäste starten jetzt im
    Splat, die Panoramen fallen weg."""
    d = _splats_eintragen(welt["leitung"].c, _splat_ebene("spz", "layers/splats/model.spz"))
    (d / "layers/splats/model.spz").write_bytes(b"\0" * 8)
    m = json.loads((d / "project.json").read_text())
    m["initialView"] = {"target": [1, 2, 3], "distance": 10, "layers": ["splats", "fotos"]}
    (d / "project.json").write_text(json.dumps(m))
    g, _ = _splatgast(welt)
    assert g.get("/api/teilen/manifest").json()["initialView"] == {
        "target": [1, 2, 3], "distance": 10, "layers": ["splats"]}


def test_austausch_nimmt_keine_ansicht_an(welt: dict[str, Konto]) -> None:
    """Die Ansicht (ly/cam/tgt) bleibt im Fragment des Browsers: ein Zusatzfeld beim Austausch wird
    abgelehnt (422) und legt keine Gast-Sitzung an."""
    _erlauben(welt["leitung"])
    _, token = _anlegen(welt["leitung"])
    g = _gast(welt["leitung"].c)
    for zusatz in ({"ly": "punkte"}, {"ansicht": "cam=1,2,3"}):
        r = g.post("/auth/teilen", json={"token": token, **zusatz}, headers=csrf())
        assert r.status_code == 422, zusatz
    conn = verbindung(welt["leitung"].c)
    try:
        assert conn.execute("SELECT COUNT(*) FROM gast_sitzungen").fetchone()[0] == 0
        spalten = {r[1] for r in conn.execute("PRAGMA table_info(teilen_links)")}
    finally:
        conn.close()
    assert not spalten & {"ly", "ansicht", "cam", "tgt"}
    assert g.get("/api/sitzung").json().get("gast") is None


# --- Feld-Positivliste je Ebenenart ---------------------------------------------------------------

GAST_FIXTURE = (Path(__file__).resolve().parents[2] / "web" / "tests" / "fixtures"
                / "gast-manifest.json")
INTERN = ("source", "sourceOptions", "verify", "alignment", "buildLod", "readerPointCount",
          "invalidDropped", "conversion")


def test_gast_felder_fixture_aktuell() -> None:
    """Die Fixture des Viewer-Tests (gastManifest.test.ts) ist genau gast_felder(voll), die
    Draufsicht genau gast_draufsicht(voll)."""
    daten = json.loads(GAST_FIXTURE.read_text(encoding="utf-8"))
    assert daten["gast"]["layers"] == [teilen.gast_felder(e) for e in daten["voll"]["layers"]]
    assert {e["kind"] for e in daten["voll"]["layers"]} == set(teilen.GAST_FELDER)
    assert daten["gast"]["topview"] == teilen.gast_draufsicht(daten["voll"]["topview"])
    # Die volle Fassung trägt jedes gelesene und mindestens ein internes Feld, sonst prüfte der
    # Viewer-Test nichts.
    assert set(teilen.GAST_DRAUFSICHT) < set(daten["voll"]["topview"])


def test_gast_felder_ohne_abgeleitete_quelle() -> None:
    """Eine aus einem Mesh abgeleitete Wolke trägt `provenance.derivedFrom` (Dateiname, SHA-256):
    das bleibt beim Betreiber, der Rest der Provenienz geht mit."""
    prov = {"kind": "other", "interpolated": True, "scaleVerified": False,
            "scaleSource": "unit:cli"}
    ebene = {"id": "w", "kind": "pointcloud", "url": "cloud.copc.laz",
             "provenance": {**prov, "derivedFrom": {"filename": "modell.ply", "sha256": "ab"}}}
    assert teilen.gast_felder(ebene)["provenance"] == prov
    assert "derivedFrom" in ebene["provenance"]  # das Paket selbst bleibt unverändert
    # Gegenprobe: ohne derivedFrom geht die Provenienz unverändert hinaus.
    ohne = {"id": "w", "kind": "pointcloud", "url": "cloud.copc.laz", "provenance": dict(prov)}
    assert teilen.gast_felder(ohne)["provenance"] == prov


def test_gast_draufsicht_nur_viewer_felder(welt: dict[str, Konto]) -> None:
    """Die Draufsicht geht wie die Ebenen nur mit den Feldern hinaus, die der Viewer liest."""
    d = Path(cast(FastAPI, welt["leitung"].c.app).state.settings.data_dir) / "ost"
    m = json.loads((d / "project.json").read_text())
    voll = m["topview"] | {"colorFrom": "rgb",
                           "image": {"quelle": "intern.tif", "sha256": "0" * 64}}
    m["topview"] = voll
    (d / "project.json").write_text(json.dumps(m))
    st = (d / "project.json").stat()
    os.utime(d / "project.json", ns=(st.st_atime_ns, st.st_mtime_ns + 2_000_000_000))
    vorher = (d / "project.json").read_bytes()
    g = _kachelgast(welt)
    tv = g.get("/api/teilen/manifest").json()["topview"]
    assert tv == {k: voll[k] for k in teilen.GAST_DRAUFSICHT if k in voll}
    assert "colorFrom" not in tv and "image" not in tv
    assert _authz(g, "/data/ost/topview.png") == 200
    assert (d / "project.json").read_bytes() == vorher


def test_gast_manifest_nur_viewer_felder(welt: dict[str, Konto], kachelpaket: Path) -> None:
    """Interne Metadaten (Quelldatei, SHA-256, Importoptionen, Prüfbericht) gehen nicht an Gäste;
    project.json auf der Platte bleibt unverändert."""
    d = _rad_paket(welt["leitung"].c)
    m = json.loads((d / "project.json").read_text())
    for e in m["layers"]:
        e |= {"source": {"filename": "intern.e57", "sha256": "0" * 64},
              "sourceOptions": {"lage": "x"}, "verify": {"ok": True, "report": "r.json"},
              "alignment": {"kameras": 3}, "buildLod": {"commit": "0" * 40}}
        if e["kind"] == "splats":
            e["frameCheck"] = {"ok": True, "samples": 1000, "p50M": 0.001, "p95M": 0.002,
                               "intern": 1}
    (d / "project.json").write_text(json.dumps(m))
    vorher = (d / "project.json").read_bytes()
    g, arten = _splatgast(welt)
    assert arten == ["pointcloud", "mesh", "mesh-tiles", "splats"]
    for e in g.get("/api/teilen/manifest").json()["layers"]:
        assert set(e) <= set(teilen.GAST_FELDER[e["kind"]]), e["id"]
        assert not set(e) & set(INTERN), e["id"]
        if e["kind"] == "splats":
            assert set(e["frameCheck"]) == {"ok", "samples", "p50M", "p95M"}
            assert e["chunkCount"] == 2 and e["lodMethod"] == "bhatt-lod"
        if e["kind"] == "mesh-tiles":
            assert e["startVisible"] is False
    assert (d / "project.json").read_bytes() == vorher
    assert "source" in json.loads(vorher)["layers"][0]


@pytest.mark.parametrize("ziel", ["cloud.copc.laz", "topview.png"])
def test_gast_wolke_und_draufsicht_ohne_symlink(
    welt: dict[str, Konto], tmp_path: Path, ziel: str,
) -> None:
    """Wie bei Mesh, Kacheln und Splats: ein Symlink (nach dem Laden des Katalogs eingesetzt) gibt
    keine Datei außerhalb des Pakets frei."""
    d = Path(cast(FastAPI, welt["leitung"].c.app).state.settings.data_dir) / "ost"
    aussen = tmp_path / ziel
    aussen.write_bytes((d / ziel).read_bytes())
    (d / ziel).unlink()
    (d / ziel).symlink_to(aussen)
    g = _kachelgast(welt)
    m = g.get("/api/teilen/manifest").json()
    if ziel == "topview.png":
        assert "topview" not in m and [e["kind"] for e in m["layers"]] == ["pointcloud", "mesh"]
    else:
        assert [e["kind"] for e in m["layers"]] == ["mesh"]
    assert _authz(g, f"/data/ost/{ziel}") == 404


# --- Ansichtsprofile (P08-S6, Migration 0020): Profil am Link, Projektstandard, Gast fest ---


def _profil_setzen(leitung: Konto, profil: str) -> None:
    r = leitung.schreibe("PATCH", f"{OST}/einstellungen", {"ansichtsprofil": profil})
    assert r.status_code == 200, r.text
    assert r.json()["einstellungen"]["ansichtsprofil"] == profil


def _gast_mit(c: TestClient, token: str) -> TestClient:
    g = _gast(c)
    assert _austausch(g, token) == 200
    return g


def test_migration_0020_alte_links_und_projekte_bekommen_ansehen(tmp_path: Path) -> None:
    conn = db.connect(tmp_path / "alt.db")
    _bis(conn, 19)
    conn.execute("INSERT INTO projekte (project_id, vorlage, angelegt_am, nur_lese_links)"
                 " VALUES ('ost', 'bauprojekt', 0, 1)")
    conn.execute("INSERT INTO teilen_links (project_id, name, token_hash, erstellt_am, ablauf)"
                 " VALUES ('ost', 'Messe', ?, 1, 2)", ("a" * 64,))
    conn.commit()
    assert db.migrate(conn) == 23
    assert conn.execute("SELECT profil FROM teilen_links").fetchone()[0] == "ansehen"
    assert conn.execute("SELECT ansichtsprofil FROM projekte").fetchone()[0] == "ansehen"
    # Rücksprung auf 0.12.x: deren INSERT nennt die neue Spalte nicht, der DEFAULT füllt sie.
    conn.execute("INSERT INTO teilen_links (project_id, name, token_hash, erstellt_am, ablauf)"
                 " VALUES ('ost', 'Alt', ?, 1, 2)", ("b" * 64,))
    alt = conn.execute("SELECT profil FROM teilen_links WHERE name='Alt'").fetchone()
    assert alt[0] == "ansehen"
    with pytest.raises(Exception, match="CHECK"):
        conn.execute("UPDATE teilen_links SET profil='editor'")
    with pytest.raises(Exception, match="CHECK"):
        conn.execute("UPDATE projekte SET ansichtsprofil='editor'")
    conn.close()


def test_standard_ansehen_und_gast_sieht_profil(welt: dict[str, Konto]) -> None:
    _erlauben(welt["leitung"])
    assert welt["leitung"].get(OST).json()["einstellungen"]["ansichtsprofil"] == "ansehen"
    link, token = _anlegen(welt["leitung"])
    assert link["profil"] == "ansehen"
    g = _gast_mit(welt["leitung"].c, token)
    assert g.get("/api/sitzung").json()["gast"]["profil"] == "ansehen"
    assert welt["leitung"].get(TEILEN).json()["links"][0]["profil"] == "ansehen"


def test_projektstandard_belegt_vor_und_bleibt_am_link(welt: dict[str, Konto]) -> None:
    _erlauben(welt["leitung"])
    _profil_setzen(welt["leitung"], "messen")
    ohne, token_ohne = _anlegen(welt["leitung"], name="Ohne Angabe")
    mit, token_mit = _anlegen(welt["leitung"], name="Arbeiten", profil="arbeiten")
    assert (ohne["profil"], mit["profil"]) == ("messen", "arbeiten")
    # Späterer Wechsel des Standards ändert keinen bestehenden Link.
    _profil_setzen(welt["leitung"], "ansehen")
    for t, erwartet in ((token_ohne, "messen"), (token_mit, "arbeiten")):
        sitzung = _gast_mit(welt["leitung"].c, t).get("/api/sitzung").json()
        assert sitzung["gast"]["profil"] == erwartet
    neu = ereignisse(welt["leitung"].c, "teilen.angelegt")
    assert [json.loads(e["nachher"])["profil"] for e in neu] == ["messen", "arbeiten"]
    geaendert = [json.loads(e["nachher"])
                 for e in ereignisse(welt["leitung"].c, "einstellung.geaendert")]
    assert [x["ansichtsprofil"] for x in geaendert][-2:] == ["messen", "ansehen"]


@pytest.mark.parametrize("wert", ["editor", "", "Ansehen", 1, None])
def test_ungueltiges_profil_422(welt: dict[str, Konto], wert: object) -> None:
    _erlauben(welt["leitung"])
    if wert is not None:  # null beim Anlegen = Projektstandard, das ist gültig
        r = welt["leitung"].schreibe("POST", TEILEN, {"name": "x", "profil": wert})
        assert r.status_code == 422
    r = welt["leitung"].schreibe("PATCH", f"{OST}/einstellungen", {"ansichtsprofil": wert})
    # null in PATCH = unverändert (wie bei den übrigen Schaltern).
    assert r.status_code == (200 if wert is None else 422), r.text
    assert welt["leitung"].get(OST).json()["einstellungen"]["ansichtsprofil"] == "ansehen"


def test_gast_kann_profil_nicht_aendern(welt: dict[str, Konto]) -> None:
    """Das Profil kommt allein vom Link: kein Feld beim Austausch, keine Anfrage-Parameter, kein Weg
    zur Verwaltung mit dem Gast-Cookie."""
    _erlauben(welt["leitung"])
    _, token = _anlegen(welt["leitung"])
    g = _gast(welt["leitung"].c)
    # (a) Austausch mit Wunschprofil: 422 (AustauschIn verbietet Zusatzfelder), keine Gast-Sitzung.
    r = g.post("/auth/teilen", json={"token": token, "profil": "arbeiten"}, headers=csrf())
    assert r.status_code == 422
    assert teilen.GAST_COOKIE not in r.cookies
    assert _austausch(g, token) == 200
    # (b) Die Sitzung meldet das gespeicherte Profil, gleich was in der Adresse steht.
    for suche in ("", "?profil=arbeiten", "?zeigen=0&profil=messen"):
        assert g.get(f"/api/sitzung{suche}").json()["gast"]["profil"] == "ansehen"
    # (c) Verwaltung von Link und Projektstandard ist mit dem Gast-Cookie nicht erreichbar.
    r = g.post(TEILEN, json={"name": "x", "profil": "arbeiten"}, headers=csrf())
    assert r.status_code == 401
    assert g.get(TEILEN).status_code == 401
    assert g.patch(f"{OST}/einstellungen", json={"ansichtsprofil": "arbeiten"},
                   headers=csrf()).status_code == 401
    conn = verbindung(welt["leitung"].c)
    try:
        assert {r[0] for r in conn.execute("SELECT profil FROM teilen_links")} == {"ansehen"}
        assert conn.execute("SELECT ansichtsprofil FROM projekte WHERE project_id='ost'"
                            ).fetchone()[0] == "ansehen"
    finally:
        conn.close()


PFADE = ("cloud.copc.laz", "topview.png", "layers/mesh/model.glb", "layers/mesh/model.bin",
         "project.json", "stations.json", "images.json", "fotos/F0001/512.jpg", "panos/S001/0.jpg")


def test_profil_erweitert_die_positivliste_nicht(welt: dict[str, Konto]) -> None:
    """Gleiche Dateien und gleiches Manifest für jedes Profil: Das Profil ist Oberfläche, keine
    Rechtegrenze."""
    _erlauben(welt["leitung"])
    ergebnis = {}
    for profil in teilen.PROFILE:
        _, token = _anlegen(welt["leitung"], name=profil, profil=profil)
        g = _gast_mit(welt["leitung"].c, token)
        status = tuple(_authz(g, f"/data/ost/{p}") for p in PFADE)
        api = (g.get("/api/v1/projekte").status_code, g.get(f"{OST}/pois").status_code)
        ergebnis[profil] = (status, api, g.get("/api/teilen/manifest").json())
    assert ergebnis["ansehen"] == ergebnis["messen"] == ergebnis["arbeiten"]
    status, api, _ = ergebnis["arbeiten"]
    assert dict(zip(PFADE, status, strict=True))["project.json"] == 404
    assert dict(zip(PFADE, status, strict=True))["panos/S001/0.jpg"] == 404
    assert api == (401, 401)
