"""Auslassungs-Gate: JUnit lesen, gegen die begründete Liste prüfen, Liste streng laden."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from scanview_nachweise import auslassungen as a
from scanview_nachweise.fehler import NachweisFehler

WURZEL = Path(__file__).resolve().parents[2]

JUNIT = """<?xml version="1.0" encoding="utf-8"?>
<testsuites><testsuite name="pytest" skipped="3">
  <testcase classname="tests.test_a" name="test_laeuft"/>
  <testcase classname="tests.test_a" name="test_docker[x]">
    <skipped type="pytest.skip" message="docker fehlt">tests/test_a.py:3: docker fehlt</skipped>
  </testcase>
  <testcase classname="tests.sub.test_b.TestK" name="test_m">
    <skipped type="pytest.xfail" message="noch offen"/>
  </testcase>
  <testcase classname="tests.test_a" name="test_rot"><failure message="x"/></testcase>
</testsuite></testsuites>
"""


def _erlaubt(test: str, grund: str, teil: str = "server") -> a.Erlaubt:
    return a.Erlaubt(teil, test, grund, "eine ausreichend lange Begründung", date(2026, 12, 17))


def test_aus_junit_liest_skip_und_xfail_mit_node_id(tmp_path: Path) -> None:
    (tmp_path / "j.xml").write_text(JUNIT, encoding="utf-8")
    assert a.aus_junit("server", tmp_path / "j.xml") == [
        a.Auslassung("server", "tests/test_a.py::test_docker", "docker fehlt"),
        a.Auslassung("server", "tests/sub/test_b.py::TestK::test_m", "noch offen"),
    ]


def test_aus_junit_ohne_datei_bricht_ab(tmp_path: Path) -> None:
    with pytest.raises(NachweisFehler) as e:
        a.aus_junit("server", tmp_path / "fehlt.xml")
    assert e.value.regel == "auslassungen-junit"


def test_pruefe_braucht_teil_test_und_grund() -> None:
    aus = a.Auslassung("server", "tests/test_a.py::test_docker", "docker fehlt")
    assert a.pruefe([aus], [_erlaubt("tests/test_a.py::*", "docker")]).blockiert == []
    # falscher Teil, falscher Test, falscher Grund: jeweils blockiert
    for e in (_erlaubt("tests/test_a.py::*", "docker", teil="import"),
              _erlaubt("tests/test_b.py::*", "docker"),
              _erlaubt("tests/test_a.py::*", "gpg")):
        r = a.pruefe([aus], [e])
        assert r.blockiert == ["server/tests/test_a.py::test_docker: docker fehlt"]
        assert len(r.ungenutzt) == 1


def test_lade_erlaubte_ohne_datei_erlaubt_nichts(tmp_path: Path) -> None:
    assert a.lade_erlaubte(tmp_path / "fehlt.toml") == []


@pytest.mark.parametrize(("eintrag", "fehlerteil"), [
    ('teil = "server"\ntest = "x"\ngrund = "y"\nbegruendung = "zu kurz"\ndatum = 2026-12-17',
     "kürzer"),
    ('teil = "server"\ntest = "x"\ngrund = "y"\nbegruendung = "lang genug für die Prüfung hier"',
     "Felder"),
    ('teil = "server"\ntest = "x"\ngrund = ""\nbegruendung = "lang genug für die Prüfung hier"\n'
     'datum = 2026-12-17', "leeres"),
    ('teil = "server"\ntest = "x"\ngrund = "y"\nbegruendung = "lang genug für die Prüfung hier"\n'
     'datum = "gestern"', "Datum"),
])
def test_lade_erlaubte_ist_streng(tmp_path: Path, eintrag: str, fehlerteil: str) -> None:
    (tmp_path / "l.toml").write_text(f"[[auslassung]]\n{eintrag}\n", encoding="utf-8")
    with pytest.raises(NachweisFehler) as e:
        a.lade_erlaubte(tmp_path / "l.toml")
    assert fehlerteil in e.value.text


def test_echte_liste_ist_gueltig() -> None:
    """Die Liste im Repo lädt (falls vorhanden) und jeder Teil ist ein Python-Teilprojekt."""
    erlaubte = a.lade_erlaubte(WURZEL / a.LISTE)
    assert {e.teil for e in erlaubte} <= {"server", "import", "mcp-server", "nachweise"}


def test_cli_gate(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from scanview_nachweise import cli
    (tmp_path / ".git").mkdir()
    (tmp_path / "j.xml").write_text(JUNIT, encoding="utf-8")
    argv = ["pruefen", "auslassungen", "--wurzel", str(tmp_path), "--junit",
            f"server={tmp_path / 'j.xml'}"]
    assert cli.main(argv) != 0
    liste = tmp_path / a.LISTE
    liste.parent.mkdir(parents=True)
    eintrag = ('[[auslassung]]\nteil = "server"\ntest = "tests/*"\ngrund = "{}"\n'
               'begruendung = "Testfall der CLI, erlaubt hier den Grund"\ndatum = 2026-12-17\n')
    liste.write_text(eintrag.format("docker"), encoding="utf-8")
    assert cli.main(argv) != 0  # xfail „noch offen“ bleibt unbegründet
    liste.write_text(eintrag.format("docker") + eintrag.format("offen"), encoding="utf-8")
    assert cli.main(argv) == 0
    assert "Auslassungs-Gate bestanden (2 begründet)" in capsys.readouterr().out


def test_node_id_eines_sammel_skips_ist_das_modul() -> None:
    # pytest schreibt einen Skip beim Sammeln als classname="" name="tests.test_a" (18.12.:
    # test_sonne ohne pvlib) — die ID muss sich mit `tests/test_a.py` erlauben lassen.
    assert a._node_id("", "tests.test_sonne") == "tests/test_sonne.py"
    assert a._node_id("tests.sub.test_a.TestK", "test_b[x]") == \
        "tests/sub/test_a.py::TestK::test_b"
