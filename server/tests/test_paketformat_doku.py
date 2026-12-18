"""Dokumentierte Leserfelder gegen Python-AST, plus echte Leser an synthetischen Paketen."""
from __future__ import annotations

import ast
import importlib.util
import inspect
import json
import re
from pathlib import Path
from typing import Any

import pytest

from scanview_server import freigabe, katalog, paket

ROOT = Path(__file__).resolve().parents[2]
DOKU = (ROOT / "docs/public/paketformat.md").read_text()

AUSNAHMEN = {
    "server/src/scanview_server/paket.py": {
        "uebersicht:_FELDER.get(str(art), ())": (
            "Projektion je Ebenenart; _FELDER wird separat inventarisiert."),
        "uebersicht:e[f]": "Alle zulässigen Namen stehen in der inventarisierten _FELDER-Tabelle.",
    },
    "server/src/scanview_server/katalog.py": {
        "get:self._karten.get(pid)": "Interner Katalog nach Paket-ID, kein JSON-Feld.",
    },
    "server/src/scanview_server/ansichten2d.py": {
        "lesen:d['views'][:MAX_BLAETTER]": "Numerische Begrenzung der Blattliste, kein Feldname.",
    },
}


def _werte(n: ast.AST, bindungen: dict[str, set[str]]) -> set[str] | None:
    if isinstance(n, ast.Constant) and isinstance(n.value, str):
        return {n.value}
    if isinstance(n, ast.Name):
        return bindungen.get(n.id)
    if isinstance(n, (ast.List, ast.Tuple, ast.Set)):
        listen = [_werte(e, bindungen) for e in n.elts]
        if all(liste is not None for liste in listen):
            return {v for liste in listen if liste is not None for v in liste}
    return None


def _binden(bindungen: dict[str, set[str]], name: str, w: set[str] | None) -> None:
    bindungen.pop(name, None)
    if w is not None:
        bindungen[name] = w


def _bindungen_anpassen(n: ast.AST, funktion: str,
                        bindungen: dict[str, set[str]]) -> tuple[str, dict[str, set[str]]]:
    """Funktionsname und bekannte Konstanten im Gültigkeitsbereich von ``n``."""
    if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
        if not funktion and not isinstance(n, ast.Lambda):
            funktion = n.name
        bindungen = dict(bindungen)
        for arg in (*n.args.posonlyargs, *n.args.args, *n.args.kwonlyargs):
            bindungen.pop(arg.arg, None)
    if isinstance(n, (ast.Assign, ast.AnnAssign)):
        ziele = n.targets if isinstance(n, ast.Assign) else [n.target]
        w = _werte(n.value, bindungen) if n.value else None
        if not funktion and isinstance(n.value, ast.Lambda) and isinstance(ziele[0], ast.Name):
            funktion = ziele[0].id
        for ziel in ziele:
            if isinstance(ziel, ast.Name):
                _binden(bindungen, ziel.id, w)
    if isinstance(n, (ast.For, ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
        bindungen = dict(bindungen)
        schleifen = [n] if isinstance(n, ast.For) else n.generators
        for schleife in schleifen:
            if isinstance(schleife.target, ast.Name):
                _binden(bindungen, schleife.target.id, _werte(schleife.iter, bindungen))
    return funktion, bindungen


def _schluessel(n: ast.AST) -> ast.expr | None:
    """Der Schlüssel eines lesenden JSON-Zugriffs (``roh[k]``, ``roh.get(k)`` …)."""
    if isinstance(n, ast.Subscript) and isinstance(n.ctx, ast.Load):
        return n.slice
    if (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
            and n.func.attr in ("get", "pop", "setdefault") and n.args):
        return n.args[0]
    return None


def _kinder(n: ast.AST) -> list[ast.AST]:
    kinder: list[ast.AST] = []
    for feld, inhalt in ast.iter_fields(n):
        if feld in ("annotation", "returns"):
            continue  # Typangaben sind keine JSON-Zugriffe.
        if isinstance(inhalt, ast.AST):
            kinder.append(inhalt)
        elif isinstance(inhalt, list):
            kinder += [kind for kind in inhalt if isinstance(kind, ast.AST)]
    return kinder


def lesefelder(text: str, ausnahmen: dict[str, str] | None = None) -> dict[str, list[str]]:
    aus: dict[str, set[str]] = {}
    tree = ast.parse(text)
    ausnahmen = ausnahmen or {}
    offen: set[str] = set()
    verwendet: set[str] = set()

    def lesen(n: ast.AST, funktion: str, bindungen: dict[str, set[str]]) -> None:
        if (isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
                and n.func.id == "cast" and len(n.args) == 2):
            lesen(n.args[1], funktion, bindungen)
            return  # Das erste Argument von typing.cast ist nur eine Typangabe.
        funktion, bindungen = _bindungen_anpassen(n, funktion, bindungen)
        wert = _schluessel(n)
        if funktion and wert is not None:
            w = _werte(wert, bindungen)
            if w is not None:
                aus.setdefault(funktion, set()).update(w)
            elif not isinstance(wert, ast.Constant):
                key = f"{funktion}:{ast.unparse(n)}"
                (verwendet if ausnahmen.get(key, "").strip() else offen).add(key)
        for kind in _kinder(n):
            lesen(kind, funktion, bindungen)

    lesen(tree, "", {})
    if offen:
        raise ValueError(f"Unaufgelöste Feldzugriffe: {sorted(offen)}")
    if set(ausnahmen) - verwendet:
        raise ValueError(f"Ungenutzte Ausnahmen: {sorted(set(ausnahmen) - verwendet)}")
    # Explizite Projektionstabellen/Migrations-Allowlist sind ebenfalls Formatfelder.
    for n in tree.body:
        if isinstance(n, ast.Assign):
            for ziel in n.targets:
                if isinstance(ziel, ast.Name) and ziel.id in ("_FELDER", "_KNOWN_V1_TOP_FIELDS"):
                    aus[ziel.id] = {v.value for v in ast.walk(n.value)
                                   if isinstance(v, ast.Constant) and isinstance(v.value, str)}
    return {k: sorted(v) for k, v in sorted(aus.items())}


def inventar() -> dict[str, Any]:
    block = re.search(r"<!-- leser-felder -->\s*```json\n(.*?)\n```", DOKU, re.S)
    assert block, "Feldtabelle fehlt"
    return json.loads(block[1])


@pytest.mark.parametrize("pfad", [
    "server/src/scanview_server/paket.py", "server/src/scanview_server/katalog.py",
    "server/src/scanview_server/ansichten2d.py", "import/src/scanview_import/manifest_io.py",
])
def test_dokumentierte_felder_und_negativproben(pfad: str) -> None:
    text = (ROOT / pfad).read_text()
    erwartet = inventar()["python"][pfad]
    ausnahmen = AUSNAHMEN.get(pfad, {})
    assert lesefelder(text, ausnahmen) == erwartet
    neu = text + '\ndef negativ(roh):\n    return roh.get("undokumentiert")\n'
    assert lesefelder(neu, ausnahmen) != erwartet
    feld = next(iter(erwartet.values()))[0]
    entfernt = text.replace(f'"{feld}"', '"undokumentiert"').replace(
        f"'{feld}'", '"undokumentiert"')
    assert lesefelder(entfernt, ausnahmen) != erwartet


@pytest.mark.parametrize("innen", [
    '    innen = lambda: roh.get("neu")\n',
    '    def innen():\n        return roh["neu"]\n',
])
def test_verschachtelte_funktionen_gehoeren_zum_leser(innen: str) -> None:
    alt = 'def parse_test(roh):\n    return roh["alt"]\n'
    neu = alt.replace('    return', innen + '    return')
    assert lesefelder(neu) == {"parse_test": ["alt", "neu"]}
    assert lesefelder(neu) != lesefelder(alt)


def test_lambda_als_leser_und_neues_feld() -> None:
    quelle = 'parse_test = lambda roh: roh["alt"]'
    assert lesefelder(quelle) == {"parse_test": ["alt"]}
    assert lesefelder(quelle.replace('"alt"', '"neu"')) != lesefelder(quelle)


@pytest.mark.parametrize("zugriff", [
    '    for name in FACES:\n        roh[name]\n',
    '    return [roh.get(name) for name in FACES]\n',
])
def test_konstante_wertelisten_und_negativprobe(zugriff: str) -> None:
    quelle = 'FACES = ("px", "nx")\ndef parse_test(roh):\n' + zugriff
    assert lesefelder(quelle) == {"parse_test": ["nx", "px"]}
    assert lesefelder(quelle.replace('"nx"', '"ny"')) != lesefelder(quelle)
    with pytest.raises(ValueError, match="Unaufgelöste"):
        lesefelder(quelle.replace("in FACES", "in unbekannt"))


def test_ausnahmen_brauchen_begruendung_und_verwendung() -> None:
    quelle = 'def parse_test(roh, key):\n    return roh[key]\n'
    key = "parse_test:roh[key]"
    with pytest.raises(ValueError, match="Unaufgelöste"):
        lesefelder(quelle)
    with pytest.raises(ValueError, match="Unaufgelöste"):
        lesefelder(quelle, {key: ""})
    assert lesefelder(quelle, {key: "Synthetische Ausnahme zum Test des Wächters."}) == {}
    with pytest.raises(ValueError, match="Ungenutzte"):
        lesefelder("def parse_test(): pass", {key: "Veraltete Ausnahme."})


@pytest.mark.parametrize("pfad,key", [(p, k) for p, a in AUSNAHMEN.items() for k in a])
def test_fehlende_ausnahme_faellt_auf(pfad: str, key: str) -> None:
    weniger = dict(AUSNAHMEN[pfad])
    del weniger[key]
    with pytest.raises(ValueError, match="Unaufgelöste"):
        lesefelder((ROOT / pfad).read_text(), weniger)


def _plattform_doku_pruefen(text: str) -> None:
    abschnitt = text.split("### Zusätzliche Bedingungen der Plattform\n", 1)[1].split(
        "\n## Orientierte Fotos", 1)[0]
    for muster in (freigabe._SEGMENT_RE.pattern, freigabe._LEVEL_FILE_RE.pattern,
                   freigabe._SHA_RE.pattern):
        assert f"`{muster}`" in abschnitt
    felder = set()
    for f in (freigabe._anon, freigabe._hashliste, freigabe._lesen):
        for n in ast.walk(ast.parse(inspect.getsource(f))):
            if (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                    and n.func.attr == "get" and isinstance(n.args[0], ast.Constant)):
                felder.add(n.args[0].value)
    assert set(re.findall(r"^\| `([^`]+)` \|", abschnitt, re.M)) == felder - {"anonymization"}
    assert "beginnt **nicht mit einem Punkt**" in abschnitt
    assert "beginnt mit `pano`" in abschnitt
    assert "`server/src/scanview_server/freigabe.py`" in abschnitt


def test_plattformbedingungen_dokumentiert_und_negativproben() -> None:
    _plattform_doku_pruefen(DOKU)
    for text in (freigabe._SEGMENT_RE.pattern, freigabe._LEVEL_FILE_RE.pattern,
                 freigabe._SHA_RE.pattern, "beginnt mit `pano`",
                 "beginnt **nicht mit einem Punkt**", "| `tool` |"):
        with pytest.raises(AssertionError):
            _plattform_doku_pruefen(DOKU.replace(text, "entfernt"))


@pytest.mark.parametrize("feld,wert", [
    ("faces", {"px": "bilder/px"}), ("faces", {"px": "panos/.versteckt/px"}),
    ("faces", {"px": "panos/../px"}), ("faces", {"px": "panos/ungültig/px"}),
    ("levelFile", "bild.jpg"), ("levelFile", "unter/{level}.jpg"),
    ("levelFile", "{level}.ktx2"), ("levels", [65537]),
])
def test_dokumentierte_panorama_grenzen(feld: str, wert: Any) -> None:
    grenze = re.search(r"0 < level <= (\d+)", DOKU)
    assert grenze
    pano = {"kind": "cube", "faces": {"px": "panos/standpunkt/px"},
            "levels": [int(grenze[1])], "levelFile": "{level}.jpg"}
    dateien, fehler = freigabe._panos({"stations": [{"panorama": pano}]})
    assert not fehler and dateien == [f"panos/standpunkt/px/{grenze[1]}.jpg"]
    zu_gross = {**pano, "levels": [int(grenze[1]) + 1]}
    assert freigabe._panos({"stations": [{"panorama": zu_gross}]})[1]
    assert freigabe._panos({"stations": [{"panorama": {**pano, feld: wert}}]})[1]


def test_anonymisierungsblock_wird_wie_dokumentiert_gelesen(tmp_path: Path) -> None:
    bild = "panos/standpunkt/px/512.jpg"
    anon = {"required": True, "status": "reviewed", "tool": "Testwerkzeug",
            "manifestSha256": "a" * 64, "files": {bild: "b" * 64}}
    roh = {"stations": [{"panorama": {
        "kind": "cube", "levels": [512], "levelFile": "{level}.jpg",
        "faces": {"px": bild.rsplit('/', 1)[0]}}}],
           "anonymization": anon}
    pfad = tmp_path / "stations.json"
    pfad.write_text(json.dumps(roh))
    gelesen = freigabe._lesen(tmp_path, "panos")
    assert gelesen.pflicht and gelesen.status == "reviewed"
    assert gelesen.werkzeug == anon["tool"] and gelesen.manifest_sha256 == anon["manifestSha256"]
    assert gelesen.hashes == anon["files"] and gelesen.dateien == (bild,)
    anon.update(tool="x" * 81, manifestSha256="A" * 64,
                files={"bilder/px/512.jpg": "b" * 64, bild: "kein Hash"})
    pfad.write_text(json.dumps(roh))
    kaputt = freigabe._lesen(tmp_path, "panos")
    assert kaputt.werkzeug is None and kaputt.manifest_sha256 is None and kaputt.hashes == {}


def test_doku_beispiel_mit_echten_lesern(tmp_path: Path) -> None:
    block = re.search(r"```json\n(.*?)\n```", DOKU, re.S)
    assert block
    manifest = json.loads(block[1])
    wurzel = tmp_path / manifest["projectId"]
    wurzel.mkdir()
    datei = wurzel / "project.json"
    datei.write_text(json.dumps(manifest))
    assert katalog._karte(wurzel).punkte == 3
    assert paket.uebersicht(wurzel, fotos_sichtbar=True)["ebenen"][0]["pointCount"] == 3
    manifest["schemaVersion"] = 999
    datei.write_text(json.dumps(manifest))
    with pytest.raises(katalog.PaketFehler):
        paket.uebersicht(wurzel, fotos_sichtbar=True)


def test_geteilte_altfixture_migriert_wie_dokumentiert() -> None:
    datei = ROOT / "import/src/scanview_import/manifest_io.py"
    spec = importlib.util.spec_from_file_location("manifest_io", datei)
    assert spec and spec.loader
    modul = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modul)
    fixtures = ROOT / "web/tests/fixtures"
    alt = json.loads((fixtures / "manifest-v1.json").read_text())
    assert modul.to_v2(alt) == json.loads((fixtures / "manifest-v2-migrated.json").read_text())
    with pytest.raises(ValueError, match="Unbekanntes Feld"):
        modul.to_v2({**alt, "undokumentiert": True})
