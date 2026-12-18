"""Historische Messdaten direkt aus der DB (ohne heutige Eingangsprüfung) lesen/exportieren."""
from __future__ import annotations

import json
from typing import Any

import pytest
from jobswelt import Welt, welt  # noqa: F401 — gemeinsame Rollen-/Paket-Fixture
from pydantic import TypeAdapter
from test_winkel_geojson import direkt  # noqa: F401 — direkte Route-/DB-Fixture

from scanview_server import api_modelle, inhalte

ALT = {
    "distance": [[100000001, 0, 0], [100000004, 4, 0]],
    "polyline": [[0, 0, 0], [3, 0, 0], [3, 4, 0]],
    "area": [[0, 0, 0], [3, 0, 0], [3, 4, 0]],
    "height": [[0, 0, 0], [0, 0, 3]],
    "angle": [[1, 0, 0], [0, 0, 0], [0, 1, 0]],
}


@pytest.mark.parametrize("kind", ALT)
def test_altmodell_ohne_neue_metadaten(kind: str) -> None:
    daten = {"kind": kind, "points": ALT[kind]}
    adapter = TypeAdapter(api_modelle.Messdaten)
    gelesen = adapter.validate_python(daten)
    assert gelesen.model_dump(exclude_unset=True) == daten
    kaputt = {**daten, "points": "keine Koordinaten"}
    with pytest.raises(ValueError):
        adapter.validate_python(kaputt)


@pytest.mark.parametrize("kind", ALT)
def test_altdaten_bleiben_lesbar_und_exportierbar(welt: Welt, kind: str) -> None:  # noqa: F811 — Fixture
    daten: dict[str, Any] = {"kind": kind, "points": ALT[kind]}
    with welt.conn() as conn:
        conn.execute("INSERT INTO messungen (project_id, id, daten, erstellt_am, geaendert_am) "
                     "VALUES ('ost', ?, ?, 1, 1)", (f"M-{kind}", json.dumps(daten)))
    c = welt.token("leitung")
    basis = "/api/v1/projekte/ost"
    r = c.get(basis + "/messungen")
    assert r.status_code == 200
    api_modelle.MessungListe.model_validate(r.json())
    assert r.json()["messungen"][0]["daten"] == daten
    for name in ("export.json", "export.csv", "export.geojson", "maengelliste.xlsx"):
        r = c.get(basis + "/" + name)
        assert r.status_code == 200 and r.content, (name, r.text)
    if kind == "distance":
        # Die heutige Schreibprüfung würde diese Koordinaten ablehnen. Lesen muss sie erhalten.
        with pytest.raises(inhalte.Ungueltig):
            inhalte.messung_pruefen(daten)


@pytest.mark.parametrize("kind", ALT)
def test_altbestand_direkt_lesen_und_alle_exporte(direkt, kind):  # noqa: F811 — Fixture
    from scanview_server import routen_export, routen_inhalte

    conn, anfragen, _ = direkt
    daten = {"kind": kind, "points": ALT[kind]}
    conn.execute("INSERT INTO messungen (project_id, id, daten, erstellt_am, geaendert_am) "
                 "VALUES ('probe', ?, ?, 1, 1)", (f"M-{kind}", json.dumps(daten)))
    lesen = next(r.endpoint for r in routen_inhalte.router.routes
                 if r.operation_id == "messungen_lesen")
    r = lesen("probe", anfragen["bearbeiter"], False, conn)
    gelesen = json.loads(r.body)
    api_modelle.MessungListe.model_validate(gelesen)
    assert gelesen["messungen"][0]["daten"] == daten
    for exportieren in (routen_export.export_json, routen_export.export_csv,
                        routen_export.export_geojson, routen_export.maengelliste_xlsx):
        antwort = exportieren("probe", anfragen["bearbeiter"], conn)
        assert antwort.status_code == 200 and antwort.body
