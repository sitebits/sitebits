"""Genauigkeit je Ebene (F15): dieselben Fälle wie web/tests/genauigkeit.test.ts, dazu die
Weitergabe in Karte, CSV, JSON, Mängelliste und Git-Export."""

import csv
import io
import json
import zipfile
from typing import Any

from fadenwelt import BASIS, Welt, welt  # noqa: F401  (Fixture)
from fastapi.testclient import TestClient
from pakete import lege_paket

from scanview_server import export, genauigkeit, gitexport, maengelliste
from scanview_server.inhalte import Eintrag
from scanview_server.katalog import Katalog
from scanview_server.routen_api import karte_json

PILOT: dict[str, Any] = {
    "formatVersion": 1,
    "absolute": {"status": "adjustedOnly", "controlResiduals": None,
                 "cameraGroups": [{"name": "Nadir", "n": 900}]},
    "scale": {"status": "set", "setFrom": ["A-B Laser"]},
    "points": [],
    "distances": [{"name": "A-B Laser", "role": "control", "errorPct": 0}],
    "source": {"software": "Photogrammetrie-Werkzeug", "version": "2.1.3",
               "created": "2026-10-11T07:00:00Z", "projectSha256": "ab" * 32, "crs": "EPSG:25833"},
    "report": {"filename": "report.pdf", "sha256": "cd" * 32},
}
PASS = {"n": 6, "rmse": {"x": 0.01, "y": 0.01, "z": 0.01}, "max": {"xy": 0.02, "z": 0.01}}
GEPRUEFT: dict[str, Any] = {
    **PILOT,
    "absolute": {"status": "checked", "n": 4, "rmse": {"x": 0.03, "y": 0.04, "z": 0.021},
                 "max": {"xy": 0.08, "z": 0.04}, "withoutEstimate": 0, "controlResiduals": PASS},
    "scale": {"status": "checked", "n": 1, "maxErrorPct": 0.05, "toleranceFactor": 3,
              "setFrom": ["A-B Laser"]},
    "distances": [*PILOT["distances"], {"name": "C-D", "role": "check", "errorPct": 0.05}],
    "report": None,
}


def test_pilot_gesetzt_und_nur_gnss_ohne_plusminus() -> None:
    z = genauigkeit.panel_zeilen(PILOT)
    assert z == [
        "Lage nicht unabhängig geprüft (nur Drohnen-GNSS)",
        "Maßstab aus 1 Strecke gesetzt (A-B Laser), nicht geprüft",
        "Quelle: Photogrammetrie-Werkzeug 2.1.3, 2026-10-11, Projekt abababab…",
        "Bericht: report.pdf (SHA-256 cdcdcdcd…)",
    ]
    assert "±" not in " ".join(z) and "RMSE" not in " ".join(z)


def test_kontrollpunkte_und_kontrollstrecke() -> None:
    assert genauigkeit.panel_zeilen(GEPRUEFT)[:2] == [
        "Lage geprüft an 4 Kontrollpunkten: RMSE Lage 5 cm, Höhe 2,1 cm (max. 8 cm / 4 cm)",
        "Maßstab geprüft: +0,05 % an 1 Kontrollstrecke",
    ]
    assert genauigkeit.messhinweise(GEPRUEFT) == ["Maßstab geprüft: +0,05 % an 1 Kontrollstrecke"]


def test_passpunkte_abweichung_und_kein_nachweis() -> None:
    pass_ = {**PILOT, "absolute": {"status": "adjustedOnly", "controlResiduals": PASS}}
    assert genauigkeit.panel_zeilen(pass_)[0] == (
        "Lage nicht unabhängig geprüft (nur Ausgleichsresiduen an 6 Passpunkten)")
    ab = {**GEPRUEFT, "scale": {"status": "deviates", "n": 2, "maxErrorPct": 0.4}}
    assert genauigkeit.panel_zeilen(ab)[1] == "Maßstab weicht ab: max. 0,40 % an 2 Kontrollstrecken"
    assert genauigkeit.panel_zeilen(None) == ["kein Genauigkeitsnachweis"]
    # Unlesbar zählt hier als fehlend (der Viewer lehnt das Paket ab, der Dienst läuft weiter).
    assert genauigkeit.panel_zeilen({**GEPRUEFT, "absolute": {"status": "checked"}}) == [
        "kein Genauigkeitsnachweis"]


def _ebenen() -> tuple[genauigkeit.EbeneGenauigkeit, ...]:
    return genauigkeit.ebenen([
        {"id": "w", "kind": "pointcloud", "title": "Wolke",
         "provenance": {"kind": "photogrammetry", "interpolated": False, "scaleVerified": True,
                        "scaleSource": "A-B Laser", "accuracy": PILOT}},
        {"id": "m", "kind": "mesh", "title": "",
         "provenance": {"kind": "photogrammetry", "interpolated": True, "scaleVerified": False,
                        "scaleSource": "unit:cli"}},
        {"id": "p", "kind": "panoramas"},
    ])


def test_ebenen_und_messhinweise_wie_viewer() -> None:
    e = _ebenen()
    assert [(g.id, g.titel, g.art) for g in e] == [("w", "Wolke", "pointcloud"), ("m", "m", "mesh")]
    assert e[1].zeilen == ("kein Genauigkeitsnachweis",)
    assert e[1].hinweise == ("Modellmaß — Maßstab nicht belegt (Quelle: unit:cli)",
                             "Modelloberfläche (teils interpoliert)")
    je = {g.id: g.hinweise for g in e}
    w = {"source": "pointcloud", "layerId": "w"}
    quellen = [w, w, None]
    assert genauigkeit.mess_hinweis(quellen, je) == (
        "Maßstab aus 1 Strecke gesetzt (A-B Laser), nicht geprüft · "
        "Lage nicht unabhängig geprüft (nur Drohnen-GNSS)")
    assert genauigkeit.mess_hinweis(None, je) == ""


def test_modellmass_aus_mehreren_ebenen_eine_meldung() -> None:
    je = {
        "a": ("Modellmaß — Maßstab nicht belegt (Quelle: unit:file)",),
        "b": ("Modellmaß — Maßstab nicht belegt (Quelle: unit:cli)",
              "Modelloberfläche (teils interpoliert)"),
    }
    quellen = [{"layerId": "a"}, {"layerId": "b"}, {"layerId": "a"}]
    assert genauigkeit.mess_hinweis(quellen, je) == (
        "Modellmaß — Maßstab nicht belegt (Quelle: unit:file, unit:cli) · "
        "Modelloberfläche (teils interpoliert)")


def _messung() -> Eintrag:
    daten = {"kind": "distance", "points": [[0, 0, 0], [3, 4, 0]],
             "pointSources": [{"source": "pointcloud", "layerId": "w"}] * 2}
    return Eintrag(id="M-1", daten=daten, version=1, paket_revision=1, erstellt_von=None,
                   erstellt_am=0, geaendert_von=None, geaendert_von_name="A", geaendert_am=0)


def test_csv_spalte_hinweis_und_json() -> None:
    e = _ebenen()
    text = export.csv_text([], [_messung()], hinweise={g.id: g.hinweise for g in e})
    zeilen = list(csv.reader(io.StringIO(text.lstrip("﻿")), delimiter=";"))
    assert zeilen[0][-1] == "Hinweis" and len(zeilen[1]) == len(zeilen[0])
    assert zeilen[1][-1].startswith("Maßstab aus 1 Strecke gesetzt")
    j = export.json_export("p", 1, "T", "", [], [_messung()], 0, ebenen=e)
    assert j["genauigkeit"][0] == {
        "ebene": "w", "titel": "Wolke", "art": "pointcloud", "zeilen": list(e[0].zeilen),
        "nachweis": {"lage": {"status": "adjustedOnly"},
                     "massstab": {"status": "set", "setFrom": ["A-B Laser"]}}}
    assert j["genauigkeit"][1]["nachweis"] is None


def test_nachweis_kennzahlen_nur_bei_kontrollpunkten() -> None:
    (g,) = genauigkeit.ebenen([{"id": "w", "kind": "pointcloud",
                                "provenance": {"accuracy": GEPRUEFT}}])
    assert g.werte == {"lage": {"status": "checked", "n": 4, "rmse": GEPRUEFT["absolute"]["rmse"],
                                "max": GEPRUEFT["absolute"]["max"]},
                       "massstab": {"status": "checked", "n": 1, "maxErrorPct": 0.05,
                                    "setFrom": ["A-B Laser"]}}


def test_maengelliste_nennt_genauigkeit_in_zeile_1() -> None:
    daten = maengelliste.xlsx([], "T", 1, 0, genauigkeit="Lage nicht unabhängig geprüft")
    with zipfile.ZipFile(io.BytesIO(daten)) as z:
        blatt = z.read("xl/worksheets/sheet1.xml").decode()
    assert "Genauigkeit" in blatt and "Lage nicht unabhängig geprüft" in blatt
    ohne = maengelliste.xlsx([], "T", 1, 0)
    with zipfile.ZipFile(io.BytesIO(ohne)) as z:
        assert "Genauigkeit" not in z.read("xl/worksheets/sheet1.xml").decode()


def test_katalog_karte_und_gitexport(client: TestClient) -> None:
    settings = client.app.state.settings  # type: ignore[attr-defined]
    d = lege_paket(settings.data_dir, "pilot")
    m = json.loads((d / "project.json").read_text())
    m["layers"][0]["provenance"] = {"kind": "photogrammetry", "interpolated": False,
                                    "scaleVerified": True, "scaleSource": "A-B",
                                    "accuracy": PILOT}
    (d / "project.json").write_text(json.dumps(m))
    k = Katalog(settings.data_dir)
    k.laden()
    karte = k.get("pilot")
    assert karte is not None and karte.genauigkeit[0].zeilen[0].startswith("Lage nicht unabhängig")
    assert karte_json(karte, None, "admin")["genauigkeit"][0]["art"] == "pointcloud"
    datei = gitexport._genauigkeit_datei(k, "pilot")
    assert datei is not None
    assert json.loads(datei)["ebenen"][0]["ebene"] == "punkte"
    assert gitexport._genauigkeit_datei(k, "gibt-es-nicht") is None
    assert gitexport._genauigkeit_datei(None, "pilot") is None


def test_projektroute_liefert_genauigkeit(welt: Welt) -> None:  # noqa: F811 — Fixture
    """Über HTTP wie für MCP `projekt_lesen` (reicht die Antwort unverändert durch)."""
    d = welt.c["bear"].app.state.settings.data_dir / "ost"  # type: ignore[attr-defined]
    m = json.loads((d / "project.json").read_text())
    m["layers"][0]["provenance"] = {"kind": "photogrammetry", "interpolated": False,
                                    "scaleVerified": True, "scaleSource": "A-B",
                                    "accuracy": GEPRUEFT}
    (d / "project.json").write_text(json.dumps(m))
    welt.c["bear"].app.state.katalog.laden()  # type: ignore[attr-defined]
    karte = welt.c["bear"].get(BASIS).json()
    assert karte["genauigkeit"][0]["nachweis"]["lage"]["n"] == 4
    assert karte["einheit"] == "[m, lokal]"  # Testpaket ohne Koordinatensystem
    assert karte["genauigkeit"][0]["zeilen"][1] == "Maßstab geprüft: +0,05 % an 1 Kontrollstrecke"


def test_maengelliste_kurztext_je_ebene_wenn_verschieden() -> None:
    from scanview_server.katalog import Karte
    from scanview_server.routen_export import _genauigkeit_kurz

    e = _ebenen()
    karte = Karte(id="p", titel="P", punkte=None, standpunkte=None, ausdehnung=None, crs="lokal",
                  scandatum=None, groesse_bytes=0, draufsicht=False, genauigkeit=e)
    assert _genauigkeit_kurz(karte) == (
        "Wolke: Lage nicht unabhängig geprüft (nur Drohnen-GNSS) · Maßstab aus 1 Strecke gesetzt "
        "(A-B Laser), nicht geprüft | m: kein Genauigkeitsnachweis")
    gleich = Karte(**{**karte.__dict__, "genauigkeit": (e[0], e[0])})
    assert _genauigkeit_kurz(gleich).startswith("Lage nicht unabhängig")


def test_gekacheltes_mesh_zaehlt_wie_ein_mesh() -> None:
    """Der Viewer meldet Messungen auf Kacheln als Quelle „mesh“ mit der ID der `mesh-tiles`-Ebene:
    Genauigkeit und Messhinweise (Exporte, API) müssen diese Ebene kennen."""
    e = genauigkeit.ebenen([
        {"id": "k", "kind": "mesh-tiles", "title": "Kacheln", "format": "3dtiles",
         "provenance": {"kind": "photogrammetry", "interpolated": True, "scaleVerified": False,
                        "scaleSource": "unit:cli"}},
    ])
    assert [(g.id, g.art) for g in e] == [("k", "mesh-tiles")]
    assert e[0].zeilen == ("kein Genauigkeitsnachweis",)
    assert e[0].hinweise == ("Modellmaß — Maßstab nicht belegt (Quelle: unit:cli)",
                             "Modelloberfläche (teils interpoliert)")
    je = {g.id: g.hinweise for g in e}
    assert genauigkeit.mess_hinweis([{"source": "mesh", "layerId": "k"}], je) == (
        "Modellmaß — Maßstab nicht belegt (Quelle: unit:cli)"
        " · Modelloberfläche (teils interpoliert)")


def test_planmodell_ist_nie_bestandsmass() -> None:
    """Planmodell (`provenance.kind: design`, ADR 0019): auch mit scaleVerified true und
    Genauigkeitsnachweis kein belegter Maßstab, keine Kennzahlen; der Hinweis steht an der
    Messung (Export-Spalte), wie pointSources.measurementNotes im Viewer."""
    e = genauigkeit.ebenen([
        {"id": "scan", "kind": "mesh", "title": "Scan",
         "provenance": {"kind": "scan", "interpolated": False, "scaleVerified": True,
                        "scaleSource": "scanner", "accuracy": GEPRUEFT}},
        {"id": "plan", "kind": "mesh", "title": "Entwurf",
         "provenance": {"kind": "design", "interpolated": False, "scaleVerified": True,
                        "scaleSource": "ifc", "accuracy": GEPRUEFT}},
    ])
    scan, plan = e
    assert scan.massstab_belegt and scan.werte is not None
    assert plan.zeilen == ("Planmodell – keine Messung",)  # noqa: RUF001 (Wortlaut wie im Viewer)
    assert plan.hinweise == (genauigkeit.PLANMODELL,)
    assert plan.werte is None and plan.massstab_belegt is False
    assert plan.als_json()["nachweis"] is None
    je = {g.id: g.hinweise for g in e}
    gemischt = [{"source": "mesh", "layerId": "scan"}, {"source": "mesh", "layerId": "plan"}]
    assert genauigkeit.mess_hinweis(gemischt, je).endswith(f" · {genauigkeit.PLANMODELL}")
    # Grundlage: ein Eckpunkt auf dem Planmodell ist eine Angabe aus dem Plan, keine Messung.
    nur_scan = {"points": [[0, 0, 0]], "pointSources": [gemischt[0]]}
    mit_plan = {"points": [[0, 0, 0], [1, 0, 0]], "pointSources": gemischt}
    assert genauigkeit.grundlage(nur_scan, "mensch", e, "web") == "gemessen"
    assert genauigkeit.grundlage(mit_plan, "mensch", e, "web") == "angegeben"
    poi = {"position": [1, 0, 0], "positionSource": gemischt[1]}
    assert genauigkeit.grundlage(poi, "mensch", e, "web") == "angegeben"


def test_aus_mesh_abgeleitete_wolke_nennt_interpolation() -> None:
    # wolke-aus-mesh: provenance.interpolated an einer Punktwolke, sichtbar wie beim Mesh.
    e = genauigkeit.ebenen([
        {"id": "a", "kind": "pointcloud", "title": "Abgeleitet",
         "provenance": {"kind": "other", "interpolated": True, "scaleVerified": False,
                        "scaleSource": "unit:cli"}},
        {"id": "g", "kind": "pointcloud", "title": "Gemessen",
         "provenance": {"kind": "scan", "interpolated": False, "scaleVerified": True,
                        "scaleSource": "scanner"}},
    ])
    assert e[0].hinweise == ("Modellmaß — Maßstab nicht belegt (Quelle: unit:cli)",
                             "Punktwolke aus Mesh abgeleitet (interpoliert)")
    assert e[1].hinweise == ()  # Gegenprobe: gemessene Wolke ohne Hinweis
    je = {g.id: g.hinweise for g in e}
    assert genauigkeit.mess_hinweis([{"source": "pointcloud", "layerId": "a"}], je) == (
        "Modellmaß — Maßstab nicht belegt (Quelle: unit:cli)"
        " · Punktwolke aus Mesh abgeleitet (interpoliert)")


def test_selbstbezug_im_mesh_framecheck_sichtbar() -> None:
    # add desselben Meshes nach wolke-aus-mesh: frameCheck.selfReference erscheint in den Zeilen
    # (Bericht, JSON-Export, paket_lesen), ohne die ersten beiden Zeilen (Kurztext) zu ändern.
    prov = {"kind": "photogrammetry", "interpolated": True, "scaleVerified": False,
            "scaleSource": "unit:cli"}
    fc = {"ok": True, "samples": 1000, "p50M": 0.0, "p95M": 0.001}
    e = genauigkeit.ebenen([
        {"id": "s", "kind": "mesh", "provenance": prov,
         "frameCheck": {**fc, "selfReference": True}},
        {"id": "f", "kind": "mesh", "provenance": prov, "frameCheck": fc},
    ])
    assert e[0].zeilen[-1] == genauigkeit.SELBSTBEZUG
    assert e[0].zeilen[:-1] == e[1].zeilen  # Gegenprobe: fremde Wolke ohne die Zeile
    assert genauigkeit.SELBSTBEZUG not in e[1].zeilen
    assert e[0].als_json()["zeilen"][-1] == genauigkeit.SELBSTBEZUG


def test_vr_hinweis_csv_paritaet_mit_viewer():
    import csv
    import io
    import json
    from pathlib import Path

    from scanview_server import export
    from scanview_server.inhalte import Eintrag

    f = json.loads((Path(__file__).parents[2] / "web/tests/fixtures/vr-paritaet.json").read_text())
    je = {e.id: e.hinweise for e in genauigkeit.ebenen(f["layers"])}
    assert genauigkeit.mess_hinweis(f["pointSources"], je, f["erfassung"]) == f["hinweisDe"]
    assert genauigkeit.mess_hinweis([], {}, f["erfassung"], "en") == f["hinweisEn"]
    daten = {"kind": "distance", "points": [[0, 0, 0], [3, 4, 0]],
             "pointSources": f["pointSources"], "erfassung": f["erfassung"]}
    e = Eintrag(id="M-vr", version=1, daten=daten, paket_revision=1,
                erstellt_von=None, erstellt_am=1, geaendert_von=None,
                geaendert_am=1, geaendert_von_name=None)
    text = export.csv_text([], [e], hinweise=je)
    zeile = next(csv.DictReader(io.StringIO(text.lstrip("\ufeff")), delimiter=";"))
    assert {k: zeile[k] for k in f["csv"]} == f["csv"]
    assert text.count("in VR gemessen") == 1
