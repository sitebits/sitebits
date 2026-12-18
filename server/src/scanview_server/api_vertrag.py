"""Konservativer additiver Vergleich des stabilen Vertrags, ohne Netz oder laufenden Dienst.

Unbekannte Schema-Änderungen werden abgelehnt. Beschreibungen sind kein Wire-Vertrag.
Der Schnappschuss enthält auch Sitzungs-/Auth-Routen der vollständigen OpenAPI.
"""
from __future__ import annotations

import argparse
import json
import tempfile
from pathlib import Path
from typing import Any

from .openapi_v1 import als_text, v1_schemas

METHODEN = frozenset({"get", "post", "put", "patch", "delete", "head", "options", "trace"})
REDAKTION = frozenset({"title", "summary", "description", "examples", "example", "deprecated",
                      "operationId", "tags", "externalDocs"})


def kennzeichnung(schema: dict[str, Any]) -> None:
    for pfad, ops in schema["paths"].items():
        for methode, op in ops.items():
            if methode not in METHODEN:
                continue
            if op.get("x-stabilitaet") not in ("stabil", "experimentell"):
                raise ValueError(f"{methode} {pfad}: x-stabilitaet fehlt/ungültig")
            if op["x-stabilitaet"] == "experimentell" and not op.get("summary", "").startswith(
                    "Experimentell:"):
                raise ValueError(f"{methode} {pfad}: Experimentell-Präfix fehlt")


def _bereinigen(wert: Any, *, sammlung: bool = False) -> Any:
    if isinstance(wert, list):
        return [_bereinigen(v) for v in wert]
    if not isinstance(wert, dict):
        return wert
    aus = {k: _bereinigen(v, sammlung=not sammlung and k in (
        "properties", "schemas", "content", "responses", "$defs"))
           for k, v in wert.items() if sammlung or k not in REDAKTION}
    if not sammlung and "properties" in aus:
        props = aus["properties"]
        weg = {k for k, v in props.items() if v.get("x-stabilitaet") == "experimentell"}
        aus["properties"] = {k: v for k, v in props.items() if k not in weg}
        if "required" in aus:
            aus["required"] = [k for k in aus["required"] if k not in weg]
    return aus


def schnappschuss(schema: dict[str, Any]) -> dict[str, Any]:
    kennzeichnung(schema)
    pfade = {}
    for pfad, ops in schema["paths"].items():
        stabil = {m: _bereinigen(op) for m, op in ops.items()
                  if m in METHODEN and op["x-stabilitaet"] == "stabil"}
        if stabil:
            for k in ("parameters", "$ref", "servers"):
                if k in ops:
                    stabil[k] = _bereinigen(ops[k])
            pfade[pfad] = stabil
    schemas = _bereinigen(schema.get("components", {}).get("schemas", {}), sammlung=True)
    return {"paths": pfade, "components": {
        "schemas": v1_schemas(pfade, schemas),
        "securitySchemes": schema.get("components", {}).get("securitySchemes", {}),
    }, "security": schema.get("security", [])}


def _unionen(wurzel: Any) -> list[str]:
    """Eine offene oneOf darf nur neue, disjunkte Diskriminatorwerte ergänzen.

    Eine zweite Variante für denselben kind würde bisher gültige Antworten ungültig machen.
    Deshalb reicht ein bloßer Mengenvergleich der Referenzen nicht.
    """
    fehler: list[str] = []
    if not isinstance(wurzel, dict):
        return fehler
    schemas = wurzel.get("components", {}).get("schemas", {})

    def besuchen(node: Any) -> None:
        if isinstance(node, list):
            for v in node:
                besuchen(v)
        elif isinstance(node, dict):
            if node.get("x-erweiterbar") and "oneOf" in node:
                diskr = node.get("discriminator", {})
                feld = diskr.get("propertyName")
                gesehen: dict[str, str] = {}
                for variante in node["oneOf"]:
                    ref = variante.get("$ref", "")
                    modell = schemas.get(ref.rsplit("/", 1)[-1], {})
                    wert = modell.get("properties", {}).get(feld, {}).get("const")
                    if (not isinstance(wert, str) or wert in gesehen
                            or feld not in modell.get("required", [])):
                        fehler.append("oneOf: kein eindeutiger erforderlicher Diskriminator")
                    else:
                        gesehen[wert] = ref
                if gesehen != diskr.get("mapping"):
                    fehler.append("oneOf: Diskriminator-Mapping passt nicht zu Varianten")
            for v in node.values():
                besuchen(v)

    besuchen(wurzel)
    return fehler


def vergleichen(alt: Any, neu: Any, ort: str = "", *, request: bool = False,
                sammlung: bool = False) -> list[str]:
    """Nur belegbar additive Änderungen zulassen; refs bleiben im Komponenten-Vertrag.

    Pflichtfelder: Requests dürfen lockerer werden, Antworten keine Garantien verlieren.
    Listen wie Parameter werden nach Identität verglichen, nicht nach Reihenfolge.
    """
    if not ort:
        alt, neu = _bereinigen(alt), _bereinigen(neu)
    fehler: list[str] = _unionen(neu) if not ort else []
    if isinstance(alt, dict) and isinstance(neu, dict):
        return fehler + _objekt_vergleichen(alt, neu, ort, request=request, sammlung=sammlung)
    if isinstance(alt, list) and isinstance(neu, list):
        if ort.endswith("/parameters"):
            return fehler + _parameter_vergleichen(alt, neu, ort)
        if len(alt) != len(neu):
            return [f"{ort}: Liste geändert"]
        for i, (a, n) in enumerate(zip(alt, neu, strict=True)):
            fehler += vergleichen(a, n, f"{ort}/{i}", request=request)
        return fehler
    return [] if type(alt) is type(neu) and alt == neu else [f"{ort}: Wert/Typ geändert"]


def _objekt_vergleichen(alt: dict[str, Any], neu: dict[str, Any], ort: str, *, request: bool,
                        sammlung: bool) -> list[str]:
    fehler: list[str] = []
    for k, v in alt.items():
        if k not in neu:
            fehler.append(f"{ort}/{k}: entfernt")
        else:
            fehler += _schluessel_vergleichen(k, v, neu[k], alt, ort, request=request,
                                              sammlung=sammlung)
    for k in neu.keys() - alt.keys():
        # Benannte Sammlungen dürfen wachsen; Schema-Schlüssel (z.B. pattern, maximum)
        # dagegen nicht stillschweigend den Vertrag einschränken.
        if not sammlung and k == "required":
            if neu[k]:
                fehler.append(f"{ort}/required: neue Pflichtfelder")
        elif not sammlung and not (ort.startswith("/paths/") and k in METHODEN):
            fehler.append(f"{ort}/{k}: neue Vertragsbedingung")
    return fehler


def _schluessel_vergleichen(k: str, v: Any, n: Any, alt: dict[str, Any], ort: str, *,
                            request: bool, sammlung: bool) -> list[str]:
    wo = f"{ort}/{k}"
    listen = isinstance(v, list) and isinstance(n, list)
    if not sammlung and k == "required" and listen:
        geaendert = bool(set(n) - set(v)) or (not request and bool(set(v) - set(n)))
        return [f"{wo}: Pflichtfelder geändert"] if geaendert else []
    if not sammlung and k == "enum" and listen:
        eng = any(x not in n for x in v) or (n != v and not alt.get("x-erweiterbar"))
        return [f"{wo}: Werteliste nicht additiv erweiterbar"] if eng else []
    if not sammlung and k in ("oneOf", "anyOf") and alt.get("x-erweiterbar"):
        return [] if all(x in n for x in v) else [f"{wo}: Variante entfernt/geändert"]
    return vergleichen(
        v, n, wo, request=request or (not sammlung and k == "requestBody"),
        sammlung=not sammlung and k in (
            "paths", "schemas", "properties", "responses", "mapping", "$defs"))


def _parameter_vergleichen(alt: list[Any], neu: list[Any], ort: str) -> list[str]:
    fehler: list[str] = []
    vorher = {(p["in"], p["name"]): p for p in alt}
    nachher = {(p["in"], p["name"]): p for p in neu}
    for key, p in vorher.items():
        if key not in nachher:
            fehler.append(f"{ort}/{key}: Parameter entfernt")
        else:
            fehler += vergleichen(p, nachher[key], f"{ort}/{key}", request=True)
    if any(p.get("required") for k, p in nachher.items() if k not in vorher):
        fehler.append(f"{ort}: neuer Pflichtparameter")
    return fehler


def aktuell() -> dict[str, Any]:
    from .config import Settings
    from .web import create_app

    with tempfile.TemporaryDirectory(prefix="sitebits-vertrag-") as tmp:
        root = Path(tmp)
        (root / "data").mkdir()
        (root / "state").mkdir()
        app = create_app(Settings(data_dir=root / "data", state_dir=root / "state",
                                  origin="https://beispiel.invalid", rp_id="beispiel.invalid",
                                  rp_name="siteBits"))
        return app.openapi()


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("ziel", type=Path)
    p.add_argument("--additiv-uebernehmen", action="store_true",
                   help="ausdrücklich initialisieren oder additive Änderungen übernehmen")
    args = p.parse_args(argv)
    neu = schnappschuss(aktuell())
    if args.ziel.exists():
        fehler = vergleichen(json.loads(args.ziel.read_text()), neu)
        if fehler:
            print("Brechende Änderungen:\n" + "\n".join(fehler))
            return 1
    if not args.additiv_uebernehmen:
        print("Nur geprüft, nichts geschrieben. Schreiben braucht --additiv-uebernehmen.")
        return 0 if args.ziel.exists() else 1
    args.ziel.write_text(als_text(neu), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
