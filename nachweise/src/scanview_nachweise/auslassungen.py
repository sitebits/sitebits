"""Auslassungs-Gate des Qualitätstors: kein Test darf still verschwinden.

Ein übersprungener Test meldet sich nur als Zahl („3 skipped“), und ein Tor, das zwar grün ist,
aber einen Teil seiner Prüfungen ausgelassen hat, sieht genauso aus wie ein vollständiges
(17.12.2026: die Freischalt-Probe lief im Tor nicht, weil ein Werkzeug fehlte, und erst der
Trockenlauf fand den roten Test). Deshalb schreibt jeder pytest-Lauf des Qualitätstors eine
JUnit-XML, und jede Auslassung darin muss in `docs/compliance/auslassungen.toml` begründet sein.

Je Eintrag der Liste:

    [[auslassung]]
    teil         Teilprojekt (server, import, mcp-server, nachweise)
    test         Glob über die Node-ID ohne Parameter, z. B. `tests/test_a.py::test_b`
                 (`*` passt auf alles, auch auf `/` und `::`)
    grund        Teilstring des Skip-Grundes, so wie pytest ihn meldet
    begruendung  ≥ 20 Zeichen: warum die Auslassung im Release-Lauf in Ordnung ist und was die
                 Lücke stattdessen abdeckt
    datum        TOML-Datum der Entscheidung

Gate: jede Auslassung (Skip und xfail) braucht einen passenden Eintrag; Einträge ohne Treffer
meldet die Stufe als Hinweis (dann entfernen), blockieren aber nicht — die Liste gilt für alle
Läufe, und nicht jeder Lauf sieht jede Auslassung."""

from __future__ import annotations

import fnmatch
import tomllib
import xml.etree.ElementTree as ET  # eigene JUnit-XML von pytest, kein Fremdeingang
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from .fehler import NachweisFehler

#: Liste der begründeten Auslassungen, relativ zur Repo-Wurzel.
LISTE = Path("docs/compliance/auslassungen.toml")
_MIN_BEGRUENDUNG = 20
_FELDER = {"teil", "test", "grund", "begruendung", "datum"}


@dataclass(frozen=True)
class Erlaubt:
    teil: str
    test: str
    grund: str
    begruendung: str
    datum: date


@dataclass(frozen=True)
class Auslassung:
    teil: str
    test: str
    grund: str


@dataclass(frozen=True)
class Ergebnis:
    auslassungen: list[Auslassung]
    blockiert: list[str]
    ungenutzt: list[str]


def lade_erlaubte(pfad: Path) -> list[Erlaubt]:
    """Liest die Liste streng: fehlende oder unbekannte Felder, zu kurze Begründung → Abbruch.
    Fehlt die Datei, ist keine Auslassung erlaubt."""
    if not pfad.is_file():
        return []
    try:
        daten = tomllib.loads(pfad.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as e:
        raise NachweisFehler("auslassungen-liste", f"{pfad}: {e}") from None
    unbekannt = set(daten) - {"auslassung"}
    if unbekannt:
        raise NachweisFehler("auslassungen-liste",
                             f"{pfad}: unbekannte Schlüssel {sorted(unbekannt)}")
    erlaubte: list[Erlaubt] = []
    for i, eintrag in enumerate(daten.get("auslassung", []), 1):
        felder = set(eintrag)
        if felder != _FELDER:
            raise NachweisFehler("auslassungen-liste",
                                 f"{pfad}: Eintrag {i}: Felder {sorted(felder)}, "
                                 f"erwartet {sorted(_FELDER)}")
        if not all(isinstance(eintrag[f], str) and eintrag[f].strip() for f in _FELDER - {"datum"}):
            raise NachweisFehler("auslassungen-liste", f"{pfad}: Eintrag {i}: leeres Textfeld")
        if not isinstance(eintrag["datum"], date):
            raise NachweisFehler("auslassungen-liste", f"{pfad}: Eintrag {i}: datum ist kein Datum")
        if len(eintrag["begruendung"].strip()) < _MIN_BEGRUENDUNG:
            raise NachweisFehler("auslassungen-liste",
                                 f"{pfad}: Eintrag {i}: Begründung kürzer als "
                                 f"{_MIN_BEGRUENDUNG} Zeichen")
        erlaubte.append(Erlaubt(eintrag["teil"], eintrag["test"], eintrag["grund"],
                                eintrag["begruendung"], eintrag["datum"]))
    return erlaubte


def _node_id(classname: str, name: str) -> str:
    """JUnit (`tests.test_a`, `test_b[x]`) → `tests/test_a.py::test_b`; Testklassen
    (`tests.test_a.TestK`) werden zu `tests/test_a.py::TestK::test_b`. Ein Skip beim Sammeln
    (`importorskip` auf Modulebene) steht ohne classname mit dem Modul als name
    (`""`, `tests.test_a`) und wird zu `tests/test_a.py`."""
    if not classname:
        return name.replace(".", "/") + ".py"
    teile = classname.split(".")
    # Klassen beginnen groß, Module nicht (pytest-Konvention `Test*`).
    k = next((i for i, t in enumerate(teile) if t[:1].isupper()), len(teile))
    datei = "/".join(teile[:k]) + ".py"
    return "::".join([datei, *teile[k:], name.split("[", 1)[0]])


def aus_junit(teil: str, junit: Path) -> list[Auslassung]:
    """Alle übersprungenen Testfälle (inkl. xfail, das pytest als `skipped` schreibt) mit Grund.
    Eine fehlende oder kaputte XML ist ein Abbruch: ohne sie lässt sich nichts belegen."""
    try:
        wurzel = ET.parse(junit).getroot()
    except (OSError, ET.ParseError) as e:
        raise NachweisFehler("auslassungen-junit",
                             f"{junit}: keine auswertbare JUnit-XML ({e})") from None
    ergebnis: list[Auslassung] = []
    for fall in wurzel.iter("testcase"):
        s = fall.find("skipped")
        if s is None:
            continue
        grund = (s.get("message") or s.text or "").strip()
        ergebnis.append(Auslassung(teil, _node_id(fall.get("classname", ""), fall.get("name", "")),
                                   grund))
    return ergebnis


def _passt(e: Erlaubt, a: Auslassung) -> bool:
    return e.teil == a.teil and fnmatch.fnmatchcase(a.test, e.test) and e.grund in a.grund


def pruefe(auslassungen: list[Auslassung], erlaubte: list[Erlaubt]) -> Ergebnis:
    blockiert = [f"{a.teil}/{a.test}: {a.grund or '(ohne Grund)'}" for a in auslassungen
                 if not any(_passt(e, a) for e in erlaubte)]
    ungenutzt = [f"{e.teil}/{e.test} ({e.grund})" for e in erlaubte
                 if not any(_passt(e, a) for a in auslassungen)]
    return Ergebnis(auslassungen, blockiert, ungenutzt)
