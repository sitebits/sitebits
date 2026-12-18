"""Stabiler Vertrag: echte App, additive Beispiele und gezielte Vertragsbrüche."""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from scanview_server import api_vertrag as v
from scanview_server import messarten

ROOT = Path(__file__).resolve().parents[2]
SNAP = ROOT / "docs/public/api/v1-stabil.json"


def test_alle_operationen_markiert_und_stabiler_vertrag() -> None:
    schema = v.aktuell()
    v.kennzeichnung(schema)
    assert v.vergleichen(json.loads(SNAP.read_text()), v.schnappschuss(schema)) == []


def test_schnappschuss_ist_aktuell() -> None:
    assert v.schnappschuss(v.aktuell()) == json.loads(SNAP.read_text()), (
        "Stabilen Schnappschuss aktualisieren: cd server && uv run --locked python -m "
        "scanview_server.api_vertrag ../docs/public/api/v1-stabil.json --additiv-uebernehmen")


def test_optionale_antwort_erfordert_aktuellen_schnappschuss(
        monkeypatch: pytest.MonkeyPatch) -> None:
    schema = v.aktuell()
    schema["components"]["schemas"]["GeojsonFeature"]["properties"]["optional"] = {
        "type": "string"}
    monkeypatch.setattr(v, "aktuell", lambda: schema)
    test_alle_operationen_markiert_und_stabiler_vertrag()
    with pytest.raises(AssertionError, match="--additiv-uebernehmen"):
        test_schnappschuss_ist_aktuell()


@pytest.mark.parametrize("modell", ["GeojsonFeature", "GeojsonSammlung"])
@pytest.mark.parametrize("bedingung", [
    {"maxProperties": 1}, {"not": {"type": "null"}},
    {"anyOf": [{"type": "null"}]}, {"propertyNames": {"pattern": "^a$"}},
    {"properties": {"id": {"type": "integer"}}},
])
def test_properties_feld_ist_keine_sammlung(modell: str, bedingung: dict) -> None:
    alt = json.loads(SNAP.read_text())
    neu = copy.deepcopy(alt)
    neu["components"]["schemas"][modell]["properties"]["properties"].update(bedingung)
    fehler = v.vergleichen(alt, neu)
    assert any(f"/{modell}/properties/properties/{next(iter(bedingung))}" in f
               for f in fehler)


def test_schema_schluessel_als_feldnamen_bleiben_additiv() -> None:
    alt = {"type": "object", "properties": {"properties": {"type": "object"}}}
    neu = copy.deepcopy(alt)
    neu["properties"]["required"] = {"type": "string"}
    assert v.vergleichen(alt, neu) == []


def _messregeln_pruefen(schema: dict) -> None:
    modelle = schema["components"]["schemas"]
    for variante in modelle["Messung"]["properties"]["daten"]["oneOf"]:
        modell = modelle[variante["$ref"].rsplit("/", 1)[-1]]
        kind = modell["properties"]["kind"]["const"]
        _, lo, hi = messarten.MESSARTEN[kind]
        regel = f"{kind}: " + (f"genau {lo}" if lo == hi else f"{lo} bis {hi}") + " Punkte"
        for beschreibung in [modell.get("description", ""), *(
            modelle[name]["properties"]["daten"].get("description", "")
            for name in ("NeuIn", "AenderungIn")
        )]:
            assert regel in beschreibung
            if kind == "angle":
                assert "Scheitel ist der mittlere" in beschreibung


def test_messregeln_in_openapi_und_beschreibungen_nicht_im_vertrag() -> None:
    schema = v.aktuell()
    _messregeln_pruefen(schema)
    datei = json.loads((ROOT / "docs/public/api/openapi.json").read_text())
    _messregeln_pruefen(datei)
    vorher = v.schnappschuss(schema)
    for modell in ("StreckeDaten", "PolylinieDaten", "FlaecheDaten", "HoeheDaten",
                   "WinkelDaten", "NeuIn", "AenderungIn"):
        neu = copy.deepcopy(schema)
        node = neu["components"]["schemas"][modell]
        if modell in ("NeuIn", "AenderungIn"):
            node = node["properties"]["daten"]
        del node["description"]
        with pytest.raises(AssertionError):
            _messregeln_pruefen(neu)
        assert v.schnappschuss(neu) == vorher
        assert v.vergleichen(schema, neu) == []


def test_fehlende_kennzeichnung_und_praefix_fallen_auf() -> None:
    schema = v.aktuell()
    op = next(iter(next(iter(schema["paths"].values())).values()))
    op.pop("x-stabilitaet")
    with pytest.raises(ValueError, match="x-stabilitaet"):
        v.kennzeichnung(schema)
    op["x-stabilitaet"] = "experimentell"
    op["summary"] = "Ohne Präfix"
    with pytest.raises(ValueError, match="Präfix"):
        v.kennzeichnung(schema)


@pytest.mark.parametrize("bruch", ["feld", "pflicht", "typ", "route", "enum", "status",
                                    "stabilitaet", "parameter", "grenze"])
def test_negativproben_am_echten_schnappschuss(bruch: str) -> None:
    alt = json.loads(SNAP.read_text())
    neu = copy.deepcopy(alt)
    modell = neu["components"]["schemas"]["StreckeDaten"]
    pfade = neu["paths"]
    route = pfade["/api/v1/projekte/{pid}/messungen"]
    if bruch == "feld":
        del modell["properties"]["points"]
    elif bruch == "pflicht":
        neu["components"]["schemas"]["NeuIn"]["required"].append("id")
    elif bruch == "typ":
        modell["properties"]["points"]["type"] = "string"
    elif bruch == "route":
        del route["get"]
    elif bruch == "enum":
        modell["properties"]["kind"]["enum"] = []
    elif bruch == "status":
        del route["post"]["responses"]["201"]
    elif bruch == "stabilitaet":
        route["get"]["x-stabilitaet"] = "experimentell"
    elif bruch == "parameter":
        route["get"]["parameters"].append({"name": "neu", "in": "query", "required": True})
    else:
        modell["properties"]["points"]["maxItems"] = 2
    assert v.vergleichen(alt, neu), bruch


def test_additiv_und_erweiterbare_enums() -> None:
    alt = json.loads(SNAP.read_text())
    neu = copy.deepcopy(alt)
    neu["components"]["schemas"]["NeuIn"]["properties"]["optional"] = {"type": "string"}
    neu["paths"]["/api/v1/neu"] = {"get": {"x-stabilitaet": "stabil"}}
    assert v.vergleichen(alt, neu) == []
    enum = {"type": "string", "enum": ["a"], "x-erweiterbar": True}
    assert not v.vergleichen(enum, {**enum, "enum": ["a", "b"]})
    assert v.vergleichen({**enum, "x-erweiterbar": False},
                         {**enum, "x-erweiterbar": False, "enum": ["a", "b"]})


def test_schema_feldnamen_sind_keine_redaktion_und_versuche_nicht_eingefroren() -> None:
    snap = v.schnappschuss(v.aktuell())
    poi = snap["components"]["schemas"]["PoiDaten"]["properties"]
    assert "title" in poi and "erfassung" not in poi
    assert "erfassung" in v.aktuell()["components"]["schemas"]["PoiDaten"]["properties"]


def test_messarten_union_und_exportformat_entsprechen_code() -> None:
    schema = v.aktuell()
    modelle = schema["components"]["schemas"]
    union = modelle["Messung"]["properties"]["daten"]
    assert union["discriminator"]["propertyName"] == "kind" and union["x-erweiterbar"]
    arten = set()
    for variante in union["oneOf"]:
        kind = modelle[variante["$ref"].split("/")[-1]]["properties"]["kind"]
        assert kind["x-erweiterbar"]
        arten.update(kind["enum"])
    assert arten == messarten.MESSARTEN.keys()
    fmt = schema["paths"]["/api/v1/projekte/{pid}/export.json"]["get"]["x-exportformat"]
    assert fmt["x-erweiterbar"]
    for wert in fmt["enum"]:
        name = "maengelliste.xlsx" if wert == "xlsx" else f"export.{wert}"
        assert f"/api/v1/projekte/{{pid}}/{name}" in schema["paths"]


def test_skript_schreibt_nur_ausdruecklich_und_nicht_bei_bruch(tmp_path: Path) -> None:
    ziel = tmp_path / "snapshot.json"
    assert v.main([str(ziel)]) == 1 and not ziel.exists()
    assert v.main([str(ziel), "--additiv-uebernehmen"]) == 0
    alt = json.loads(ziel.read_text())
    alt["paths"]["/api/v1/entfernt"] = {"get": {"x-stabilitaet": "stabil"}}
    ziel.write_text(json.dumps(alt))
    vorher = ziel.read_bytes()
    assert v.main([str(ziel), "--additiv-uebernehmen"]) == 1
    assert ziel.read_bytes() == vorher


def test_neue_messart_nur_mit_neuem_diskriminator() -> None:
    alt = json.loads(SNAP.read_text())
    neu = copy.deepcopy(alt)
    schemas = neu["components"]["schemas"]
    union = schemas["Messung"]["properties"]["daten"]
    ref = "#/components/schemas/VolumenDaten"
    schemas["VolumenDaten"] = copy.deepcopy(schemas["StreckeDaten"])
    schemas["VolumenDaten"]["properties"]["kind"].update(const="volume", enum=["volume"])
    union["oneOf"].append({"$ref": ref})
    union["discriminator"]["mapping"]["volume"] = ref
    assert not v.vergleichen(alt, neu)
    schemas["VolumenDaten"]["properties"]["kind"]["const"] = "distance"
    assert v.vergleichen(alt, neu)
