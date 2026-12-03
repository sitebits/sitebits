"""Dokumentablage je Projekt (experimentell) über die API — Abnahme und Negativtests (NT-DOKUMENT).

Ohne Jobläufer und ohne SCANVIEW_ANHAENGE (Standard-Settings der Testwelt). Nur synthetische
Dateien: Kopfbytes der Formate plus Füllbytes."""

from __future__ import annotations

import dataclasses
import os
import sqlite3
import stat
from pathlib import Path

import pytest
from conftest import ORIGIN, Platte, csrf
from fadenwelt import BASIS, Welt, welt  # noqa: F401
from fastapi.testclient import TestClient

from scanview_server import dokumente, routen_dokumente

DOK = BASIS + "/dokumente"
PDF = b"%PDF-1.7\n%synthetisch\n" + b"p" * 100
DWG = b"AC1032" + b"\x00" * 64
DXF = b"  0\nSECTION\n  2\nHEADER\n  0\nENDSEC\n  0\nEOF\n"
DXF_KOMMENTAR = b"999\nsynthetische Zeichnung\n0\nSECTION\n2\nENTITIES\n0\nENDSEC\n0\nEOF\n"
DXF_BINAER = b"AutoCAD Binary DXF\r\n\x1a\x00" + b"\x00" * 32
PNG = b"\x89PNG\r\n\x1a\n" + b"x" * 64
JPEG = b"\xff\xd8\xff\xe0" + b"y" * 64


def _hoch(c: TestClient, inhalt: bytes, ct: str = "application/octet-stream",
          **params: str) -> tuple[int, dict]:  # type: ignore[type-arg]
    r = c.post(DOK, params=params, content=inhalt, headers={**csrf(), "Content-Type": ct})
    return r.status_code, (r.json() if r.content else {})


def _wurzel(w: Welt) -> Path:
    return Path(w.client.app.state.settings.dokumente_dir)  # type: ignore[attr-defined]


def _dateien(w: Welt) -> list[Path]:
    d = _wurzel(w) / "ost"
    return sorted(p for p in d.iterdir()) if d.is_dir() else []


@pytest.mark.parametrize("inhalt,ct,typ", [
    (PDF, "application/pdf", "pdf"), (DWG, "application/octet-stream", "dwg"),
    (DXF, "image/vnd.dxf", "dxf"), (DXF_KOMMENTAR, "application/octet-stream", "dxf"),
    (DXF_BINAER, "application/dxf", "dxf"), (PNG, "image/png", "png"), (JPEG, "image/jpeg", "jpg"),
])
def test_ablegen_liste_laden(welt: Welt, inhalt: bytes, ct: str, typ: str) -> None:  # noqa: F811
    status, d = _hoch(welt.c["leitung"], inhalt, ct, titel="Grundriss  EG", name="../plan.x")
    assert status == 201, d
    dok = d["dokument"]
    assert dok["typ"] == typ and dok["titel"] == "Grundriss EG" and dok["dateiname"] == "plan.x"
    assert dok["groesse"] == len(inhalt) and dok["erstelltVon"] == welt.id["leitung"]
    # Ablage nur unter Hash und fester Endung, 0600, ohne Eingangsreste.
    (datei,) = _dateien(welt)
    assert datei.name == f"{dok['sha256']}.{dokumente.TYPEN[typ][1]}"
    assert stat.S_IMODE(datei.stat().st_mode) == 0o600
    for wer in ("leitung", "bh", "bear", "rueck", "betr", "admin"):
        liste = welt.c[wer].get(DOK)
        assert liste.status_code == 200, wer
        assert [x["id"] for x in liste.json()["dokumente"]] == [dok["id"]]
        r = welt.c[wer].get(f"{DOK}/{dok['id']}")
        assert r.status_code == 200 and r.content == inhalt, wer
    assert r.headers["content-disposition"].startswith("attachment")
    assert r.headers["content-disposition"].endswith(f'.{dokumente.TYPEN[typ][1]}"')
    assert r.headers["content-type"].split(";")[0] == dokumente.TYPEN[typ][0]
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["content-security-policy"] == "sandbox; default-src 'none'"
    assert r.headers["cache-control"] == "private, no-store"
    assert r.headers["cross-origin-resource-policy"] == "same-origin"


def test_token_liest_und_leitung_per_schreib_token_legt_ab(welt: Welt) -> None:  # noqa: F811
    lesen = welt.token("betr", "lesen")
    assert lesen.get(DOK).status_code == 200
    r = welt.token("leitung", "schreiben").post(DOK, content=PDF,
                                                headers={"Content-Type": "application/pdf"})
    assert r.status_code == 201, r.text
    assert lesen.get(f"{DOK}/{r.json()['dokument']['id']}").content == PDF
    ereignis = welt.sql("SELECT kanal, token_name FROM ereignisse WHERE art='dokument.abgelegt'")
    assert [(e["kanal"], e["token_name"]) for e in ereignis] == [("api", "leitung-schreiben")]


@pytest.mark.parametrize("wer", ["bh", "bear", "rueck", "betr"])
def test_nur_leitung_und_admin_legen_ab(welt: Welt, wer: str) -> None:  # noqa: F811
    status, d = _hoch(welt.c[wer], PDF, "application/pdf")
    assert status == 403 and d["fehler"] == routen_dokumente.NUR_LEITUNG
    assert _hoch(welt.c["admin"], PDF, "application/pdf")[0] == 201
    assert welt.sql("SELECT COUNT(*) FROM dokumente")[0][0] == 1


def test_lese_token_und_ki_token_schreiben_nicht(welt: Welt) -> None:  # noqa: F811
    kopf = {"Content-Type": "application/pdf"}
    assert welt.token("leitung", "lesen").post(DOK, content=PDF, headers=kopf).status_code == 403
    r = welt.token("leitung", "schreiben", agent=True).post(DOK, content=PDF, headers=kopf)
    assert r.status_code == 403 and r.json()["fehler"] == routen_dokumente.KEIN_KI_TOKEN
    _, d = _hoch(welt.c["leitung"], PDF, "application/pdf")
    did = d["dokument"]["id"]
    ki = welt.token("leitung", "schreiben", agent=True)
    assert ki.delete(f"{DOK}/{did}").status_code == 403
    assert welt.token("leitung", "lesen").delete(f"{DOK}/{did}").status_code == 403
    assert welt.sql("SELECT entfernt_am FROM dokumente")[0][0] is None


def test_ohne_csrf_403(welt: Welt) -> None:  # noqa: F811
    r = welt.c["leitung"].post(DOK, content=PDF, headers={"Content-Type": "application/pdf"})
    assert r.status_code == 403
    _, d = _hoch(welt.c["leitung"], PDF, "application/pdf")
    assert welt.c["leitung"].delete(f"{DOK}/{d['dokument']['id']}").status_code == 403


def test_fremdes_projekt_anonym_und_unbekannt_404_oder_401(welt: Welt) -> None:  # noqa: F811
    _, d = _hoch(welt.c["leitung"], PDF, "application/pdf")
    did = d["dokument"]["id"]
    fremd = welt.c["fremd"]
    assert fremd.get(DOK).status_code == 404
    assert fremd.get(f"{DOK}/{did}").status_code == 404
    assert _hoch(fremd, PDF, "application/pdf")[0] == 404
    assert fremd.delete(f"{DOK}/{did}", headers=csrf()).status_code == 404
    # Gleiche Dokument-ID unter dem anderen Projekt: nicht gefunden.
    assert welt.c["admin"].get(f"/api/v1/projekte/kirche/dokumente/{did}").status_code == 404
    anonym = TestClient(welt.client.app, base_url=ORIGIN)
    assert anonym.get(DOK).status_code == 401
    assert anonym.get(f"{DOK}/{did}").status_code == 401
    for falsch in ("x", "0" * 32, did.upper(), "%2e%2e", did + "%00"):
        assert welt.c["leitung"].get(f"{DOK}/{falsch}").status_code == 404, falsch


@pytest.mark.parametrize("inhalt,ct", [
    (b'<svg xmlns="http://www.w3.org/2000/svg"><script/></svg>', "image/svg+xml"),
    (b"<!DOCTYPE html><html></html>", "text/html"),
    (b"<!DOCTYPE html><html></html>", "application/octet-stream"),
    (b"PK\x03\x04" + b"z" * 20, "application/octet-stream"),
    (PNG, "application/pdf"),
    (PDF, "image/vnd.dwg"),
    (b"AC10xx" + b"\x00" * 10, "application/octet-stream"),
    (b"0\nSECTXON\n", "image/vnd.dxf"),
    (b"\x00\x00\x00\x18ftypheic" + b"x" * 20, "image/heic"),
])
def test_typen_abgelehnt(welt: Welt, inhalt: bytes, ct: str) -> None:  # noqa: F811
    assert _hoch(welt.c["leitung"], inhalt, ct)[0] == 415
    assert welt.sql("SELECT COUNT(*) FROM dokumente")[0][0] == 0
    assert _dateien(welt) == []


def test_leer_422_und_uebergross_413(welt: Welt, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    assert _hoch(welt.c["leitung"], b"", "application/pdf")[0] == 422
    monkeypatch.setattr(dokumente, "MAX_BYTES", 64)
    r = welt.c["leitung"].post(DOK, content=PDF, headers={**csrf(),
                                                          "Content-Type": "application/pdf"})
    assert r.status_code == 413
    # Ohne angekündigte Länge bricht der Empfang beim Zählen ab (gestreamter Körper).
    r = welt.c["leitung"].post(DOK, content=iter([PDF[:50], PDF[50:]]),
                               headers={**csrf(), "Content-Type": "application/pdf"})
    assert r.status_code == 413
    assert welt.sql("SELECT COUNT(*) FROM dokumente")[0][0] == 0
    assert _dateien(welt) == []


def test_titel_ungueltig_422(welt: Welt) -> None:  # noqa: F811
    assert _hoch(welt.c["leitung"], PDF, titel="a" * 201)[0] == 422
    assert _hoch(welt.c["leitung"], PDF, titel="Zeile\x1beins")[0] == 422
    # Ohne Titel: neutral „Dokument <id8>“, nie der Dateiname (datensparsamer MCP-Modus).
    status, d = _hoch(welt.c["leitung"], PDF, name="Privatnotiz.pdf")
    dok = d["dokument"]
    assert status == 201 and dok["titel"] == f"Dokument {dok['id'][:8]}"
    assert dok["dateiname"] == "Privatnotiz.pdf"
    (e,) = welt.sql("SELECT nachher FROM ereignisse WHERE art='dokument.abgelegt'")
    assert "Privatnotiz" not in e["nachher"]


def test_quote_hoechstzahl_und_platz(welt: Welt, monkeypatch: pytest.MonkeyPatch,  # noqa: F811
                                     platte: Platte) -> None:
    zustand = welt.client.app.state  # type: ignore[attr-defined]
    monkeypatch.setattr(zustand, "settings", dataclasses.replace(
        zustand.settings, dokumente_quote_bytes=len(PDF) + 10))
    assert _hoch(welt.c["leitung"], PDF)[0] == 201
    assert _hoch(welt.c["leitung"], PNG)[0] == 507
    monkeypatch.setattr(zustand, "settings", dataclasses.replace(
        zustand.settings, dokumente_quote_bytes=10**9))
    monkeypatch.setattr(dokumente, "JE_PROJEKT_MAX", 1)
    assert _hoch(welt.c["leitung"], PNG)[0] == 422
    monkeypatch.setattr(dokumente, "JE_PROJEKT_MAX", 500)
    platte.frei = 0
    assert _hoch(welt.c["leitung"], PNG)[0] == 507
    assert welt.sql("SELECT COUNT(*) FROM dokumente")[0][0] == 1


def test_entfernen_weich_mit_protokoll_und_datei(welt: Welt) -> None:  # noqa: F811
    _, a = _hoch(welt.c["leitung"], PDF, titel="A")
    _, b = _hoch(welt.c["leitung"], PDF, titel="B")  # gleiche Datei, zweite Zeile
    a_id, b_id = a["dokument"]["id"], b["dokument"]["id"]
    assert len(_dateien(welt)) == 1
    assert welt.c["bear"].delete(f"{DOK}/{a_id}", headers=csrf()).status_code == 403
    assert welt.c["leitung"].delete(f"{DOK}/{a_id}", headers=csrf()).status_code == 204
    assert len(_dateien(welt)) == 1  # B nutzt sie noch
    assert welt.c["leitung"].get(f"{DOK}/{a_id}").status_code == 404
    assert welt.c["leitung"].delete(f"{DOK}/{a_id}", headers=csrf()).status_code == 404
    assert welt.c["admin"].delete(f"{DOK}/{b_id}", headers=csrf()).status_code == 204
    assert _dateien(welt) == []
    assert welt.c["leitung"].get(DOK).json()["dokumente"] == []
    zeilen = welt.sql("SELECT entfernt_am FROM dokumente")
    assert len(zeilen) == 2 and all(z[0] is not None for z in zeilen)
    arten = [e["art"] for e in welt.c["leitung"].get(BASIS + "/protokoll?limit=200")
             .json()["ereignisse"]]
    assert arten.count("dokument.abgelegt") == 2 and arten.count("dokument.entfernt") == 2
    # Bearbeiter sehen die Verwaltungsereignisse der Ablage nicht im Verlauf.
    bear = welt.c["bear"].get(BASIS + "/protokoll?limit=200").json()["ereignisse"]
    assert not any(e["art"].startswith("dokument.") for e in bear)


def test_lesezugriffe_erfasst(welt: Welt) -> None:  # noqa: F811
    _, d = _hoch(welt.c["leitung"], PDF)
    did = d["dokument"]["id"]
    welt.c["betr"].get(DOK)
    welt.c["betr"].get(f"{DOK}/{did}")
    objekte = {r["objekt"] for r in welt.sql(
        "SELECT objekt FROM lesezugriffe WHERE nutzer_id=?", welt.id["betr"])}
    assert {"dokumente", f"dokument/{did}"} <= objekte


def test_symlink_in_der_ablage_wird_nicht_ausgeliefert(welt: Welt, tmp_path: Path) -> None:  # noqa: F811
    _, d = _hoch(welt.c["leitung"], PDF)
    dok = d["dokument"]
    (datei,) = _dateien(welt)
    geheim = tmp_path / "geheim.pdf"
    geheim.write_bytes(b"%PDF-geheim")
    datei.unlink()
    os.symlink(geheim, datei)
    assert welt.c["leitung"].get(f"{DOK}/{dok['id']}").status_code == 404
    # Auch der Projektordner selbst darf kein Symlink sein.
    datei.unlink()
    ordner = _wurzel(welt) / "ost"
    ordner.rmdir()
    ziel = tmp_path / "anderswo"
    ziel.mkdir()
    (ziel / datei.name).write_bytes(PDF)
    os.symlink(ziel, ordner)
    assert welt.c["leitung"].get(f"{DOK}/{dok['id']}").status_code == 404
    assert _hoch(welt.c["leitung"], PNG)[0] == 500
    assert list(ziel.iterdir()) == [ziel / datei.name]


def test_signatur_einheiten() -> None:
    assert dokumente.signatur(b"\xef\xbb\xbf0\r\nSECTION\r\n") == "dxf"
    assert dokumente.signatur(b"0\nSECTION") == "dxf"
    assert dokumente.signatur(b"0\n") is None
    assert dokumente.signatur(b"0\x00\nSECTION\n") is None
    assert dokumente.signatur(b"AC1015") == "dwg"
    assert dokumente.signatur(b"<svg") is None
    with pytest.raises(dokumente.DokumentFehler):
        dokumente.typ_pruefen("text/plain", PDF)


@pytest.mark.parametrize("roh,erwartet", [("", 5120 * 1024**2), ("10", 10 * 1024**2),
                                          ("0", None), ("-1", None), ("x", None), ("\uff11", None)])
def test_quote_aus_der_umgebung(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, roh: str,
                                erwartet: int | None) -> None:
    from scanview_server.config import Settings

    (tmp_path / "d").mkdir()
    for k, v in {"SCANVIEW_DATA": str(tmp_path / "d"), "SCANVIEW_STATE": str(tmp_path),
                 "SCANVIEW_ORIGIN": "https://x.test", "SCANVIEW_RP_ID": "x.test",
                 "SCANVIEW_DOKUMENTE_QUOTE_MB": roh}.items():
        monkeypatch.setenv(k, v)
    if erwartet is None:
        with pytest.raises(SystemExit, match="SCANVIEW_DOKUMENTE_QUOTE_MB"):
            Settings.from_env()
    else:
        s = Settings.from_env()
        assert s.dokumente_quote_bytes == erwartet
        assert s.dokumente_dir == tmp_path / "dokumente"


def test_cli_ablegen_und_entfernen(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                   capsys: pytest.CaptureFixture[str]) -> None:
    from pakete import lege_paket

    from scanview_server import cli, db

    (tmp_path / "d").mkdir()
    (tmp_path / "s").mkdir()
    lege_paket(tmp_path / "d", "ost")
    for k, v in {"SCANVIEW_DATA": str(tmp_path / "d"), "SCANVIEW_STATE": str(tmp_path / "s"),
                 "SCANVIEW_ORIGIN": "https://x.test", "SCANVIEW_RP_ID": "x.test"}.items():
        monkeypatch.setenv(k, v)
    datei = tmp_path / "Lageplan.dxf"
    datei.write_bytes(DXF)
    assert cli.main(["dokument-ablegen", "--projekt", "ost", "--datei", str(datei)]) == 0
    conn = db.connect(tmp_path / "s" / "scanview.db")
    try:
        (r,) = conn.execute("SELECT * FROM dokumente").fetchall()
        assert (r["titel"], r["name"], r["typ"], r["erstellt_von"]) == (
            f"Dokument {r['id'][:8]}", "Lageplan.dxf", "dxf", None)
        (e,) = conn.execute("SELECT kanal, nutzer_id FROM ereignisse"
                            " WHERE art='dokument.abgelegt'").fetchall()
        assert (e["kanal"], e["nutzer_id"]) == ("cli", None)
    finally:
        conn.close()
    assert (tmp_path / "s" / "dokumente" / "ost" / f"{r['sha256']}.dxf").is_file()
    # Ungültiges: unbekanntes Projekt, falscher Typ, Symlink als Quelle, unbekanntes Dokument.
    html = tmp_path / "x.dxf"
    html.write_bytes(b"<html></html>")
    link = tmp_path / "link.dxf"
    link.symlink_to(datei)
    assert cli.main(["dokument-ablegen", "--projekt", "kirche", "--datei", str(datei)]) == 2
    assert cli.main(["dokument-ablegen", "--projekt", "ost", "--datei", str(html)]) == 2
    assert cli.main(["dokument-ablegen", "--projekt", "ost", "--datei", str(link)]) == 2
    assert cli.main(["dokument-entfernen", "--projekt", "ost", "--dokument", "0" * 32]) == 2
    assert cli.main(["dokument-entfernen", "--projekt", "ost", "--dokument", r["id"]]) == 0
    assert list((tmp_path / "s" / "dokumente" / "ost").iterdir()) == []
    assert "entfernt" in capsys.readouterr().out


# --- Last, Platz, Reste, Wettläufe (Prüfbefunde) --------------------------------------------------

def _plaetze_frei() -> int:
    """Wie viele Upload-Plätze sind frei? (belegt und gibt sofort wieder frei)"""
    n = 0
    while dokumente._plaetze.acquire(blocking=False):
        n += 1
    for _ in range(n):
        dokumente._plaetze.release()
    return n


def test_hoechstens_parallel_uploads_sonst_429(welt: Welt) -> None:  # noqa: F811
    for _ in range(dokumente.PARALLEL):
        assert dokumente._plaetze.acquire(blocking=False)
    try:
        r = welt.c["leitung"].post(DOK, content=PDF,
                                   headers={**csrf(), "Content-Type": "application/pdf"})
        assert r.status_code == 429
        assert r.json()["fehler"] == dokumente.BELEGT
        assert r.json()["code"] == "zu_viele_anfragen"
        # Rechte vor Platz: ein Bearbeiter bekommt weiter 403, nicht 429.
        assert _hoch(welt.c["bear"], PDF, "application/pdf")[0] == 403
    finally:
        for _ in range(dokumente.PARALLEL):
            dokumente._plaetze.release()
    assert _dateien(welt) == []
    # Jeder Ausgang gibt den Platz frei: 415, 422 (leer), 201.
    assert _hoch(welt.c["leitung"], b"<html>", "application/octet-stream")[0] == 415
    assert _hoch(welt.c["leitung"], b"", "application/pdf")[0] == 422
    assert _hoch(welt.c["leitung"], PDF, "application/pdf")[0] == 201
    assert _plaetze_frei() == dokumente.PARALLEL


async def _strom(stuecke: list[bytes], zwischendurch: dict[int, object] | None = None):  # type: ignore[no-untyped-def]
    """Körper in Stücken, wie ihn der Webdienst liest (TestClient fasst den Körper zusammen);
    `zwischendurch[i]` wird vor Stück i aufgerufen."""
    for i, s in enumerate(stuecke):
        if zwischendurch and i in zwischendurch:
            zwischendurch[i]()  # type: ignore[operator]
        yield s


def test_reserve_waehrend_des_schreibens_bricht_ab(tmp_path: Path, platte: Platte,
                                                   monkeypatch: pytest.MonkeyPatch) -> None:
    import asyncio

    monkeypatch.setattr(dokumente, "BLOCK_BYTES", 16)
    ordner = dokumente.projektordner(tmp_path / "dokumente", "ost")

    def voll() -> None:
        platte.frei = 0  # die Platte läuft während des Uploads voll

    stuecke = [PDF[:20], PDF[20:40], PDF[40:]]
    with pytest.raises(dokumente.DokumentFehler) as f:
        asyncio.run(dokumente.empfangen(_strom(stuecke, {1: voll}), ordner))
    assert f.value.status == 507 and str(f.value) == dokumente.PLATZ
    assert list(ordner.iterdir()) == []  # kein .eingang-Rest
    # Mit genug Platz geht derselbe Strom durch.
    platte.frei = Platte.GESAMT // 2
    e = asyncio.run(dokumente.empfangen(_strom(stuecke), ordner))
    assert e.tmp.read_bytes() == PDF


def test_reserve_waehrend_des_schreibens_ueber_die_api(welt: Welt, platte: Platte,  # noqa: F811
                                                      monkeypatch: pytest.MonkeyPatch) -> None:
    # Vorab-Prüfung besteht, erst der Schreibblock sieht die volle Platte: 507, nichts bleibt.
    echt = dokumente.reserve_pruefen

    def reserve(ordner: Path) -> None:
        platte.frei = 0
        echt(ordner)

    monkeypatch.setattr(dokumente, "reserve_pruefen", reserve)
    r = welt.c["leitung"].post(DOK, content=PDF,
                               headers={**csrf(), "Content-Type": "application/pdf"})
    assert r.status_code == 507 and r.json()["fehler"] == dokumente.PLATZ
    assert welt.sql("SELECT COUNT(*) FROM dokumente")[0][0] == 0
    assert _dateien(welt) == []
    assert _plaetze_frei() == dokumente.PARALLEL


def test_schreiben_blockweise_im_threadpool_und_vollstaendig(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import asyncio
    import hashlib
    import threading

    monkeypatch.setattr(dokumente, "BLOCK_BYTES", 32)
    bloecke: list[tuple[int, bool]] = []
    echt_block = dokumente._block
    haupt = threading.get_ident()

    def block(fd: int, h: object, daten: bytes, ordner: Path) -> None:
        bloecke.append((len(daten), threading.get_ident() != haupt))
        echt_block(fd, h, daten, ordner)

    monkeypatch.setattr(dokumente, "_block", block)
    # os.write darf kürzer schreiben: höchstens 7 Bytes je Aufruf, die Datei bleibt vollständig.
    echt_write = os.write
    monkeypatch.setattr(dokumente.os, "write", lambda fd, b: echt_write(fd, bytes(b)[:7]))
    inhalt = PDF + b"q" * 200
    stuecke = [inhalt[i:i + 20] for i in range(0, len(inhalt), 20)]
    ordner = dokumente.projektordner(tmp_path / "dokumente", "ost")
    e = asyncio.run(dokumente.empfangen(_strom(stuecke), ordner))
    assert len(bloecke) > 1 and sum(n for n, _ in bloecke) == len(inhalt)
    assert all(n >= 32 for n, _ in bloecke[:-1])  # gesammelt, nicht je Stück
    assert all(im_pool for _, im_pool in bloecke)  # nie in der Ereignisschleife
    assert e.tmp.read_bytes() == inhalt and e.groesse == len(inhalt)
    assert e.sha256 == hashlib.sha256(inhalt).hexdigest() and e.kopf == inhalt[:4096]


def test_verwaiste_eingaenge_werden_aufgeraeumt(welt: Welt, tmp_path: Path) -> None:  # noqa: F811
    import time

    ordner = dokumente.projektordner(_wurzel(welt), "ost")
    alt, frisch = ordner / ".eingang-0123456789abcdef", ordner / ".eingang-fedcba9876543210"
    alt_weg = ordner / ".entfernt-00112233445566aa"
    fremd = ordner / ".eingang-kein-hex"
    for f in (alt, frisch, alt_weg, fremd):
        f.write_bytes(b"x")
    vor_zwei_stunden = time.time() - 2 * 3600
    for f in (alt, alt_weg, fremd):
        os.utime(f, (vor_zwei_stunden, vor_zwei_stunden))
    ziel = tmp_path / "nicht-anfassen"
    ziel.write_bytes(b"x")
    link = ordner / ".eingang-aaaaaaaaaaaaaaaa"
    os.symlink(ziel, link)
    os.utime(link, (vor_zwei_stunden, vor_zwei_stunden), follow_symlinks=False)
    # Vor jedem Upload: nur alte, reguläre Reste mit genauem Namen verschwinden.
    assert _hoch(welt.c["leitung"], PDF, "application/pdf")[0] == 201
    assert not alt.exists() and not alt_weg.exists()
    assert frisch.exists() and fremd.exists() and link.is_symlink() and ziel.exists()
    # Beim Start: rekursiv über alle Projektordner, ohne Symlink-Ordner zu betreten.
    anderes = dokumente.projektordner(_wurzel(welt), "kirche")
    rest = anderes / ".eingang-1111111111111111"
    rest.write_bytes(b"x")
    os.utime(rest, (vor_zwei_stunden, vor_zwei_stunden))
    draussen = tmp_path / "draussen"
    draussen.mkdir()
    (draussen / ".eingang-2222222222222222").write_bytes(b"x")
    os.utime(draussen / ".eingang-2222222222222222", (vor_zwei_stunden, vor_zwei_stunden))
    os.symlink(draussen, _wurzel(welt) / "verlinkt")
    from scanview_server.web import create_app

    create_app(welt.client.app.state.settings)  # type: ignore[attr-defined]
    assert not rest.exists()
    assert (draussen / ".eingang-2222222222222222").exists()
    assert frisch.exists()


def test_entfernen_loescht_die_datei_unter_der_schreibsperre(
        welt: Welt, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    import sqlite3

    _, d = _hoch(welt.c["leitung"], PDF, "application/pdf")
    did = d["dokument"]["id"]
    gesperrt: list[bool] = []
    echt = dokumente.ablage_pfad

    def ablage_pfad(*a: object) -> Path | None:
        # Ein paralleles Ablegen (andere Verbindung) muss in diesem Moment warten.
        zweite = sqlite3.connect(_wurzel(welt).parent / "scanview.db", timeout=0,
                                 isolation_level=None)
        try:
            zweite.execute("BEGIN IMMEDIATE")
            zweite.execute("ROLLBACK")
            gesperrt.append(False)
        except sqlite3.OperationalError as f:
            gesperrt.append("locked" in str(f))
        finally:
            zweite.close()
        return echt(*a)  # type: ignore[arg-type]

    monkeypatch.setattr(dokumente, "ablage_pfad", ablage_pfad)
    assert welt.c["leitung"].delete(f"{DOK}/{did}", headers=csrf()).status_code == 204
    assert gesperrt == [True]
    assert _dateien(welt) == []
    # Dieselbe Datei gleich wieder ablegen: sie ist da und lädt.
    monkeypatch.setattr(dokumente, "ablage_pfad", echt)
    _, d2 = _hoch(welt.c["leitung"], PDF, "application/pdf")
    assert welt.c["leitung"].get(f"{DOK}/{d2['dokument']['id']}").content == PDF


def test_ablegen_scheitert_raeumt_unter_der_sperre_auf(
        welt: Welt, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    from scanview_server import protokoll

    echt = protokoll.ereignis

    def kaputt(conn: object, **kw: object) -> None:
        if kw.get("art") == "dokument.abgelegt":
            raise RuntimeError("synthetischer Datenbankfehler")
        echt(conn, **kw)  # type: ignore[arg-type]

    # Ohne andere Nutzerin der Datei: Datei weg (die eigene, zurückgerollte Zeile zählt nicht).
    monkeypatch.setattr(protokoll, "ereignis", kaputt)
    with pytest.raises(RuntimeError):
        _hoch(welt.c["leitung"], PDF, "application/pdf")
    assert _dateien(welt) == []
    # Nutzt eine bestehende Zeile dieselbe Datei, bleibt sie liegen und lädt weiter.
    monkeypatch.setattr(protokoll, "ereignis", echt)
    _, d = _hoch(welt.c["leitung"], PDF, "application/pdf")
    monkeypatch.setattr(protokoll, "ereignis", kaputt)
    with pytest.raises(RuntimeError):
        _hoch(welt.c["leitung"], PDF, "application/pdf")
    assert len(_dateien(welt)) == 1
    assert welt.c["leitung"].get(f"{DOK}/{d['dokument']['id']}").content == PDF
    assert _plaetze_frei() == dokumente.PARALLEL


def test_entfernen_alter_datei_ueberlebt_paralleles_aufraeumen(
        welt: Welt, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    import time

    _, d = _hoch(welt.c["leitung"], PDF, "application/pdf")
    (datei,) = _dateien(welt)
    vor_zwei_stunden = time.time() - 2 * 3600
    os.utime(datei, (vor_zwei_stunden, vor_zwei_stunden))  # altes Dokument
    gesehen: list[bool] = []
    echt = dokumente._weg

    def weg(pfad: Path) -> None:
        if pfad.name.startswith(".entfernt-"):
            # Ein paralleler Upload räumt genau jetzt auf: die beiseitegelegte Datei bleibt.
            dokumente.eingaenge_aufraeumen(pfad.parent)
            gesehen.append(pfad.exists())
        echt(pfad)

    monkeypatch.setattr(dokumente, "_weg", weg)
    r = welt.c["leitung"].delete(f"{DOK}/{d['dokument']['id']}", headers=csrf())
    assert r.status_code == 204
    assert gesehen == [True]
    assert _dateien(welt) == []


# --- COMMIT scheitert / Laden während des Entfernens (Review-Befunde) ----------------------------

class _CommitRolltZurueck:
    """Verbindung, deren COMMIT scheitert, nachdem SQLite schon zurückgerollt hat (etwa volle
    Platte oder E/A-Fehler); alles andere geht an die echte Verbindung."""

    def __init__(self, conn: object) -> None:
        self._conn = conn
        self.gescheitert = 0

    def execute(self, sql: str, *werte: object) -> object:
        if sql == "COMMIT" and not self.gescheitert:
            self.gescheitert += 1
            self._conn.execute("ROLLBACK")  # type: ignore[attr-defined]
            raise sqlite3.OperationalError("disk I/O error (synthetisch)")
        return self._conn.execute(sql, *werte)  # type: ignore[attr-defined]

    def __getattr__(self, name: str) -> object:
        return getattr(self._conn, name)


@pytest.mark.parametrize("fall", ["offen", "zurueckgerollt"])
@pytest.mark.parametrize("schon_da", [False, True])
def test_commit_scheitert_laesst_keine_verwaiste_datei(
        welt: Welt, monkeypatch: pytest.MonkeyPatch, fall: str, schon_da: bool) -> None:  # noqa: F811
    import asyncio

    vorhanden = None
    if schon_da:  # Kontrolle: eine aktive Zeile nutzt dieselbe Datei, sie bleibt und lädt
        vorhanden = _hoch(welt.c["leitung"], PDF, "application/pdf")[1]["dokument"]["id"]
    ordner = dokumente.projektordner(_wurzel(welt), "ost")
    e = asyncio.run(dokumente.empfangen(_strom([PDF]), ordner))
    conn = welt.conn()
    nutzer_id = welt.id["leitung"]
    if fall == "offen":
        # Echter Fehler im COMMIT: verzögerte Fremdschlüssel prüft SQLite erst dort und lässt
        # die Transaktion dann offen. Unbekannte Nutzerin = verletzter Fremdschlüssel.
        echt = dokumente.grenzen_pruefen

        def mit_verzug(c: sqlite3.Connection, *a: object) -> None:
            c.execute("PRAGMA defer_foreign_keys=ON")
            echt(c, *a)  # type: ignore[arg-type]

        monkeypatch.setattr(dokumente, "grenzen_pruefen", mit_verzug)
        nutzer_id, verbindung = 999_999, conn
    else:
        verbindung = _CommitRolltZurueck(conn)  # type: ignore[assignment]
    try:
        with pytest.raises(sqlite3.Error):
            dokumente.ablegen(verbindung, _wurzel(welt), "ost", e, "pdf", titel=None, name=None,  # type: ignore[arg-type]
                              quote=10**9, nutzer_id=nutzer_id, kanal="api", token_name=None,
                              now=1)
        assert not conn.in_transaction  # Verbindung wieder benutzbar
        n = conn.execute("SELECT COUNT(*) FROM dokumente WHERE entfernt_am IS NULL").fetchone()[0]
    finally:
        conn.close()
    assert not e.tmp.exists()
    if schon_da:
        assert n == 1 and len(_dateien(welt)) == 1
        assert welt.c["leitung"].get(f"{DOK}/{vorhanden}").content == PDF
    else:
        assert n == 0 and _dateien(welt) == []


def test_laden_waehrend_entfernen_liefert_ganze_datei(
        welt: Welt, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    from scanview_server import lesezugriff

    _, d = _hoch(welt.c["leitung"], PDF, "application/pdf")
    did = d["dokument"]["id"]
    echt = lesezugriff.erfasse_anfrage

    def entfernt_dazwischen(*a: object, **kw: object) -> None:
        # Nach dem Prüfen, vor dem Senden: ein paralleles Entfernen löscht die Datei.
        for f in _dateien(welt):
            f.unlink()
        echt(*a, **kw)  # type: ignore[arg-type]

    monkeypatch.setattr(lesezugriff, "erfasse_anfrage", entfernt_dazwischen)
    r = welt.c["leitung"].get(f"{DOK}/{did}")
    assert r.status_code == 200 and r.content == PDF
    assert r.headers["content-length"] == str(len(PDF))
    assert r.headers["content-disposition"].startswith("attachment")
    # Jetzt ist sie weg: 404 statt 500.
    monkeypatch.setattr(lesezugriff, "erfasse_anfrage", echt)
    assert welt.c["leitung"].get(f"{DOK}/{did}").status_code == 404


def test_laden_mit_bereich_und_ohne_deskriptorleck(welt: Welt) -> None:  # noqa: F811
    _, d = _hoch(welt.c["leitung"], PDF, "application/pdf")
    url = f"{DOK}/{d['dokument']['id']}"
    vorher = len(os.listdir("/proc/self/fd"))
    for _ in range(5):
        r = welt.c["leitung"].get(url, headers={"Range": "bytes=0-7"})
        assert r.status_code == 206 and r.content == PDF[:8]
        assert welt.c["leitung"].get(url).content == PDF
    assert len(os.listdir("/proc/self/fd")) <= vorher


def test_laden_symlink_statt_datei_ist_404(welt: Welt, tmp_path: Path) -> None:  # noqa: F811
    _, d = _hoch(welt.c["leitung"], PDF, "application/pdf")
    (datei,) = _dateien(welt)
    fremd = tmp_path / "fremd.pdf"
    fremd.write_bytes(PDF)
    datei.unlink()
    os.symlink(fremd, datei)
    assert welt.c["leitung"].get(f"{DOK}/{d['dokument']['id']}").status_code == 404
