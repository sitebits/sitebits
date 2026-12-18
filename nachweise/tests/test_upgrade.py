"""Stufe `upgrade` (K-UPGRADE-PFAD): Ausgangsliste und Abdeckungs-Wächter, Echtheit des
Altstands, die sechs Prüfpunkte, Kontrollprobe, Fristen und Ports — jede Negativprobe rot, ohne
Netz.

Die Migrationsproben (kaputte Migration, Lücke, Datenverlust, 0021-Attrappe) laufen mit dem echten
`db.migrate` bzw. dem echten Serverstart von HEAD auf kleinen SQLite-Dateien; sie brauchen die
venv von `server/` (im Qualitätstor Pflicht, siehe `werkzeugpflicht`). Den Gesamtweg mit alten
Tags zeigt der Release-Lauf, die echte Negativwirkung dort die Kontrollprobe."""

from __future__ import annotations

import json
import socket
import sqlite3
import subprocess
import time
from pathlib import Path
from typing import Any

import pytest
from werkzeugpflicht import verlange

from scanview_nachweise import release, upgrade, versionen
from scanview_nachweise.fehler import NachweisFehler
from scanview_nachweise.upgrade import (
    AltStand,
    Ausgang,
    DbStand,
    Konto,
    Liste,
    NeuStand,
    Punkt,
    TagErgebnis,
)
from scanview_nachweise.werkzeuge import ausfuehren, bau_umgebung

REPO_WURZEL = Path(__file__).resolve().parents[2]
SERVER = REPO_WURZEL / "server"
SERVER_PYTHON = SERVER / ".venv" / "bin" / "python"
SHA = "a" * 40


# --- Hilfen ---------------------------------------------------------------------------------------

def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-c", "user.name=Test", "-c", "user.email=test@example.test",
         "-c", "commit.gpgsign=false", "-c", "tag.gpgsign=false", "-C", str(repo), *args],
        capture_output=True, text=True, check=True, stdin=subprocess.DEVNULL).stdout.strip()


def _repo(ordner: Path, tags: dict[str, int]) -> dict[str, str]:
    """Repo mit je einem Commit + annotiertem Tag; jeder Tag-Baum trägt Migrationen 0001…N.
    Rückgabe: Tag → Commit-SHA."""
    ordner.mkdir(parents=True)
    _git(ordner, "init", "-q", "-b", "main")
    mig = ordner / "server" / "src" / "scanview_server" / "migrations"
    mig.mkdir(parents=True)
    shas = {}
    for tag, n in tags.items():
        for i in range(1, n + 1):
            (mig / f"{i:04d}_m{i}.sql").write_text("SELECT 1;\n", encoding="utf-8")
        _git(ordner, "add", "-A")
        _git(ordner, "commit", "-q", "--allow-empty", "-m", tag)
        _git(ordner, "tag", "-a", "-m", tag, tag)
        shas[tag] = _git(ordner, "rev-parse", "HEAD")
    return shas


def _toml(eintraege: list[tuple[str, str, int]], gestrichen: str = "") -> str:
    return "".join(f'[[ausgang]]\ntag = "{t}"\ncommit = "{c}"\nhoechste_migration = {n}\n'
                   "faehigkeiten = { panoramen_schalter = false }\n\n"
                   for t, c, n in eintraege) + gestrichen


def _liste(tmp_path: Path, text: str) -> Liste:
    pfad = tmp_path / "liste.toml"
    pfad.write_text(text, encoding="utf-8")
    return upgrade.lade_liste(pfad)


def _ausgang(schalter: bool = True, tag: str = "v0.12.3", n: int = 19) -> Ausgang:
    return Ausgang(tag, SHA, n, {"panoramen_schalter": schalter})


def _konten() -> dict[str, Konto]:
    return {r: Konto(r, f"upgrade-{r}@example.test", f"pw-{r}", f"cookie-{r}", i)
            for i, r in enumerate(upgrade.ROLLEN, 1)}


MESSUNG = {"id": "M-1", "version": 1, "daten": dict(upgrade.MESSUNG), "erstelltAm": 5}


def _alt(**aendern: Any) -> AltStand:
    a = AltStand(tag="v0.12.3", version_api="0.12.3", konten=_konten(),
                 projekte={"admin": "admin", "betrachter": "betrachter",
                           "bearbeiter": "bearbeiter"},
                 karte={"titel": "egress-test", "punkte": 2000}, messungen=[dict(MESSUNG)],
                 authz={"admin:manifest": 200, "betrachter:manifest": 200,
                        "betrachter:pano": 200, "bearbeiter:pano": 200},
                 manifest_sha256="f" * 64, db=DbStand(list(range(1, 20)), 0, zeile=True))
    for k, v in aendern.items():
        setattr(a, k, v)
    return a


def _neu(**aendern: Any) -> NeuStand:
    n = NeuStand(version_api="0.13.0", anmeldung=dict.fromkeys(upgrade.ROLLEN, 200),
                 konto_ids={r: i for i, r in enumerate(upgrade.ROLLEN, 1)},
                 projekte={"admin": "admin", "betrachter": "betrachter",
                           "bearbeiter": "bearbeiter"},
                 karte_status=200, karte={"titel": "egress-test", "punkte": 2000},
                 messungen_status=200,
                 messungen=[{**MESSUNG, "herkunft": "mensch", "pruefstand": "gueltig",
                             "loeschenVorgeschlagen": None, "grundlage": "angegeben"}],
                 authz={"admin-alt:manifest": 200, "betrachter:manifest": 200,
                        "betrachter:pano": 404, "bearbeiter:pano": 200},
                 manifest_sha256="f" * 64, db=DbStand(list(range(1, 22)), 1, zeile=True))
    for k, v in aendern.items():
        setattr(n, k, v)
    return n


def _rot(punkte: list[Punkt]) -> set[int]:
    return {p.nr for p in punkte if not p.ok}


# --- Echte Liste und echter Wächter ---------------------------------------------------------------

def test_echte_ausgangsliste_deckt_alle_tags_ab():
    """Abdeckungs-Wächter gegen die echten Tags dieses Repos: ein neuer Tag mit neuem Schema-Stand
    unter der aktuellen Version macht diesen Test (und die Stufe) rot, bis er eingetragen ist."""
    # Der Abzug der Release-Stufe export ist kein Git-Repo (git endete dort mit Exit 128,
    # Probe-Trockenlauf 19.11.2026); ein Repo ohne Tags ebenso überspringen.
    if not (REPO_WURZEL / ".git").exists():
        pytest.skip("kein Git-Repo (öffentlicher Abzug) — der Wächter läuft im Release-Lauf")
    liste = upgrade.lade_liste(REPO_WURZEL / upgrade.LISTE)
    tags = upgrade.lese_tags(REPO_WURZEL)
    if not tags:
        pytest.skip("Repo ohne Tags (öffentlicher Export) — der Wächter läuft im Release-Lauf")
    # Zwischen zwei Releases ist die Arbeitsversion gleich dem jüngsten Tag (er fiele heraus), auf
    # einem Release-Commit gleich der nächsten Version (0.13.0) oder darüber (1.0.0): maßgeblich ist
    # die größere (19.11.2026: der Probe-Trockenlauf 0.13.0 war hier rot, `>` statt Maximum).
    version = max(upgrade.version_ueber_allen_tags(tags),
                  versionen.versionen_einheitlich(REPO_WURZEL),
                  key=lambda v: upgrade.versionstupel(f"v{v}"))
    bericht = upgrade.pruefe_liste(liste, tags, version)
    assert bericht["untergrenze"] == "v0.7.0" and "v0.7.0" in bericht["tags"]


def test_waechter_sieht_den_juengsten_tag(tmp_path):
    """Mit der Arbeitsversion (= jüngster Tag zwischen zwei Releases) fiele der jüngste Tag immer
    heraus; mit der Version über allen Tags ist ein fehlender Stand schon in pytest rot."""
    shas = _repo(tmp_path / "repo", {"v0.7.0": 10, "v0.8.0": 11})
    tags = upgrade.lese_tags(tmp_path / "repo")
    liste = _liste(tmp_path, _toml([("v0.7.0", shas["v0.7.0"], 10)]))
    assert upgrade.pruefe_liste(liste, tags, "0.8.0")["tags"] == ["v0.7.0"]
    assert upgrade.version_ueber_allen_tags(tags) == "0.9.0"
    with pytest.raises(NachweisFehler, match=r"Schema-Stand 0011 \(Tags v0\.8\.0\)"):
        upgrade.pruefe_liste(liste, tags, upgrade.version_ueber_allen_tags(tags))
    assert upgrade.version_ueber_allen_tags([]) == "0.8.0"


@pytest.mark.skipif(not (REPO_WURZEL / "docs" / "compliance" / "kontrollmatrix.toml").exists(),
                    reason="Kontrollmatrix liegt nur im privaten Repo (nicht Teil des öffentlichen "
                           "Exports)")
def test_register_nennt_die_tags_woertlich():
    """K-UPGRADE-PFAD nennt die geprüften Tags wörtlich — genau die der Liste."""
    from scanview_nachweise import register
    liste = upgrade.lade_liste(REPO_WURZEL / upgrade.LISTE)
    k = next(k for k in register.lade_register(REPO_WURZEL).kontrollen
             if k.id == "K-UPGRADE-PFAD")
    genannt = set(upgrade._TAG.findall(k.pruefhandlung))
    assert {"v" + ".".join(t) for t in genannt} == {a.tag for a in liste.ausgaenge}
    assert k.release_voraussetzung and k.nachweis_schluessel == "upgrade"


# --- Negativprobe 1 bis 4: Liste ------------------------------------------------------------------

def test_np1_tag_fehlt_ist_rot(tmp_path):
    shas = _repo(tmp_path / "repo", {"v0.7.0": 10})
    liste = _liste(tmp_path, _toml([("v0.7.0", shas["v0.7.0"], 10), ("v0.8.0", SHA, 10)]))
    with pytest.raises(NachweisFehler, match=r"v0\.8\.0: Tag fehlt") as e:
        upgrade.pruefe_liste(liste, upgrade.lese_tags(tmp_path / "repo"), "0.13.0")
    assert e.value.regel == "upgrade-liste"


def test_np2_tag_verschoben_ist_rot(tmp_path):
    _repo(tmp_path / "repo", {"v0.7.0": 10})
    liste = _liste(tmp_path, _toml([("v0.7.0", SHA, 10)]))
    with pytest.raises(NachweisFehler, match="verschoben"):
        upgrade.pruefe_liste(liste, upgrade.lese_tags(tmp_path / "repo"), "0.13.0")


def test_np2_quelle_prueft_die_sha_erneut(tmp_path):
    _repo(tmp_path / "repo", {"v0.7.0": 10})
    with pytest.raises(NachweisFehler, match="SHA weicht"):
        upgrade.beschaffe_quelle(tmp_path / "repo", Ausgang("v0.7.0", SHA, 10, {}),
                                 tmp_path / "quelle")


@pytest.mark.parametrize("fall", ["leer", "fehlt", "kaputt"])
def test_np3_liste_leer_oder_fehlend_ist_rot(tmp_path, fall):
    pfad = tmp_path / "liste.toml"
    if fall == "leer":
        pfad.write_text("# keine Einträge\n", encoding="utf-8")
    elif fall == "kaputt":
        pfad.write_text('[[ausgang]]\ntag = "v0.7.0"\n', encoding="utf-8")
    with pytest.raises(NachweisFehler) as e:
        upgrade.lade_liste(pfad)
    assert e.value.regel == "upgrade-liste"


def test_np4_liste_veraltet_ist_rot(tmp_path):
    """Neuer Tag v0.12.9 mit neuer höchster Migration, nicht in der Liste → rot."""
    shas = _repo(tmp_path / "repo", {"v0.7.0": 10, "v0.12.9": 22})
    liste = _liste(tmp_path, _toml([("v0.7.0", shas["v0.7.0"], 10)]))
    with pytest.raises(NachweisFehler, match=r"Schema-Stand 0022 \(Tags v0\.12\.9\)"):
        upgrade.pruefe_liste(liste, upgrade.lese_tags(tmp_path / "repo"), "0.13.0")


def test_wachter_ignoriert_tags_ab_release_und_vor_untergrenze(tmp_path):
    shas = _repo(tmp_path / "repo", {"v0.6.0": 9, "v0.7.0": 10, "v0.13.0": 22})
    liste = _liste(tmp_path, _toml([("v0.7.0", shas["v0.7.0"], 10)]))
    assert upgrade.pruefe_liste(liste, upgrade.lese_tags(tmp_path / "repo"),
                                "0.13.0")["tags"] == ["v0.7.0"]


def test_gestrichen_mit_begruendung_deckt_ab(tmp_path):
    shas = _repo(tmp_path / "repo", {"v0.7.0": 10, "v0.9.0": 11})
    gestrichen = ('[[gestrichen]]\ntag = "v0.9.0"\nhoechste_migration = 11\n'
                  'begruendung = "Stand wird bewusst nicht mehr unterstützt (Test)"\n')
    liste = _liste(tmp_path, _toml([("v0.7.0", shas["v0.7.0"], 10)], gestrichen))
    bericht = upgrade.pruefe_liste(liste, upgrade.lese_tags(tmp_path / "repo"), "0.13.0")
    assert bericht["gestrichen"][0]["tag"] == "v0.9.0"


def test_untergrenze_pflicht(tmp_path):
    shas = _repo(tmp_path / "repo", {"v0.9.0": 11})
    liste = _liste(tmp_path, _toml([("v0.9.0", shas["v0.9.0"], 11)]))
    with pytest.raises(NachweisFehler, match=r"Untergrenze v0\.7\.0 fehlt"):
        upgrade.pruefe_liste(liste, upgrade.lese_tags(tmp_path / "repo"), "0.13.0")


def test_quelle_nur_server(tmp_path):
    shas = _repo(tmp_path / "repo", {"v0.7.0": 3})
    (tmp_path / "repo" / "anderes.txt").write_text("x", encoding="utf-8")
    anzahl = upgrade.beschaffe_quelle(tmp_path / "repo", Ausgang("v0.7.0", shas["v0.7.0"], 3, {}),
                                      tmp_path / "quelle")
    assert anzahl == 3 and sorted(p.name for p in (tmp_path / "quelle").iterdir()) == ["server"]


# --- Server-venv für die Migrationsproben ---------------------------------------------------------

@pytest.fixture
def server_venv() -> Path:
    verlange("server/.venv", SERVER_PYTHON.is_file(),
             "Migrations-Negativproben der Upgrade-Stufe (echtes db.migrate)")
    return SERVER_PYTHON


_MIGRIERE = ("import sys; from pathlib import Path; from scanview_server import db; "
             "c = db.connect(Path(sys.argv[1])); db.migrate(c); c.close()")


def _migriere(python: Path, db: Path, src: Path) -> None:
    subprocess.run([str(python), "-c", _MIGRIERE, str(db)], check=True, capture_output=True,
                   stdin=subprocess.DEVNULL, timeout=60,
                   env={"PYTHONPATH": str(src), "PATH": "/usr/bin:/bin"})


def _kopie(tmp_path: Path, name: str, dateien: dict[str, str], nur_bis: int | None = None) -> Path:
    return upgrade.kopie_mit_migration(SERVER / "src" / "scanview_server", tmp_path / name,
                                       dateien, nur_bis=nur_bis)


def _altdb(tmp_path: Path, python: Path, nur_bis: int = 20) -> Path:
    """Altstand wie 0.12.4 (bzw. bis `nur_bis`): Migrationen bis 0020, Projektzeile mit Schalter
    aus (nach 0021 angelegt bzw. per API ausgeschaltet), eine Messung."""
    db = tmp_path / "alt.sqlite"
    _migriere(python, db, _kopie(tmp_path, "src-alt", {}, nur_bis=nur_bis))
    conn = sqlite3.connect(db)
    conn.execute("INSERT INTO projekte (project_id, vorlage, angelegt_am, "
                 "panoramen_nur_freigegeben) VALUES ('egress-test', 'bestandsaufnahme', 1, 0)")
    conn.execute("INSERT INTO messungen (project_id, id, daten, erstellt_am, geaendert_am) "
                 "VALUES ('egress-test', 'M-1', ?, 5, 5)", (json.dumps(upgrade.MESSUNG),))
    conn.commit()
    conn.close()
    return db


def _messungen_aus(db: Path) -> list[dict[str, Any]]:
    conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        return [{"id": i, "version": v, "daten": json.loads(d)} for i, v, d in conn.execute(
            "SELECT id, version, daten FROM messungen WHERE geloescht_am IS NULL")]
    finally:
        conn.close()


def _nach_migration(tmp_path: Path, python: Path, src: Path, nur_bis: int = 20
                    ) -> tuple[AltStand, NeuStand, Path]:
    alt_db = _altdb(tmp_path, python, nur_bis)
    neu_db = tmp_path / "neu.sqlite"
    upgrade.sichere_db(alt_db, neu_db)
    _migriere(python, neu_db, src)
    alt = _alt(messungen=_messungen_aus(alt_db), db=upgrade.lies_db(alt_db, "egress-test"))
    neu = _neu(messungen=_messungen_aus(neu_db), db=upgrade.lies_db(neu_db, "egress-test"))
    return alt, neu, neu_db


def test_echte_migration_gruen(tmp_path, server_venv):
    """Gegenprobe zu 6: mit den echten HEAD-Migrationen sind Messung und Tor grün."""
    alt, neu, _ = _nach_migration(tmp_path, server_venv, _kopie(tmp_path, "src-neu", {}))
    assert neu.db.schalter == 1 and alt.db.schalter == 0
    assert upgrade.punkt_messung(alt, neu).ok
    assert upgrade.punkt_tor(_ausgang(), alt, neu).ok


def test_echte_migration_ab_0021_behaelt_die_einstellung(tmp_path, server_venv):
    """Ausgangsstand, der 0021 schon trägt (wie v0.12.5): HEAD spielt höchstens neuere, vom Tor
    unabhängige Migrationen ein (ab 0022), der per API ausgeschaltete Schalter bleibt 0, das
    Panorama für den Betrachter 200 — Punkt 6 grün."""
    n = upgrade.hoechste_migration(p.name for p in (SERVER / "src/scanview_server/migrations")
                                   .iterdir())
    alt, neu, _ = _nach_migration(tmp_path, server_venv, _kopie(tmp_path, "src-neu", {}), 21)
    neu.authz = {**neu.authz, "betrachter:pano": 200}
    assert alt.db.schalter == 0 and neu.db.schalter == 0 and neu.db.hoechste == n >= 21
    assert upgrade.punkt_tor(_ausgang(tag="v0.12.5", n=21), alt, neu).ok


@pytest.mark.parametrize("nur_bis", [20, 21])
def test_echte_kontroll_migration_macht_punkte_5_und_6_rot(tmp_path, server_venv, nur_bis):
    """`KONTROLL_SQL` als N+1 wirkt an beiden Arten von jüngstem Tag: vor 0021 (Schalter 1 → 0)
    und mit 0021 (Schalter 0 → 1, Panorama nachher 404)."""
    n = upgrade.hoechste_migration(p.name for p in (SERVER / "src/scanview_server/migrations")
                                   .iterdir())
    src = _kopie(tmp_path, "src-neu", {f"{n + 1:04d}_kontrolle.sql": upgrade.KONTROLL_SQL})
    alt, neu, _ = _nach_migration(tmp_path, server_venv, src, nur_bis)
    schalter_an = neu.db.schalter == 1
    neu.authz = {**neu.authz, "betrachter:pano": 404 if schalter_an else 200}
    a = _ausgang(tag="v0.12.5" if nur_bis >= 21 else "v0.12.4", n=nur_bis)
    punkte = upgrade.bewerte(a, alt, neu, n)
    assert upgrade.bewerte_kontrolle(n, neu.db.versionen, punkte)["punkte_rot"] == [1, 5, 6]


def test_np6_datenverlust_migration_macht_punkt_5_rot(tmp_path, server_venv):
    src = _kopie(tmp_path, "src-neu", {"0099_verlust.sql": "DELETE FROM messungen;\n"})
    alt, neu, _ = _nach_migration(tmp_path, server_venv, src)
    p = upgrade.punkt_messung(alt, neu)
    assert not p.ok and p.beleg["abweichungen"] == ["fehlt: M-1"]


def test_np6_0021_attrappe_ohne_update_macht_punkt_6_rot(tmp_path, server_venv):
    attrappe = (SERVER / "src/scanview_server/migrations/0021_panoramen_tor_bestand.sql"
                ).read_text(encoding="utf-8").replace(
        "UPDATE projekte SET panoramen_nur_freigegeben = 1;", "")
    assert "UPDATE" not in attrappe
    src = _kopie(tmp_path, "src-neu", {"0021_panoramen_tor_bestand.sql": attrappe})
    alt, neu, _ = _nach_migration(tmp_path, server_venv, src)
    p = upgrade.punkt_tor(_ausgang(), alt, neu)
    assert not p.ok and p.beleg["schalter_nachher"] == 0


def _freier_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _head_start(tmp_path: Path, src: Path, zustand: Path) -> None:
    daten = tmp_path / "data"
    daten.mkdir(exist_ok=True)
    port = _freier_port()
    umgebung = {**upgrade.dienst_umgebung(bau_umgebung(tmp_path / "umgebung"), SERVER, daten,
                                          zustand, port), "PYTHONPATH": str(src)}
    with upgrade.starte_dienst(upgrade.head_befehl(port), SERVER, umgebung,
                               tmp_path / "server.log", port):
        pass


def test_np5_kaputte_migration_head_start_rot(tmp_path, server_venv):
    src = _kopie(tmp_path, "src", {"0099_kaputt.sql": "DIES IST KEIN SQL;\n"})
    zustand = tmp_path / "state"
    zustand.mkdir()
    with pytest.raises(NachweisFehler) as e:
        _head_start(tmp_path, src, zustand)
    assert e.value.regel == "upgrade-start" and "syntax error" in e.value.text


def test_np5_migrationsluecke_head_start_rot(tmp_path, server_venv):
    zustand = tmp_path / "state"
    zustand.mkdir()
    conn = sqlite3.connect(zustand / "scanview.db")
    conn.execute("CREATE TABLE schema_version (version INTEGER NOT NULL)")
    conn.executemany("INSERT INTO schema_version VALUES (?)", [(1,), (3,)])
    conn.commit()
    conn.close()
    with pytest.raises(NachweisFehler) as e:
        _head_start(tmp_path, _kopie(tmp_path, "src", {}), zustand)
    assert e.value.regel == "upgrade-start" and "MigrationsLuecke" in e.value.text


# --- Prüfpunkte (Negativprobe 7) ------------------------------------------------------------------

def test_alle_punkte_gruen_bei_stimmigem_stand():
    assert _rot(upgrade.bewerte(_ausgang(), _alt(), _neu(), 21)) == set()


def test_np7_falsches_altpasswort_macht_punkt_2_rot():
    neu = _neu(anmeldung={**dict.fromkeys(upgrade.ROLLEN, 200), "admin": 401},
               konto_ids={"admin": None, "betrachter": 2, "bearbeiter": 3})
    assert _rot(upgrade.bewerte(_ausgang(), _alt(), neu, 21)) == {2}


def test_np7_andere_konto_id_macht_punkt_2_rot():
    neu = _neu(konto_ids={"admin": 9, "betrachter": 2, "bearbeiter": 3})
    assert 2 in _rot(upgrade.bewerte(_ausgang(), _alt(), neu, 21))


def test_np7_fehlendes_project_json_macht_punkt_4_rot():
    neu = _neu(manifest_sha256=None, authz={**_neu().authz, "admin-alt:manifest": 404})
    assert 4 in _rot(upgrade.bewerte(_ausgang(), _alt(), neu, 21))


def test_punkt_1_luecke_und_doppel_rot():
    assert not upgrade.punkt_migrationen([1, 2, 4], 4).ok
    assert not upgrade.punkt_migrationen([1, 2, 2, 3], 3).ok
    assert not upgrade.punkt_migrationen([1, 2, 3], 3).ok  # unter der Untergrenze 21
    assert upgrade.punkt_migrationen(list(range(1, 22)), 21).ok


def test_punkt_3_rolle_anders_rot():
    neu = _neu(projekte={"admin": "admin", "betrachter": None, "bearbeiter": "bearbeiter"})
    assert _rot(upgrade.bewerte(_ausgang(), _alt(), neu, 21)) == {3}


def test_punkt_5_neues_feld_ohne_begruendung_rot():
    neu = _neu(messungen=[{**MESSUNG, "unbekannt": 1}])
    assert "M-1: neues Feld unbekannt ohne Begründung" in \
        upgrade.punkt_messung(_alt(), neu).beleg["abweichungen"]


def test_punkt_5_daten_geaendert_rot():
    neu = _neu(messungen=[{**MESSUNG, "daten": {**upgrade.MESSUNG, "kind": "height"}}])
    assert not upgrade.punkt_messung(_alt(), neu).ok


def test_punkt_6_gegenkontrollen():
    """Die 404 ist nur dann das Tor, wenn Betrachter→project.json und Bearbeiter→Pano 200 sind."""
    for schluessel in ("betrachter:manifest", "bearbeiter:pano"):
        neu = _neu(authz={**_neu().authz, schluessel: 404})
        assert not upgrade.punkt_tor(_ausgang(), _alt(), neu).ok
    alt = _alt(authz={**_alt().authz, "betrachter:pano": 404})
    assert not upgrade.punkt_tor(_ausgang(), alt, _neu()).ok


def test_punkt_6_ausgang_mit_0021_einstellung_bleibt():
    """Stand ab 0021 (v0.12.5): kein Übergang erwartet — Schalter 0 → 0, Betrachter→Pano 200 → 200
    ist grün; ein still geschlossenes Tor (Schalter 1 bzw. 404) ist rot, ebenso fehlende
    Gegenkontrollen. Mit der alten Erwartung (0 → 1, 200 → 404) wäre der Prod-Pfad nie grün."""
    a = _ausgang(tag="v0.12.5", n=21)
    alt = _alt(db=DbStand(list(range(1, 22)), 0, zeile=True))
    neu = _neu(db=DbStand(list(range(1, 22)), 0, zeile=True),
               authz={**_neu().authz, "betrachter:pano": 200})
    p = upgrade.punkt_tor(a, alt, neu)
    assert p.ok and p.beleg["erwartung"]["schalter_nachher"] == 0
    assert not upgrade.punkt_tor(a, alt, _neu(db=DbStand(list(range(1, 22)), 1, zeile=True))).ok
    assert not upgrade.punkt_tor(a, alt, _neu(db=neu.db)).ok
    for schluessel in ("betrachter:manifest", "bearbeiter:pano"):
        assert not upgrade.punkt_tor(a, alt, _neu(db=neu.db,
                                                  authz={**neu.authz, schluessel: 404})).ok
    assert not upgrade.punkt_tor(_ausgang(), alt, neu).ok


def test_kontrollprobe_wirkt_am_ausgang_mit_0021():
    """Jüngster Tag trägt 0021: die Kontroll-Migration kehrt den Schalter um (0 → 1, Panorama 404)
    und löscht die Messung — Punkte 5 und 6 rot, Probe wirksam."""
    a = _ausgang(tag="v0.12.5", n=21)
    alt = _alt(db=DbStand(list(range(1, 22)), 0, zeile=True))
    neu = _neu(messungen=[], db=DbStand(list(range(1, 23)), 1, zeile=True))
    punkte = upgrade.bewerte(a, alt, neu, 21)
    assert upgrade.bewerte_kontrolle(21, neu.db.versionen, punkte)["punkte_rot"] == [1, 5, 6]
    assert "1 - panoramen_nur_freigegeben" in upgrade.KONTROLL_SQL


def test_punkt_6_vor_0016_spalte_fehlt():
    alt = _alt(db=DbStand(list(range(1, 11)), None, "Spalte fehlt", zeile=True))
    assert upgrade.punkt_tor(_ausgang(schalter=False, tag="v0.7.0", n=10), alt, _neu()).ok
    assert not upgrade.punkt_tor(_ausgang(schalter=True), alt, _neu()).ok


def test_punkt_6_ohne_projektzeile_vorher_rot():
    """Ohne Zeile in `projekte` greift unter HEAD die Code-Vorgabe — das Tor wäre auch ohne 0021
    zu; vor 0016 belegt nur die Zeile, dass `einrichten` wirklich gelaufen ist."""
    alt = _alt(db=DbStand(list(range(1, 11)), None, "Zeile fehlt"))
    p = upgrade.punkt_tor(_ausgang(schalter=False, tag="v0.7.0", n=10), alt, _neu())
    assert not p.ok and p.beleg["projektzeile_vorher"] is False
    neu = _neu(db=DbStand(list(range(1, 22)), None, "Zeile fehlt"))
    assert not upgrade.punkt_tor(_ausgang(), _alt(), neu).ok


@pytest.mark.parametrize(("schema", "zeile", "grund", "vorhanden"), [
    ("", False, "Tabelle projekte fehlt", False),
    ("CREATE TABLE projekte (project_id TEXT PRIMARY KEY)", False, "Zeile fehlt", False),
    ("CREATE TABLE projekte (project_id TEXT PRIMARY KEY)", True, "Spalte fehlt", True),
])
def test_lies_db_trennt_tabelle_zeile_und_spalte(tmp_path, schema, zeile, grund, vorhanden):
    pfad = tmp_path / "alt.sqlite"
    conn = sqlite3.connect(pfad)
    conn.execute("CREATE TABLE schema_version (version INTEGER NOT NULL)")
    conn.execute("INSERT INTO schema_version VALUES (10)")
    if schema:
        conn.execute(schema)
    if zeile:
        conn.execute("INSERT INTO projekte VALUES ('egress-test')")
    conn.commit()
    conn.close()
    stand = upgrade.lies_db(pfad, "egress-test")
    assert (stand.schalter, stand.schalter_grund, stand.zeile) == (None, grund, vorhanden)


def test_punkt_4_karte_ohne_werte_rot():
    """Liefert die alte API andere Feldnamen, ist die Karte leer — kein Grün auf Nichts."""
    leer = {"titel": None, "punkte": None}
    assert 4 in _rot(upgrade.bewerte(_ausgang(), _alt(karte=leer), _neu(karte=leer), 21))


# --- Negativprobe 8: Altstand unecht --------------------------------------------------------------

def test_np8_api_version_anders_ist_rot():
    with pytest.raises(NachweisFehler, match=r"Altstand unecht.*0\.13\.0") as e:
        upgrade.pruefe_echtheit(_ausgang(), _alt(version_api="0.13.0"))
    assert e.value.regel == "upgrade-echtheit"


def test_np8_migration_vorher_anders_ist_rot():
    with pytest.raises(NachweisFehler, match="höchste Migration vor dem Upgrade 0021"):
        upgrade.pruefe_echtheit(_ausgang(), _alt(db=DbStand(list(range(1, 22)), 1)))


def test_echtheit_gruen():
    assert upgrade.pruefe_echtheit(_ausgang(), _alt()) == {"version_api": "0.12.3",
                                                            "migration_vorher": 19}


# --- Negativprobe 9: Kontrollprobe unwirksam ------------------------------------------------------

def test_np9_kontrollprobe_ohne_n_plus_1_ist_rot():
    punkte = upgrade.bewerte(_ausgang(), _alt(), _neu(messungen=[]), 21)
    with pytest.raises(NachweisFehler, match="Kontrollprobe ungültig") as e:
        upgrade.bewerte_kontrolle(21, list(range(1, 22)), punkte)
    assert e.value.regel == "upgrade-kontrolle"


def test_np9_kontrollprobe_mit_gruenen_punkten_ist_rot():
    neu = _neu(db=DbStand(list(range(1, 23)), 1, zeile=True))
    punkte = upgrade.bewerte(_ausgang(), _alt(), neu, 21)
    with pytest.raises(NachweisFehler, match="Kontrollprobe unwirksam"):
        upgrade.bewerte_kontrolle(21, list(range(1, 23)), punkte)


def test_kontrollprobe_wirksam():
    neu = _neu(messungen=[], db=DbStand(list(range(1, 23)), 0, zeile=True),
               authz={**_neu().authz, "betrachter:pano": 200})
    punkte = upgrade.bewerte(_ausgang(), _alt(), neu, 21)
    assert upgrade.bewerte_kontrolle(21, neu.db.versionen, punkte)["punkte_rot"] == [1, 5, 6]


# --- Negativprobe 10: Port und Frist --------------------------------------------------------------

def test_np10_port_belegt_ist_rot(tmp_path):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        s.listen()
        port = int(s.getsockname()[1])
        with pytest.raises(NachweisFehler, match=f"Port.*{port}.*belegt"):
            upgrade.starte_dienst(["true"], tmp_path, {}, tmp_path / "log", port)
    assert not (tmp_path / "log").exists()


def test_np10_befehl_ueber_frist_ist_rot():
    with pytest.raises(NachweisFehler, match="Frist") as e:
        ausfuehren(["sleep", "5"], "upgrade-bau", timeout=0.2)
    assert e.value.regel == "upgrade-bau"


def _worktree(tmp_path: Path, tags: dict[str, int]) -> tuple[Path, Path]:
    repo = tmp_path / "repo"
    shas = _repo(repo, tags)
    wt = tmp_path / "wt"
    (wt / "server" / ".venv").mkdir(parents=True)
    (wt / "nachweise").mkdir()
    (wt / upgrade.LISTE).write_text(_toml([(t, shas[t], n) for t, n in tags.items()]),
                                    encoding="utf-8")
    mig = wt / upgrade.MIGRATIONEN
    mig.mkdir(parents=True)
    (mig / "0021_x.sql").write_text("SELECT 1;\n", encoding="utf-8")
    (wt / upgrade.PAKET).mkdir(parents=True)
    (wt / upgrade.PAKET / "project.json").write_text('{"projectId": "egress-test"}',
                                                     encoding="utf-8")
    return repo, wt


def _fake_tag(schlafen: float = 0.0, rot: list[str] | None = None, bericht: Any = None):
    def je_tag(ctx: upgrade.Kontext, a: Ausgang) -> TagErgebnis:
        time.sleep(schlafen)
        return TagErgebnis(a, bericht or {"tag": a.tag, "punkte": []}, rot or [])
    return je_tag


def _fake_kontrolle(ctx: upgrade.Kontext, e: TagErgebnis) -> dict[str, Any]:
    return {"tag": e.ausgang.tag, "ergebnis": "wirksam", "punkte": []}


def _fake_rueckweg(ctx: upgrade.Kontext, e: TagErgebnis) -> dict[str, Any]:
    return {"tag": e.ausgang.tag, "punkte": [], "rot": [], "kontrolle": {"ergebnis": "wirksam"}}


def test_np10_gesamtfrist_ueberschritten_ist_rot(tmp_path):
    repo, wt = _worktree(tmp_path, {"v0.7.0": 10, "v0.9.0": 11})
    with pytest.raises(NachweisFehler, match=r"Gesamtfrist.*v0\.9\.0") as e:
        upgrade.pruefen(repo, wt, "0.13.0", tmp_path / "berichte", tmp_path / "arbeit",
                        je_tag=_fake_tag(schlafen=0.3), kontrolle=_fake_kontrolle,
                        rueckweg=_fake_rueckweg,
                        frist_sekunden=0.2)
    assert e.value.regel == "upgrade-frist"


# --- Ablauf der Stufe mit Attrappen ---------------------------------------------------------------

def test_pruefen_schreibt_tagberichte_und_meldet_rote_punkte(tmp_path):
    repo, wt = _worktree(tmp_path, {"v0.7.0": 10, "v0.9.0": 11})
    e = upgrade.pruefen(repo, wt, "0.13.0", tmp_path / "berichte", tmp_path / "arbeit",
                        je_tag=_fake_tag(rot=["Punkt 5 (messung)"]), kontrolle=_fake_kontrolle,
                        rueckweg=_fake_rueckweg)
    assert sorted(p.name for p in (tmp_path / "berichte").iterdir()) == [
        "upgrade-v0.7.0.json", "upgrade-v0.9.0.json"]
    assert not (tmp_path / "berichte" / "upgrade.json").exists()  # schreibt die Kette
    assert e.blockiert == ["Punkt 5 (messung)", "Punkt 5 (messung)"]
    assert e.bericht["abdeckung"]["tags"] == ["v0.7.0", "v0.9.0"]
    assert e.bericht["kontrollprobe"]["ergebnis"] == "wirksam"


def test_pruefen_braucht_die_server_venv(tmp_path):
    repo, wt = _worktree(tmp_path, {"v0.7.0": 10})
    (wt / "server" / ".venv").rmdir()
    with pytest.raises(NachweisFehler) as e:
        upgrade.pruefen(repo, wt, "0.13.0", tmp_path / "b", tmp_path / "a",
                        je_tag=_fake_tag(), kontrolle=_fake_kontrolle, rueckweg=_fake_rueckweg)
    assert e.value.regel == "release-reihenfolge"


def test_bericht_ohne_zugangswerte(tmp_path):
    with pytest.raises(NachweisFehler, match="Zugangswert"):
        upgrade.geheimnisfrei('{"x": "geheim-cookie"}', ["geheim-cookie"])
    upgrade.geheimnisfrei('{"x": 1}', ["geheim-cookie", ""])


def test_umgebung_aus_der_alten_config(tmp_path):
    config = tmp_path / "server" / "src" / "scanview_server" / "config.py"
    config.parent.mkdir(parents=True)
    config.write_text('need("SCANVIEW_DATA")\nneed("SCANVIEW_NEU")\n', encoding="utf-8")
    with pytest.raises(NachweisFehler, match="SCANVIEW_NEU"):
        upgrade.dienst_umgebung({}, tmp_path / "server", tmp_path, tmp_path, 1)
    config.write_text('need("SCANVIEW_DATA")\nneed("SCANVIEW_ORIGIN")\n', encoding="utf-8")
    u = upgrade.dienst_umgebung({}, tmp_path / "server", tmp_path, tmp_path, 18098)
    assert u["SCANVIEW_ORIGIN"] == "http://127.0.0.1:18098" and u["UV_OFFLINE"] == "1"


# --- Stufe in der Kette ---------------------------------------------------------------------------

def _lauf(tmp_path: Path) -> release.Lauf:
    return release.Lauf(repo=tmp_path / "repo", commit="HEAD", version="0.13.0",
                        archiv=tmp_path / "archiv", schluessel=tmp_path / "key",
                        export_ziel=tmp_path / "export", bestaetigt=None, trocken=True,
                        arbeitsordner=tmp_path / "arbeit", cache=tmp_path / "cache",
                        melde=lambda _z: None)


def test_stufe_upgrade_bestanden(tmp_path, monkeypatch):
    from scanview_nachweise.artefakte import Netzschritt
    lauf = _lauf(tmp_path)
    schritt = Netzschritt(["uv", "sync"], "upgrade/v0.7.0/quelle/server", "2026-11-11T00:00:00")
    monkeypatch.setattr(upgrade, "pruefen", lambda *a: upgrade.Ergebnis(
        {"blockierend": []}, [], [schritt]))
    assert release.stufe_upgrade(lauf) == {"blockierend": []}
    assert lauf.pruefungen["upgrade"] == "bestanden" and lauf.netzschritte == [schritt]


def test_stufe_upgrade_rot_blockiert(tmp_path, monkeypatch):
    lauf = _lauf(tmp_path)
    monkeypatch.setattr(upgrade, "pruefen", lambda *a: upgrade.Ergebnis(
        {}, ["v0.7.0 Punkt 6 (panoramen-tor)"], []))
    with pytest.raises(NachweisFehler, match="Punkt 6") as e:
        release.stufe_upgrade(lauf)
    assert e.value.regel == "upgrade-gate" and "upgrade" not in lauf.pruefungen


# --- Rückweg-Probe --------------------------------------------------------------------------------

def _rueck(**aendern: Any) -> NeuStand:
    """Stand des alten Servers nach der Wiederherstellung: genau wie vorher."""
    r = _neu(version_api="0.12.3", messungen=[dict(MESSUNG)],
             authz={"admin-alt:manifest": 200, "betrachter:manifest": 200,
                    "betrachter:pano": 200, "bearbeiter:pano": 200},
             db=DbStand(list(range(1, 20)), 0, zeile=True))
    for k, v in aendern.items():
        setattr(r, k, v)
    return r


def test_rueckweg_gruen_wenn_alles_wie_vorher():
    punkte = upgrade.bewerte_rueckweg(_ausgang(), _alt(), _rueck())
    assert [p.nr for p in punkte] == list(range(1, 8)) and all(p.ok for p in punkte)


@pytest.mark.parametrize(("aenderung", "rot"), [
    ({"version_api": "0.13.0"}, "version-alt"),
    ({"db": DbStand(list(range(1, 22)), 0, zeile=True)}, "migrationen-alt"),
    ({"messungen": []}, "messung"),
    ({"authz": {"admin-alt:manifest": 200, "betrachter:manifest": 200,
                "betrachter:pano": 404, "bearbeiter:pano": 200}}, "rechte"),
    ({"anmeldung": {**dict.fromkeys(upgrade.ROLLEN, 200), "betrachter": 401}},
     "anmeldung-altkonto"),
])
def test_rueckweg_abweichung_ist_rot(aenderung, rot):
    punkte = upgrade.bewerte_rueckweg(_ausgang(), _alt(), _rueck(**aenderung))
    assert [p.name for p in punkte if not p.ok] == [rot]


def _rueckweg_ctx(tmp_path: Path, kontroll_db: bool = True) -> upgrade.Kontext:
    ctx = upgrade.Kontext(tmp_path, tmp_path, tmp_path / "upgrade", tmp_path / "b", 21,
                          upgrade.Frist(60), {}, "egress-test")
    if kontroll_db:
        (ctx.ordner / "kontrolle" / "state").mkdir(parents=True)
        (ctx.ordner / "kontrolle" / "state" / "scanview.db").write_bytes(b"")
    return ctx


def _juengster(tmp_path: Path) -> TagErgebnis:
    return TagErgebnis(_ausgang(), {}, [], _alt(), tmp_path / "v0.12.3")


@pytest.mark.parametrize(("kontrollstand", "wirksam"), [
    ((None, "Migration 0022 unbekannt"), True),          # alter Server startet nicht
    ((_rueck(messungen=[]), None), True),                # startet, Messung fehlt
    ((_rueck(), None), False),                           # bliebe grün: Probe prüft nichts
])
def test_rueckwegprobe_mit_kontrolle(tmp_path, monkeypatch, kontrollstand, wirksam):
    def lesen(ctx, e, db, ordner):
        return kontrollstand if "kontrolle" in db.parts else (_rueck(), None)
    monkeypatch.setattr(upgrade, "_rueck_lesen", lesen)
    if wirksam:
        bericht = upgrade.rueckwegprobe(_rueckweg_ctx(tmp_path), _juengster(tmp_path))
        assert bericht["rot"] == [] and bericht["kontrolle"]["ergebnis"] == "wirksam"
    else:
        with pytest.raises(NachweisFehler) as e:
            upgrade.rueckwegprobe(_rueckweg_ctx(tmp_path), _juengster(tmp_path))
        assert e.value.regel == "upgrade-rueckweg-kontrolle"


def test_rueckweg_alter_server_startet_nicht_ist_rot(tmp_path, monkeypatch):
    def lesen(ctx, e, db, ordner):
        return (None, "Migrationsfehler") if "kontrolle" not in db.parts else (None, "x")
    monkeypatch.setattr(upgrade, "_rueck_lesen", lesen)
    bericht = upgrade.rueckwegprobe(_rueckweg_ctx(tmp_path), _juengster(tmp_path))
    assert bericht["rot"] == ["Rückweg v0.12.3 Punkt 1 (start-alt)"]


def test_rueckweg_ohne_kontrolldatenbank_bricht_ab(tmp_path, monkeypatch):
    monkeypatch.setattr(upgrade, "_rueck_lesen", lambda *a: (_rueck(), None))
    with pytest.raises(NachweisFehler) as e:
        upgrade.rueckwegprobe(_rueckweg_ctx(tmp_path, kontroll_db=False), _juengster(tmp_path))
    assert e.value.regel == "upgrade-rueckweg-kontrolle"


def test_pruefen_rote_rueckweg_punkte_blockieren(tmp_path):
    repo, wt = _worktree(tmp_path, {"v0.7.0": 10})
    e = upgrade.pruefen(repo, wt, "0.13.0", tmp_path / "berichte", tmp_path / "arbeit",
                        je_tag=_fake_tag(), kontrolle=_fake_kontrolle,
                        rueckweg=lambda c, t: {"rot": ["Rückweg v0.7.0 Punkt 6 (messung)"]})
    assert e.blockiert == ["Rückweg v0.7.0 Punkt 6 (messung)"]
    assert e.bericht["rueckweg"]["rot"] == ["Rückweg v0.7.0 Punkt 6 (messung)"]
