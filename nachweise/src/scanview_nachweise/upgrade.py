"""Upgrade-Prüfung der Release-Kette (Stufe `upgrade`, Kontrolle K-UPGRADE-PFAD):
eine Datenbank samt Paketordner, die der Server eines **alten Tags** selbst angelegt hat, läuft
unter dem Server des **eingefrorenen Release-Worktrees** weiter — Migrationen lückenlos, nichts
verloren, nichts sichtbar, was gesperrt sein muss.

Je Eintrag der Ausgangsliste (`nachweise/upgrade-ausgang.toml`, ein Tag je Schema-Stand ab 0.7.0,
SHA-gepinnt, mit Abdeckungs-Wächter):

1. Quelle: Tag-SHA gegen die Liste (im Haupt-Repo), dann nur `server/` per `git archive` entpacken
   (kein Worktree, nichts aufzuräumen nach einem Abbruch).
2. Bau: `uv sync --locked --no-dev --python 3.11` mit einem für alle Tags gemeinsamen uv-Cache
   (`werkzeuge.bau_umgebung`, kein Python-Download) — der einzige Netzschritt je Tag.
3. Alter Server auf 127.0.0.1:`ALT_PORT` (Umgebung aus den `need(...)`-Variablen der alten
   `config.py`), Konten über die alte CLI, Anmeldung über die alte API, Testpaket aus dem Worktree
   als Datenbeigabe, Projekt eingerichtet (Panoramen-Schalter ausdrücklich aus, wo es ihn gibt),
   eine Messung; Schnappschuss nur aus den Antworten des alten Servers.
4. Echtheit des Altstands: API-Version = Tag, höchste Migration nach dem Stopp = Liste (sonst liefe
   unbemerkt HEAD-Code und alles wäre trivial grün).
5. HEAD-Server auf 127.0.0.1:`NEU_PORT` auf genau diesem Zustand und Datenordner; die sechs
   Prüfpunkte (`bewerte`) mit Beleg.

Danach einmal je Lauf die **Kontrollprobe** am jüngsten Tag: HEAD auf einer unberührten Kopie der
alten Datenbank, dazu eine Kopie von `scanview_server` (vorangestellt per `PYTHONPATH`) mit einer
zusätzlichen Migration, die Messungen löscht und den Schalter umkehrt. Sie muss geladen werden
(N+1 in `schema_version`) und die Prüfpunkte 5 und 6 rot machen — sonst prüft die Stufe nichts.

Ports `ALT_PORT`/`NEU_PORT` sind fest (nicht die von Fuzzing und Egress) und müssen frei sein; alter
und neuer Server laufen nie gleichzeitig. Jeder Teilprozess hat eine Frist, dazu gilt eine
Gesamtfrist. Passwörter, Cookies und Einladungstoken liegen nur im Speicher; jeder Bericht wird vor
dem Schreiben darauf geprüft. Wegwerf-Ordner liegen unter `<arbeitsordner>/upgrade/`; `.venv` und
Quelle jedes Tags werden gleich danach gelöscht.

KI-Parität (ki-paritaet): nicht anwendbar — reine Release-Prüfung, keine Produktfunktion."""

from __future__ import annotations

import hashlib
import io
import json
import re
import secrets
import shutil
import sqlite3
import subprocess
import tarfile
import time
import tomllib
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Any

from . import fuzzing
from .artefakte import Netzschritt
from .fehler import NachweisFehler
from .werkzeuge import ausfuehren, bau_umgebung, gefilterte_umgebung, git_befehl, keine_git_filter

ALT_PORT = 18098
NEU_PORT = 18099
LISTE = Path("nachweise/upgrade-ausgang.toml")
PAKET = Path("nachweise/tests/fixtures/egress/paket")
SERVER_PAKET = Path("server/src/scanview_server")
MIGRATIONEN = SERVER_PAKET / "migrations"
#: Zugesagte Untergrenze („Upgrade von jeder 0.7+-Version“).
UNTERGRENZE = "v0.7.0"
#: 0021 schließt das Panoramen-Tor im Bestand. Ausgangsstände darunter müssen den Übergang zeigen;
#: Stände, die 0021 schon tragen, müssen die Einstellung des Projekts unverändert behalten.
TOR_MIGRATION = 21
#: Untergrenze für N (höchste Migration des Worktrees): mindestens das Panoramen-Tor im Bestand.
MIN_MIGRATION = TOR_MIGRATION
FAEHIGKEITEN = frozenset({"panoramen_schalter"})
FRIST_SEKUNDEN = 900.0
SYNC_SEKUNDEN = 600.0
BEFEHL_SEKUNDEN = 120.0
STOP_SEKUNDEN = 20.0
PYTHON = "3.11"
ROLLEN = ("admin", "betrachter", "bearbeiter")
PANO = "panos/S001/px/64.jpg"
MANIFEST = "project.json"
BERICHT_TAG = "upgrade-{}.json"
_TAG = re.compile(r"v(\d+)\.(\d+)\.(\d+)")
_MIGRATION = re.compile(r"(\d{4})_[a-z0-9_]+\.sql")
_NEED = re.compile(r"need\(\s*[\"']([A-Z0-9_]+)[\"']\s*\)")
_EINLADUNG = re.compile(r"#t=([A-Za-z0-9_-]+)\s*$")
_ANMELDEWERT = re.compile(r"[A-Za-z0-9._~+/=-]+")
_AUSZUG = 1500
_MIN_BEGRUENDUNG = 20
#: Felder, die HEAD bei einer Messung zusätzlich liefert (alte Antworten kennen sie nicht). Jedes
#: andere neue Feld oder jede Abweichung eines alten Felds macht Prüfpunkt 5 rot.
NEUE_MESSFELDER: dict[str, str] = {
    "herkunft": "Migration 0013 (KI-Vorschläge): Bestand bekommt den Standard „mensch“",
    "pruefstand": "Migration 0013: Bestand bekommt den Standard „gueltig“",
    "loeschenVorgeschlagen": "Migration 0013: Bestand ohne Löschvorschlag (null)",
    "grundlage": "seit 0.12.5 (P19-4, b83f882) beim Lesen abgeleitet, keine Migration: "
                 "Bestand ohne pointSources bekommt „angegeben“ (genauigkeit.grundlage)",
}
#: Die eine Messung, die der alte Server anlegt (über seine API, nie direkt in die Datenbank).
MESSUNG = {"kind": "distance", "points": [[0.0, 0.0, 0.0], [1.5, 0.0, 0.0]]}
#: Zusätzliche Migration der Kontrollprobe (Datenverlust und umgekehrter Schalter — umgekehrt statt
#: auf 0 gesetzt, damit sie auch an einem Ausgangsstand ab `TOR_MIGRATION` wirkt, dessen Schalter
#: unverändert 0 bleiben muss).
KONTROLL_SQL = ("DELETE FROM messungen;\n"
                "UPDATE projekte SET panoramen_nur_freigegeben = 1 - panoramen_nur_freigegeben;\n")


def _jetzt() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def versionstupel(tag: str) -> tuple[int, int, int]:
    m = _TAG.fullmatch(tag)
    if m is None:
        raise NachweisFehler("upgrade-liste", f"„{tag}“ ist kein Tag vX.Y.Z")
    return int(m[1]), int(m[2]), int(m[3])


# --- Ausgangsliste -------------------------------------------------------------------------------

@dataclass(frozen=True)
class Ausgang:
    tag: str
    commit: str
    hoechste_migration: int
    faehigkeiten: Mapping[str, bool]

    @property
    def version(self) -> str:
        return self.tag[1:]

    def kann(self, faehigkeit: str) -> bool:
        return bool(self.faehigkeiten.get(faehigkeit, False))


@dataclass(frozen=True)
class Gestrichen:
    """Bewusst gestrichener Schema-Stand (mit Begründung): der Wächter verlangt ihn nicht mehr."""

    tag: str
    hoechste_migration: int
    begruendung: str


@dataclass(frozen=True)
class Liste:
    ausgaenge: tuple[Ausgang, ...]
    gestrichen: tuple[Gestrichen, ...] = ()


def _listenfehler(pfad: Path, text: str) -> NachweisFehler:
    return NachweisFehler("upgrade-liste", f"{pfad}: {text}")


def _ganzzahl(wert: object) -> bool:
    return isinstance(wert, int) and not isinstance(wert, bool) and wert > 0


def _ausgang(nr: int, t: object, pfad: Path) -> Ausgang:
    if not isinstance(t, dict) or set(t) != {"tag", "commit", "hoechste_migration",
                                             "faehigkeiten"}:
        raise _listenfehler(pfad, f"ausgang {nr}: genau tag, commit, hoechste_migration, "
                                  "faehigkeiten")
    tag, commit, hoechste, faeh = (t["tag"], t["commit"], t["hoechste_migration"],
                                   t["faehigkeiten"])
    if not isinstance(tag, str) or _TAG.fullmatch(tag) is None:
        raise _listenfehler(pfad, f"ausgang {nr}: tag „{tag}“ ist kein vX.Y.Z")
    if not isinstance(commit, str) or re.fullmatch(r"[0-9a-f]{40}", commit) is None:
        raise _listenfehler(pfad, f"{tag}: commit ist keine volle SHA")
    if not _ganzzahl(hoechste):
        raise _listenfehler(pfad, f"{tag}: hoechste_migration muss eine Zahl > 0 sein")
    if (not isinstance(faeh, dict) or set(faeh) - FAEHIGKEITEN
            or not all(isinstance(v, bool) for v in faeh.values())):
        raise _listenfehler(pfad, f"{tag}: faehigkeiten nur {sorted(FAEHIGKEITEN)} als bool")
    return Ausgang(tag, commit, hoechste, dict(faeh))


def _gestrichen(nr: int, t: object, pfad: Path) -> Gestrichen:
    if not isinstance(t, dict) or set(t) != {"tag", "hoechste_migration", "begruendung"}:
        raise _listenfehler(pfad, f"gestrichen {nr}: genau tag, hoechste_migration, begruendung")
    tag, hoechste, grund = t["tag"], t["hoechste_migration"], t["begruendung"]
    if not isinstance(tag, str) or _TAG.fullmatch(tag) is None or not _ganzzahl(hoechste):
        raise _listenfehler(pfad, f"gestrichen {nr}: tag vX.Y.Z und hoechste_migration > 0")
    if not isinstance(grund, str) or len(grund.strip()) < _MIN_BEGRUENDUNG:
        raise _listenfehler(pfad, f"gestrichen {tag}: Begründung ≥ {_MIN_BEGRUENDUNG} Zeichen")
    return Gestrichen(tag, hoechste, grund.strip())


def lade_liste(pfad: Path) -> Liste:
    """Ausgangsliste lesen; fehlende, leere oder fehlerhafte Datei → `upgrade-liste`."""
    try:
        roh = tomllib.loads(pfad.read_text(encoding="utf-8"))
    except OSError as e:
        raise _listenfehler(pfad, f"nicht lesbar ({e.strerror})") from None
    except tomllib.TOMLDecodeError as e:
        raise _listenfehler(pfad, f"kein gültiges TOML ({e})") from None
    unbekannt = sorted(set(roh) - {"ausgang", "gestrichen"})
    if unbekannt:
        raise _listenfehler(pfad, f"unbekannte Schlüssel {unbekannt}")
    ausgaenge = tuple(_ausgang(i, t, pfad) for i, t in enumerate(roh.get("ausgang", []), 1))
    gestrichen = tuple(_gestrichen(i, t, pfad) for i, t in enumerate(roh.get("gestrichen", []), 1))
    if not ausgaenge:
        raise _listenfehler(pfad, "keine Ausgangstags — die Stufe prüft sonst nichts")
    tags = [a.tag for a in ausgaenge] + [g.tag for g in gestrichen]
    doppelt = sorted({t for t in tags if tags.count(t) > 1})
    if doppelt:
        raise _listenfehler(pfad, f"Tag doppelt: {', '.join(doppelt)}")
    return Liste(tuple(sorted(ausgaenge, key=lambda a: versionstupel(a.tag))), gestrichen)


# --- Tags im Repo, Abdeckungs-Wächter ------------------------------------------------------------

@dataclass(frozen=True)
class TagStand:
    sha: str
    hoechste_migration: int


def hoechste_migration(namen: Iterable[str]) -> int:
    """Höchste Nummer unter den Migrationsdateien `NNNN_name.sql` (0 = keine)."""
    return max((int(m[1]) for n in namen if (m := _MIGRATION.fullmatch(n))), default=0)


def _git(repo: Path, *args: str, regel: str = "upgrade-quelle") -> str:
    return ausfuehren(git_befehl(*args, repo=repo), regel, timeout=BEFEHL_SEKUNDEN).stdout.strip()


def _tag_sha(repo: Path, tag: str) -> str | None:
    try:
        return _git(repo, "rev-parse", "--verify", "-q", "--end-of-options",
                    f"refs/tags/{tag}^{{commit}}")
    except NachweisFehler:
        return None


def lese_tags(repo: Path) -> dict[str, TagStand]:
    """Alle Tags `vX.Y.Z` des Repos mit Commit-SHA und höchster Migration ihres Baums."""
    namen = _git(repo, "for-each-ref", "--format=%(refname)", "refs/tags/").splitlines()
    tags: dict[str, TagStand] = {}
    for ref in namen:
        tag = ref.removeprefix("refs/tags/")
        if _TAG.fullmatch(tag) is None:
            continue
        sha = _tag_sha(repo, tag)
        if sha is None:
            continue
        try:
            dateien = _git(repo, "ls-tree", "--name-only", f"{sha}:{MIGRATIONEN.as_posix()}")
        except NachweisFehler:
            dateien = ""
        tags[tag] = TagStand(sha, hoechste_migration(dateien.splitlines()))
    return tags


def _eintrag_fehler(a: Ausgang, tags: Mapping[str, TagStand], version: str) -> list[str]:
    stand = tags.get(a.tag)
    if stand is None:
        return [f"{a.tag}: Tag fehlt im Repo"]
    fehler: list[str] = []
    if stand.sha != a.commit:
        fehler.append(f"{a.tag}: Tag zeigt auf {stand.sha[:12]}, die Liste pinnt "
                      f"{a.commit[:12]} (Tag verschoben?)")
    if stand.hoechste_migration != a.hoechste_migration:
        fehler.append(f"{a.tag}: höchste Migration im Tag {stand.hoechste_migration:04d}, in der "
                      f"Liste {a.hoechste_migration:04d}")
    if versionstupel(a.tag) >= versionstupel(f"v{version}"):
        fehler.append(f"{a.tag}: nicht älter als die Release-Version {version}")
    return fehler


def _abdeckung_fehler(liste: Liste, tags: Mapping[str, TagStand], version: str) -> list[str]:
    unten, oben = versionstupel(UNTERGRENZE), versionstupel(f"v{version}")
    staende: dict[int, list[str]] = {}
    for tag, stand in tags.items():
        if unten <= versionstupel(tag) < oben:
            staende.setdefault(stand.hoechste_migration, []).append(tag)
    abgedeckt = ({a.hoechste_migration for a in liste.ausgaenge}
                 | {g.hoechste_migration for g in liste.gestrichen})
    return [f"Schema-Stand {nr:04d} (Tags {', '.join(sorted(staende[nr], key=versionstupel))}) "
            "fehlt in der Ausgangsliste" for nr in sorted(set(staende) - abgedeckt)]


def version_ueber_allen_tags(tags: Iterable[str]) -> str:
    """Nächste Minor-Version über dem jüngsten Tag (ohne Tags: über der Untergrenze). Für den
    pytest-Wächter: mit der Arbeitsversion fiele genau der jüngste Tag immer heraus (zwischen zwei
    Releases ist sie gleich diesem Tag), und eine veraltete Liste fiele erst im Release-Lauf auf."""
    hoechste = max((versionstupel(t) for t in tags), default=versionstupel(UNTERGRENZE))
    return f"{hoechste[0]}.{hoechste[1] + 1}.0"


def pruefe_liste(liste: Liste, tags: Mapping[str, TagStand], version: str) -> dict[str, Any]:
    """Jeder Eintrag: Tag vorhanden, SHA wie gepinnt, Migration wie gelistet, älter als das
    Release; Untergrenze enthalten; jeder Schema-Stand der Tags ab `UNTERGRENZE` unter der
    Release-Version abgedeckt (Wächter). Sonst `upgrade-liste` mit allen Gründen."""
    fehler = [f for a in liste.ausgaenge for f in _eintrag_fehler(a, tags, version)]
    if UNTERGRENZE not in {a.tag for a in liste.ausgaenge}:
        fehler.append(f"Untergrenze {UNTERGRENZE} fehlt in der Ausgangsliste")
    for g in liste.gestrichen:
        stand = tags.get(g.tag)
        if stand is None or stand.hoechste_migration != g.hoechste_migration:
            fehler.append(f"gestrichen {g.tag}: Tag fehlt oder Migration passt nicht")
    fehler += _abdeckung_fehler(liste, tags, version)
    if fehler:
        raise NachweisFehler("upgrade-liste", "; ".join(fehler))
    return {"tags": [a.tag for a in liste.ausgaenge],
            "gestrichen": [{"tag": g.tag, "begruendung": g.begruendung} for g in liste.gestrichen],
            "untergrenze": UNTERGRENZE}


# --- Frist ---------------------------------------------------------------------------------------

@dataclass
class Frist:
    sekunden: float
    beginn: float = field(default_factory=time.monotonic)

    def rest(self) -> float:
        return self.sekunden - (time.monotonic() - self.beginn)

    def pruefe(self, was: str) -> None:
        if self.rest() <= 0:
            raise NachweisFehler("upgrade-frist", f"Gesamtfrist {self.sekunden:.0f} s "
                                                  f"überschritten ({was})")

    def hoechstens(self, sekunden: float, was: str) -> float:
        self.pruefe(was)
        return max(1.0, min(sekunden, self.rest()))


# --- Quelle, Bau, Umgebung -----------------------------------------------------------------------

def _entpacke(roh: bytes, ziel: Path) -> int:
    """Tar aus `git archive` entpacken: nur reguläre Dateien und Ordner, relative Pfade, kein
    `..`."""
    anzahl = 0
    try:
        with tarfile.open(fileobj=io.BytesIO(roh), mode="r:") as tar:
            for m in tar:
                teile = PurePosixPath(m.name).parts
                if (m.name.startswith("/") or ".." in teile or not teile
                        or not (m.isreg() or m.isdir())):
                    raise NachweisFehler("upgrade-quelle", f"„{m.name}“ im Archiv unzulässig")
                if m.isdir():
                    (ziel / m.name).mkdir(parents=True, exist_ok=True)
                    continue
                quelle = tar.extractfile(m)
                if quelle is None:
                    raise NachweisFehler("upgrade-quelle", f"{m.name}: nicht lesbar")
                (ziel / m.name).parent.mkdir(parents=True, exist_ok=True)
                with (ziel / m.name).open("xb") as aus:
                    shutil.copyfileobj(quelle, aus)
                anzahl += 1
    except (tarfile.TarError, OSError) as e:
        raise NachweisFehler("upgrade-quelle", f"Archiv nicht entpackbar ({e})") from None
    return anzahl


def beschaffe_quelle(repo: Path, a: Ausgang, ziel: Path) -> int:
    """`server/` des gepinnten Commits nach `ziel/server` (SHA noch einmal gegen die Liste)."""
    keine_git_filter(repo, "upgrade-quelle")
    if _tag_sha(repo, a.tag) != a.commit:
        raise NachweisFehler("upgrade-quelle", f"{a.tag}: SHA weicht von der Liste ab")
    try:
        r = subprocess.run(git_befehl("archive", "--format=tar", a.commit, "server", repo=repo),
                           capture_output=True, check=False, stdin=subprocess.DEVNULL,
                           timeout=BEFEHL_SEKUNDEN, env=gefilterte_umgebung())
    except (OSError, subprocess.TimeoutExpired) as e:
        raise NachweisFehler("upgrade-quelle", f"git archive {a.tag}: {e}") from None
    if r.returncode != 0:
        raise NachweisFehler("upgrade-quelle", f"git archive {a.tag}: Exit {r.returncode}: "
                                               f"{r.stderr.decode('utf-8', 'replace')[-_AUSZUG:]}")
    ziel.mkdir(parents=True)
    return _entpacke(r.stdout, ziel)


def pflichtvariablen(config: Path) -> set[str]:
    """Alle `need("…")`-Variablen einer `config.py` (je Tag aus dessen Quelle)."""
    try:
        return set(_NEED.findall(config.read_text(encoding="utf-8")))
    except OSError as e:
        raise NachweisFehler("upgrade-umgebung", f"{config}: nicht lesbar ({e.strerror})") from None


def dienst_umgebung(basis: Mapping[str, str], server: Path, daten: Path, zustand: Path,
                    port: int) -> dict[str, str]:
    """Bau-Umgebung + `UV_OFFLINE`, dazu genau die Dienstvariablen; verlangt die `config.py` eine
    weitere Pflichtvariable, ist das rot (die Stufe kennt ihren Wert nicht)."""
    werte = {"SCANVIEW_DATA": str(daten), "SCANVIEW_STATE": str(zustand),
             "SCANVIEW_ORIGIN": f"http://127.0.0.1:{port}", "SCANVIEW_RP_ID": "127.0.0.1"}
    fehlend = pflichtvariablen(server / "src" / "scanview_server" / "config.py") - set(werte)
    if fehlend:
        raise NachweisFehler("upgrade-umgebung", f"{server}: unbekannte Pflichtvariable(n) "
                                                 f"{', '.join(sorted(fehlend))}")
    return {**basis, "UV_OFFLINE": "1", **werte}


def _python_der_venv(venv: Path) -> str:
    try:
        zeilen = (venv / "pyvenv.cfg").read_text(encoding="utf-8").splitlines()
    except OSError:
        return ""
    werte = dict(z.split("=", 1) for z in zeilen if "=" in z)
    return {k.strip(): v.strip() for k, v in werte.items()}.get("version_info", "")


Laeufer = Callable[..., subprocess.CompletedProcess[str]]


def baue_alt(server: Path, umgebung: Mapping[str, str], frist: Frist, *,
             laeufer: Laeufer = ausfuehren) -> tuple[Netzschritt, str]:
    """`uv sync --locked --no-dev --python 3.11` im alten `server/` (Netzschritt); die venv muss
    Python 3.11 tragen."""
    befehl = ["uv", "sync", "--locked", "--no-dev", "--python", PYTHON]
    schritt = Netzschritt(befehl, f"upgrade/{server.parent.parent.name}/quelle/server", _jetzt())
    laeufer(befehl, "upgrade-bau", cwd=server, umgebung=dict(umgebung),
            timeout=frist.hoechstens(SYNC_SEKUNDEN, "uv sync"))
    python = _python_der_venv(server / ".venv")
    if not python.startswith(f"{PYTHON}."):
        raise NachweisFehler("upgrade-bau", f"{server}/.venv: Python {python or '?'} statt "
                                            f"{PYTHON}")
    return schritt, python


# --- Dienst --------------------------------------------------------------------------------------

def _auszug(log: Path) -> str:
    try:
        return log.read_text(encoding="utf-8", errors="replace")[-_AUSZUG:]
    except OSError:
        return "(server.log nicht lesbar)"


@dataclass
class Dienst:
    """Laufender Server (Kontextmanager stoppt ihn). `stoppen` sendet SIGTERM und wartet; endet
    der Prozess nicht innerhalb der Frist, ist das rot (kein sauberer Altstand)."""

    prozess: subprocess.Popen[bytes]
    log: Path
    gestoppt: bool = False

    def stoppen(self) -> None:
        if self.gestoppt:
            return
        self.gestoppt = True
        if self.prozess.poll() is not None:
            return
        self.prozess.terminate()
        try:
            self.prozess.wait(STOP_SEKUNDEN)
        except subprocess.TimeoutExpired:
            self.prozess.kill()
            self.prozess.wait(STOP_SEKUNDEN)
            raise NachweisFehler("upgrade-stopp", f"Server endete nicht nach SIGTERM "
                                                  f"({STOP_SEKUNDEN:.0f} s)") from None

    def __enter__(self) -> Dienst:
        return self

    def __exit__(self, typ: object, wert: object, spur: object) -> None:
        try:
            self.stoppen()
        except NachweisFehler:
            if typ is None:
                raise


def starte_dienst(befehl: list[str], cwd: Path, umgebung: Mapping[str, str], log: Path,
                  port: int) -> Dienst:
    """Port frei (sonst rot mit Meldung), Server starten, auf `/api/gesundheit` warten; endet er
    vorher (z. B. Migrationsfehler), ist das rot mit dem Ende von `server.log`."""
    fuzzing.pruefe_ports_frei((port,))
    with log.open("wb") as aus:
        prozess = subprocess.Popen(befehl, cwd=cwd, env=dict(umgebung), stdin=subprocess.DEVNULL,
                                   stdout=aus, stderr=subprocess.STDOUT)
    dienst = Dienst(prozess, log)
    try:
        fuzzing._warte_bereit(f"http://127.0.0.1:{port}/api/gesundheit", prozess)
    except NachweisFehler as e:
        try:
            dienst.stoppen()
        except NachweisFehler:
            pass
        raise NachweisFehler("upgrade-start", f"{e.text}; Ende von {log.name}: "
                                              f"{_auszug(log)}") from None
    return dienst


# --- HTTP ----------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Klient:
    port: int

    @property
    def basis(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def anfrage(self, methode: str, pfad: str, *, cookie: str | None = None,
                daten: object = None, kopf: Mapping[str, str] | None = None
                ) -> tuple[int, Any, bytes]:
        k = {"Origin": self.basis, "X-Scanview": "1", **(kopf or {})}
        roh = None
        if daten is not None:
            k["Content-Type"] = "application/json"
            roh = json.dumps(daten).encode()
        if cookie:
            k["Cookie"] = f"{fuzzing.COOKIE_NAME}={cookie}"
        return fuzzing._http(methode, self.basis + pfad, k, roh)

    def json(self, methode: str, pfad: str, *, cookie: str | None = None,
             daten: object = None) -> tuple[int, Any]:
        status, _, koerper = self.anfrage(methode, pfad, cookie=cookie, daten=daten)
        try:
            return status, json.loads(koerper) if koerper else None
        except ValueError:
            return status, None

    def verlange(self, methode: str, pfad: str, erwartet: int, *, cookie: str | None = None,
                 daten: object = None) -> Any:
        status, wert = self.json(methode, pfad, cookie=cookie, daten=daten)
        if status != erwartet:
            raise NachweisFehler("upgrade-daten", f"{methode} {pfad}: Status {status} statt "
                                                  f"{erwartet}")
        return wert

    def authz(self, cookie: str | None, pid: str, datei: str) -> int:
        status, _, _ = self.anfrage("GET", "/api/authz", cookie=cookie, kopf={
            "X-Forwarded-Method": "GET", "X-Forwarded-Uri": f"/data/{pid}/{datei}"})
        return status


def cookie_aus(kopf: Any) -> str | None:
    werte = [c.split(";", 1)[0].split("=", 1)[1] for c in (kopf.get_all("Set-Cookie") or [])
             if c.startswith(f"{fuzzing.COOKIE_NAME}=")]
    return werte[0] if len(werte) == 1 and _ANMELDEWERT.fullmatch(werte[0]) else None


def anmelden(k: Klient, email: str, passwort: str) -> tuple[int, str | None]:
    status, kopf, _ = k.anfrage("POST", "/auth/passwort/anmelden",
                                daten={"email": email, "passwort": passwort})
    return status, cookie_aus(kopf) if status == 200 else None


# --- Zustand ------------------------------------------------------------------------------------

@dataclass
class Konto:
    rolle: str
    email: str
    passwort: str = field(repr=False)
    cookie: str = field(default="", repr=False)
    id: int | None = None
    einladung: str = field(default="", repr=False)


@dataclass
class DbStand:
    versionen: list[int]
    schalter: int | None
    schalter_grund: str = ""
    #: Zeile für das Projekt in `projekte` vorhanden (sonst greift unter HEAD die Code-Vorgabe,
    #: und Prüfpunkt 6 wäre auch ohne 0021 grün).
    zeile: bool = False

    @property
    def hoechste(self) -> int:
        return max(self.versionen, default=0)


def lies_db(pfad: Path, pid: str) -> DbStand:
    """`schema_version`, ob `projekte` eine Zeile für `pid` hat, und deren
    `panoramen_nur_freigegeben` (vor 0016 „Spalte fehlt“), schreibgeschützt."""
    try:
        conn = sqlite3.connect(f"file:{pfad}?mode=ro", uri=True)
    except sqlite3.Error as e:
        raise NachweisFehler("upgrade-db", f"{pfad}: nicht lesbar ({e})") from None
    try:
        versionen = [int(r[0]) for r in conn.execute("SELECT version FROM schema_version")]
        spalten = {r[1] for r in conn.execute("PRAGMA table_info(projekte)")}
        if "project_id" not in spalten:
            return DbStand(versionen, None, "Tabelle projekte fehlt")
        vorhanden = conn.execute("SELECT 1 FROM projekte WHERE project_id=?",
                                 (pid,)).fetchone() is not None
        if not vorhanden:
            return DbStand(versionen, None, "Zeile fehlt")
        if "panoramen_nur_freigegeben" not in spalten:
            return DbStand(versionen, None, "Spalte fehlt", zeile=True)
        zeile = conn.execute("SELECT panoramen_nur_freigegeben FROM projekte WHERE project_id=?",
                             (pid,)).fetchone()
        return DbStand(versionen, int(zeile[0]), zeile=True)
    except sqlite3.Error as e:
        raise NachweisFehler("upgrade-db", f"{pfad}: {e}") from None
    finally:
        conn.close()


def sichere_db(quelle: Path, ziel: Path) -> None:
    """Unberührte Kopie über die Backup-API (nicht kopieren: WAL)."""
    ziel.parent.mkdir(parents=True, exist_ok=True)
    try:
        src = sqlite3.connect(f"file:{quelle}?mode=ro", uri=True)
        dst = sqlite3.connect(ziel)
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()
    except sqlite3.Error as e:
        raise NachweisFehler("upgrade-db", f"Sicherung {quelle}: {e}") from None


def sha256(pfad: Path) -> str | None:
    try:
        return hashlib.sha256(pfad.read_bytes()).hexdigest()
    except OSError:
        return None


@dataclass
class AltStand:
    """Schnappschuss aus Sicht des alten Servers (Erwartungswerte stammen nur hieraus)."""

    tag: str
    version_api: str
    konten: dict[str, Konto]
    projekte: dict[str, str | None]
    karte: dict[str, Any]
    messungen: list[dict[str, Any]]
    authz: dict[str, int]
    manifest_sha256: str | None
    db: DbStand = field(default_factory=lambda: DbStand([], None))


@dataclass
class NeuStand:
    version_api: str | None
    anmeldung: dict[str, int]
    konto_ids: dict[str, int | None]
    projekte: dict[str, str | None]
    karte_status: int
    karte: dict[str, Any]
    messungen_status: int
    messungen: list[dict[str, Any]]
    authz: dict[str, int]
    manifest_sha256: str | None = None
    db: DbStand = field(default_factory=lambda: DbStand([], None))


def _rolle_in_liste(liste: object, pid: str) -> str | None:
    if not isinstance(liste, dict) or not isinstance(liste.get("projekte"), list):
        return None
    for p in liste["projekte"]:
        if isinstance(p, dict) and p.get("id") == pid:
            r = p.get("rolle")
            return r if isinstance(r, str) else None
    return None


def _karte(wert: object) -> dict[str, Any]:
    return {k: wert.get(k) for k in ("titel", "punkte")} if isinstance(wert, dict) else {}


def _messungen(wert: object) -> list[dict[str, Any]]:
    if not isinstance(wert, dict) or not isinstance(wert.get("messungen"), list):
        return []
    return [m for m in wert["messungen"] if isinstance(m, dict)]


def _konto_id(k: Klient, cookie: str | None) -> int | None:
    if not cookie:
        return None
    status, wert = k.json("GET", "/api/v1/sitzung", cookie=cookie)
    nutzer = wert.get("nutzer") if status == 200 and isinstance(wert, dict) else None
    return nutzer.get("id") if isinstance(nutzer, dict) and isinstance(nutzer.get("id"), int) \
        else None


# --- Alter Stand anlegen --------------------------------------------------------------------------

def _einladen(server: Path, umgebung: Mapping[str, str], frist: Frist, laeufer: Laeufer,
              *args: str) -> str:
    aus = laeufer(["uv", "run", "--locked", "--no-dev", "scanview-server", "einladen", *args],
                  "upgrade-daten", cwd=server, umgebung=dict(umgebung),
                  timeout=frist.hoechstens(BEFEHL_SEKUNDEN, "einladen")).stdout
    treffer = _EINLADUNG.search(aus)
    if treffer is None:
        raise NachweisFehler("upgrade-daten", "Einladung ohne Link (alte CLI)")
    return treffer.group(1)


def _konten_anlegen(k: Klient, server: Path, umgebung: Mapping[str, str], pid: str,
                    frist: Frist, laeufer: Laeufer) -> dict[str, Konto]:
    konten: dict[str, Konto] = {}
    for rolle in ROLLEN:
        konto = Konto(rolle, f"upgrade-{rolle}@example.test", secrets.token_urlsafe(24))
        recht = ["--admin"] if rolle == "admin" else ["--projekt", f"{pid}={rolle}"]
        token = _einladen(server, umgebung, frist, laeufer, "--name", f"Upgrade {rolle}",
                          "--email", konto.email, *recht)
        status, kopf, _ = k.anfrage("POST", "/auth/einladung/passwort",
                                    daten={"token": token, "passwort": konto.passwort})
        cookie = cookie_aus(kopf) if status == 200 else None
        if cookie is None:
            raise NachweisFehler("upgrade-daten", f"Einladung {rolle} nicht eingelöst "
                                                  f"(Status {status})")
        konto.cookie, konto.einladung = cookie, token
        konto.id = _konto_id(k, cookie)
        if konto.id is None:
            raise NachweisFehler("upgrade-daten", f"{rolle}: /api/v1/sitzung ohne Konto-ID")
        konten[rolle] = konto
    return konten


def lege_altstand_an(k: Klient, a: Ausgang, server: Path, umgebung: Mapping[str, str], pid: str,
                     frist: Frist, *, laeufer: Laeufer = ausfuehren) -> AltStand:
    """Konten (CLI), Anmeldung, Paket akzeptiert, Projekt eingerichtet (Schalter aus, wo es ihn
    gibt), eine Messung; dann der Schnappschuss — alles über CLI und API des alten Servers."""
    konten = _konten_anlegen(k, server, umgebung, pid, frist, laeufer)
    admin = konten["admin"].cookie
    version = k.verlange("GET", "/api/v1/version", 200, cookie=admin)
    projekte = {r: _rolle_in_liste(k.verlange("GET", "/api/v1/projekte", 200, cookie=c.cookie),
                                   pid) for r, c in konten.items()}
    if projekte["admin"] is None:
        raise NachweisFehler("upgrade-daten", f"{a.tag}: der alte Katalog führt das Testpaket "
                                              f"„{pid}“ nicht (Paketwahl nicht still anpassen)")
    k.verlange("POST", f"/api/v1/projekte/{pid}/einrichten", 200, cookie=admin,
               daten={"vorlage": "bestandsaufnahme"})
    if a.kann("panoramen_schalter"):
        k.verlange("PATCH", f"/api/v1/projekte/{pid}/einstellungen", 200, cookie=admin,
                   daten={"panoramenNurFreigegeben": False})
    k.verlange("POST", f"/api/v1/projekte/{pid}/messungen", 201, cookie=admin,
               daten={"daten": MESSUNG})
    authz = {"admin:manifest": k.authz(admin, pid, MANIFEST),
             "betrachter:manifest": k.authz(konten["betrachter"].cookie, pid, MANIFEST),
             "betrachter:pano": k.authz(konten["betrachter"].cookie, pid, PANO),
             "bearbeiter:pano": k.authz(konten["bearbeiter"].cookie, pid, PANO)}
    return AltStand(
        tag=a.tag, version_api=version.get("version", "") if isinstance(version, dict) else "",
        konten=konten, projekte=projekte,
        karte=_karte(k.verlange("GET", f"/api/v1/projekte/{pid}", 200, cookie=admin)),
        messungen=_messungen(k.verlange("GET", f"/api/v1/projekte/{pid}/messungen", 200,
                                        cookie=admin)),
        authz=authz, manifest_sha256=None)


def pruefe_echtheit(a: Ausgang, alt: AltStand) -> dict[str, Any]:
    """Gegen den Zirkel: lief wirklich der alte Code? Version laut API = Tag und höchste
    Migration nach dem Stopp = Liste, sonst `upgrade-echtheit`."""
    fehler = []
    if alt.version_api != a.version:
        fehler.append(f"API meldet Version „{alt.version_api}“ statt {a.version}")
    if alt.db.hoechste != a.hoechste_migration:
        fehler.append(f"höchste Migration vor dem Upgrade {alt.db.hoechste:04d} statt "
                      f"{a.hoechste_migration:04d}")
    if fehler:
        raise NachweisFehler("upgrade-echtheit", f"{a.tag}: Altstand unecht — "
                                                 + "; ".join(fehler))
    return {"version_api": alt.version_api, "migration_vorher": alt.db.hoechste}


# --- Neuer Stand lesen ----------------------------------------------------------------------------

def lese_neustand(k: Klient, alt: AltStand, pid: str) -> NeuStand:
    """Mit HEAD: jedes alte Konto meldet sich mit seinem alten Passwort an (keine neue Einladung);
    alles Weitere mit diesen Sitzungen, die Manifest-Probe zusätzlich mit dem alten Cookie."""
    anmeldung: dict[str, int] = {}
    cookies: dict[str, str | None] = {}
    for rolle, konto in alt.konten.items():
        anmeldung[rolle], cookies[rolle] = anmelden(k, konto.email, konto.passwort)
    admin = cookies.get("admin")
    status_v, version = k.json("GET", "/api/v1/version", cookie=admin)
    projekte = {}
    for rolle, cookie in cookies.items():
        status, liste = k.json("GET", "/api/v1/projekte", cookie=cookie)
        projekte[rolle] = _rolle_in_liste(liste, pid) if status == 200 else None
    karte_status, karte = k.json("GET", f"/api/v1/projekte/{pid}", cookie=admin)
    mess_status, mess = k.json("GET", f"/api/v1/projekte/{pid}/messungen", cookie=admin)
    authz = {"admin-alt:manifest": k.authz(alt.konten["admin"].cookie, pid, MANIFEST),
             "betrachter:manifest": k.authz(cookies.get("betrachter"), pid, MANIFEST),
             "betrachter:pano": k.authz(cookies.get("betrachter"), pid, PANO),
             "bearbeiter:pano": k.authz(cookies.get("bearbeiter"), pid, PANO)}
    return NeuStand(
        version_api=version.get("version") if status_v == 200 and isinstance(version, dict)
        else None,
        anmeldung=anmeldung, konto_ids={r: _konto_id(k, c) for r, c in cookies.items()},
        projekte=projekte, karte_status=karte_status, karte=_karte(karte),
        messungen_status=mess_status, messungen=_messungen(mess), authz=authz)


# --- Prüfpunkte -----------------------------------------------------------------------------------

@dataclass(frozen=True)
class Punkt:
    nr: int
    name: str
    ok: bool
    beleg: dict[str, Any]

    def als_json(self) -> dict[str, Any]:
        return {"nr": self.nr, "name": self.name, "ergebnis": "grün" if self.ok else "rot",
                "beleg": self.beleg}


def punkt_migrationen(versionen: Sequence[int], n_soll: int) -> Punkt:
    soll = set(range(1, n_soll + 1))
    doppelt = sorted({v for v in versionen if list(versionen).count(v) > 1})
    ok = set(versionen) == soll and not doppelt and n_soll >= MIN_MIGRATION
    return Punkt(1, "migrationen", ok, {
        "soll": f"0001…{n_soll:04d}", "hoechste": max(versionen, default=0),
        "fehlend": sorted(soll - set(versionen)), "zusaetzlich": sorted(set(versionen) - soll),
        "doppelt": doppelt, "untergrenze": MIN_MIGRATION})


def punkt_anmeldung(alt: AltStand, neu: NeuStand) -> Punkt:
    je = {r: {"status": neu.anmeldung.get(r), "konto_id_alt": alt.konten[r].id,
              "konto_id_neu": neu.konto_ids.get(r)} for r in alt.konten}
    ok = bool(je) and all(v["status"] == 200 and v["konto_id_alt"] is not None
                          and v["konto_id_neu"] == v["konto_id_alt"] for v in je.values())
    return Punkt(2, "anmeldung-altkonto", ok, {"je_konto": je, "neue_einladung": False})


def punkt_projektliste(alt: AltStand, neu: NeuStand) -> Punkt:
    je = {r: {"alt": alt.projekte.get(r), "neu": neu.projekte.get(r)}
          for r in ("admin", "betrachter")}
    ok = all(v["alt"] is not None and v["neu"] == v["alt"] for v in je.values())
    return Punkt(3, "projektliste", ok, je)


def punkt_manifest(alt: AltStand, neu: NeuStand) -> Punkt:
    beleg = {"authz_project_json_altes_cookie": neu.authz.get("admin-alt:manifest"),
             "karte_status": neu.karte_status, "karte_alt": alt.karte, "karte_neu": neu.karte,
             "project_json_sha256_vorher": alt.manifest_sha256,
             "project_json_sha256_nachher": neu.manifest_sha256,
             "hinweis": "Caddy-Ladeweg (/data über forward_auth) deckt die Stufe egress ab"}
    ok = (beleg["authz_project_json_altes_cookie"] == 200 and neu.karte_status == 200
          and bool(alt.karte) and None not in alt.karte.values() and neu.karte == alt.karte
          and alt.manifest_sha256 is not None
          and neu.manifest_sha256 == alt.manifest_sha256)
    return Punkt(4, "manifest", ok, beleg)


def _kanonisch_sha(wert: object) -> str:
    return hashlib.sha256(json.dumps(wert, sort_keys=True, separators=(",", ":"))
                          .encode()).hexdigest()


def vergleiche_messungen(alt: Sequence[Mapping[str, Any]],
                         neu: Sequence[Mapping[str, Any]]) -> list[str]:
    """Abweichungen: fehlende/zusätzliche IDs, jedes alte Feld (ID, Version, `daten` exakt, …)
    muss gleich sein; neue Felder nur aus `NEUE_MESSFELDER`."""
    alt_je = {m.get("id"): m for m in alt}
    neu_je = {m.get("id"): m for m in neu}
    fehler = [f"fehlt: {i}" for i in sorted(map(str, set(alt_je) - set(neu_je)))]
    fehler += [f"zusätzlich: {i}" for i in sorted(map(str, set(neu_je) - set(alt_je)))]
    for i in sorted(set(alt_je) & set(neu_je), key=str):
        a, n = alt_je[i], neu_je[i]
        fehler += [f"{i}: Feld {f} geändert" for f in sorted(a) if n.get(f, object()) != a[f]]
        fehler += [f"{i}: neues Feld {f} ohne Begründung"
                   for f in sorted(set(n) - set(a) - set(NEUE_MESSFELDER))]
    return fehler


def punkt_messung(alt: AltStand, neu: NeuStand) -> Punkt:
    fehler = vergleiche_messungen(alt.messungen, neu.messungen)
    ok = bool(alt.messungen) and neu.messungen_status == 200 and not fehler
    return Punkt(5, "messung", ok, {
        "status": neu.messungen_status, "abweichungen": fehler,
        "alt": [{"id": m.get("id"), "version": m.get("version"),
                 "daten_sha256": _kanonisch_sha(m.get("daten"))} for m in alt.messungen],
        "neu": [{"id": m.get("id"), "version": m.get("version"),
                 "daten_sha256": _kanonisch_sha(m.get("daten"))} for m in neu.messungen],
        "neue_felder_erlaubt": NEUE_MESSFELDER})


def tor_soll(a: Ausgang) -> dict[str, Any]:
    """Erwartung für Prüfpunkt 6 je Ausgangsstand. Läuft 0021 beim Upgrade (Stand darunter):
    Schalter vorher aus (0, bzw. Spalte fehlt vor 0016), nachher an; Betrachter→Pano 200 → 404.
    Trägt der Stand 0021 schon: die per API gesetzte Einstellung (aus) bleibt — Schalter 0 → 0,
    Betrachter→Pano 200 → 200."""
    if a.hoechste_migration < TOR_MIGRATION:
        return {"fall": "0021 läuft beim Upgrade",
                "schalter_vorher": 0 if a.kann("panoramen_schalter") else None,
                "schalter_nachher": 1, "betrachter_pano_vorher": 200,
                "betrachter_pano_nachher": 404}
    return {"fall": "0021 schon im Ausgangsstand: Einstellung bleibt", "schalter_vorher": 0,
            "schalter_nachher": 0, "betrachter_pano_vorher": 200, "betrachter_pano_nachher": 200}


def punkt_tor(a: Ausgang, alt: AltStand, neu: NeuStand) -> Punkt:
    """Panoramen-Tor nach `tor_soll`; in beiden Fällen Projektzeile vorher und nachher und die
    Gegenkontrollen Betrachter→project.json und Bearbeiter→Pano 200 (eine 404 ist das Tor, kein
    fehlendes Paket oder Recht)."""
    soll = tor_soll(a)
    beleg = {"erwartung": soll, "schalter_vorher": alt.db.schalter,
             "schalter_vorher_grund": alt.db.schalter_grund,
             "schalter_vorher_soll": soll["schalter_vorher"], "schalter_nachher": neu.db.schalter,
             "betrachter_pano_vorher": alt.authz.get("betrachter:pano"),
             "betrachter_pano_nachher": neu.authz.get("betrachter:pano"),
             "betrachter_manifest_nachher": neu.authz.get("betrachter:manifest"),
             "bearbeiter_pano_nachher": neu.authz.get("bearbeiter:pano")}
    beleg["projektzeile_vorher"], beleg["projektzeile_nachher"] = alt.db.zeile, neu.db.zeile
    ok = (alt.db.zeile and neu.db.zeile
          and alt.db.schalter == soll["schalter_vorher"]
          and neu.db.schalter == soll["schalter_nachher"]
          and beleg["betrachter_pano_vorher"] == soll["betrachter_pano_vorher"]
          and beleg["betrachter_pano_nachher"] == soll["betrachter_pano_nachher"]
          and beleg["betrachter_manifest_nachher"] == 200
          and beleg["bearbeiter_pano_nachher"] == 200)
    return Punkt(6, "panoramen-tor", ok, beleg)


def bewerte(a: Ausgang, alt: AltStand, neu: NeuStand, n_soll: int) -> list[Punkt]:
    return [punkt_migrationen(neu.db.versionen, n_soll), punkt_anmeldung(alt, neu),
            punkt_projektliste(alt, neu), punkt_manifest(alt, neu), punkt_messung(alt, neu),
            punkt_tor(a, alt, neu)]


def bewerte_kontrolle(n_soll: int, versionen: Sequence[int], punkte: Sequence[Punkt]
                      ) -> dict[str, Any]:
    """Kontrollprobe wirksam: N+1 eingespielt (die Kopie wurde geladen) und Prüfpunkte 5 und 6
    rot. Sonst `upgrade-kontrolle`."""
    rot = {p.nr for p in punkte if not p.ok}
    if n_soll + 1 not in versionen:
        raise NachweisFehler("upgrade-kontrolle", f"Kontrollprobe ungültig: Migration "
                                                  f"{n_soll + 1:04d} nicht eingespielt (Kopie "
                                                  "nicht geladen)")
    if not {5, 6} <= rot:
        raise NachweisFehler("upgrade-kontrolle", "Kontrollprobe unwirksam: Datenverlust bzw. "
                                                  "umgekehrter Schalter bleibt grün (Punkte "
                                                  f"rot: {sorted(rot) or '-'}) — die Stufe prüft "
                                                  "nichts")
    return {"migration_eingespielt": n_soll + 1, "punkte_rot": sorted(rot),
            "punkte": [p.als_json() for p in punkte], "ergebnis": "wirksam"}


# --- Ablauf je Tag --------------------------------------------------------------------------------

@dataclass
class Kontext:
    repo: Path
    worktree: Path
    ordner: Path
    berichte: Path
    n_soll: int
    frist: Frist
    basis: dict[str, str]
    pid: str
    laeufer: Laeufer = ausfuehren
    geheimnisse: list[str] = field(default_factory=list, repr=False)
    netzschritte: list[Netzschritt] = field(default_factory=list)


@dataclass
class TagErgebnis:
    ausgang: Ausgang
    bericht: dict[str, Any]
    rot: list[str]
    alt: AltStand | None = None
    tagordner: Path | None = None


def head_befehl(port: int) -> list[str]:
    return ["uv", "run", "--locked", "scanview-server", "serve", "--port", str(port)]


def starte_head(ctx: Kontext, daten: Path, zustand: Path, log: Path, *,
                pythonpfad: Path | None = None) -> Dienst:
    """HEAD-Server aus `<worktree>/server` (venv aus `einfrieren`) auf `NEU_PORT`."""
    server = ctx.worktree / "server"
    umgebung = dienst_umgebung(ctx.basis, server, daten, zustand, NEU_PORT)
    if pythonpfad is not None:
        umgebung["PYTHONPATH"] = str(pythonpfad)
    return starte_dienst(head_befehl(NEU_PORT), server, umgebung, log, NEU_PORT)


def _neu_pruefen(ctx: Kontext, a: Ausgang, alt: AltStand, daten: Path, zustand: Path, log: Path,
                 *, pythonpfad: Path | None = None) -> tuple[NeuStand, list[Punkt]]:
    with starte_head(ctx, daten, zustand, log, pythonpfad=pythonpfad) as dienst:
        neu = lese_neustand(Klient(NEU_PORT), alt, ctx.pid)
        dienst.stoppen()
    neu.db = lies_db(zustand / "scanview.db", ctx.pid)
    neu.manifest_sha256 = sha256(daten / ctx.pid / MANIFEST)
    return neu, bewerte(a, alt, neu, ctx.n_soll)


def pruefe_tag(ctx: Kontext, a: Ausgang) -> TagErgebnis:
    """Ein Ausgangstag vollständig (siehe Moduldoku); Prüfpunkte rot → im Ergebnis, jeder andere
    Fehler bricht ab. Den Tagordner (Quelle, `.venv`, Daten) räumt `pruefen` auf."""
    tagordner = ctx.ordner / a.tag
    dauer: dict[str, float] = {}
    t0 = time.monotonic()
    dateien = beschaffe_quelle(ctx.repo, a, tagordner / "quelle")
    server = tagordner / "quelle" / "server"
    dauer["quelle"] = round(time.monotonic() - t0, 1)
    t0 = time.monotonic()
    schritt, python = baue_alt(server, ctx.basis, ctx.frist, laeufer=ctx.laeufer)
    ctx.netzschritte.append(schritt)
    dauer["bau"] = round(time.monotonic() - t0, 1)
    daten, zustand = tagordner / "data", tagordner / "state"
    zustand.mkdir(parents=True)
    shutil.copytree(ctx.worktree / PAKET, daten / ctx.pid, symlinks=False)
    t0 = time.monotonic()
    umgebung = dienst_umgebung(ctx.basis, server, daten, zustand, ALT_PORT)
    befehl = ["uv", "run", "--locked", "--no-dev", "scanview-server", "serve", "--port",
              str(ALT_PORT)]
    with starte_dienst(befehl, server, umgebung, tagordner / "server-alt.log", ALT_PORT) as d:
        alt = lege_altstand_an(Klient(ALT_PORT), a, server, umgebung, ctx.pid, ctx.frist,
                               laeufer=ctx.laeufer)
        d.stoppen()
    ctx.geheimnisse += [w for k in alt.konten.values()
                        for w in (k.passwort, k.cookie, k.einladung)]
    alt.db = lies_db(zustand / "scanview.db", ctx.pid)
    alt.manifest_sha256 = sha256(daten / ctx.pid / MANIFEST)
    echtheit = pruefe_echtheit(a, alt)
    sichere_db(zustand / "scanview.db", tagordner / "db-alt.sqlite")
    dauer["alt"] = round(time.monotonic() - t0, 1)
    ctx.frist.pruefe(f"{a.tag} vor HEAD")
    t0 = time.monotonic()
    neu, punkte = _neu_pruefen(ctx, a, alt, daten, zustand, tagordner / "server-neu.log")
    dauer["neu"] = round(time.monotonic() - t0, 1)
    # Die Quelle samt venv bleibt bis zum Ende der Stufe: die Rückweg-Probe startet den alten
    # Server des jüngsten Tags noch einmal (`pruefen` räumt auf).
    bericht = {"tag": a.tag, "commit": a.commit, "quelle_dateien": dateien, "python": python,
               "netzschritt": {"befehl": schritt.befehl, "zeit": schritt.zeit},
               "echtheit": echtheit, "migration_nachher": neu.db.hoechste,
               "version_head": neu.version_api, "punkte": [p.als_json() for p in punkte],
               "dauer_sekunden": dauer}
    rot = [f"{a.tag} Punkt {p.nr} ({p.name})" for p in punkte if not p.ok]
    return TagErgebnis(a, bericht, rot, alt, tagordner)


def kopie_mit_migration(quelle: Path, ziel: Path, dateien: Mapping[str, str], *,
                        nur_bis: int | None = None) -> Path:
    """Kopie des Pakets `scanview_server` nach `ziel/scanview_server` (für `PYTHONPATH`), mit
    zusätzlichen Migrationsdateien; `nur_bis` lässt höhere Migrationen weg. Rückgabe: `ziel`."""
    paket = ziel / "scanview_server"
    shutil.copytree(quelle, paket, ignore=shutil.ignore_patterns("__pycache__"))
    if nur_bis is not None:
        for f in (paket / "migrations").iterdir():
            m = _MIGRATION.fullmatch(f.name)
            if m and int(m[1]) > nur_bis:
                f.unlink()
    for name, inhalt in dateien.items():
        (paket / "migrations" / name).write_text(inhalt, encoding="utf-8")
    return ziel


def kontrollprobe(ctx: Kontext, juengster: TagErgebnis) -> dict[str, Any]:
    """HEAD auf einer frischen Kopie der unberührten alten Datenbank des jüngsten Tags, dazu eine
    Paketkopie mit zusätzlicher Migration N+1 (`KONTROLL_SQL`): Punkte 5 und 6 müssen rot sein."""
    if juengster.alt is None or juengster.tagordner is None:
        raise NachweisFehler("upgrade-kontrolle", "jüngster Tag ohne Altstand")
    ordner = ctx.ordner / "kontrolle"
    src = kopie_mit_migration(ctx.worktree / SERVER_PAKET, ordner / "src",
                              {f"{ctx.n_soll + 1:04d}_kontrolle.sql": KONTROLL_SQL})
    zustand = ordner / "state"
    sichere_db(juengster.tagordner / "db-alt.sqlite", zustand / "scanview.db")
    neu, punkte = _neu_pruefen(ctx, juengster.ausgang, juengster.alt,
                               juengster.tagordner / "data", zustand, ordner / "server.log",
                               pythonpfad=src)
    return {"tag": juengster.ausgang.tag, **bewerte_kontrolle(ctx.n_soll, neu.db.versionen,
                                                              punkte)}


# --- Rückweg -------------------------------------------------------------------------------------

def _starte_alt(ctx: Kontext, e: TagErgebnis, zustand: Path, log: Path) -> Dienst:
    """Alter Server des Tags (Quelle und venv aus `pruefe_tag`) auf `ALT_PORT`."""
    if e.tagordner is None:
        raise NachweisFehler("upgrade-rueckweg", f"{e.ausgang.tag}: kein Tagordner")
    server = e.tagordner / "quelle" / "server"
    umgebung = dienst_umgebung(ctx.basis, server, e.tagordner / "data", zustand, ALT_PORT)
    befehl = ["uv", "run", "--locked", "--no-dev", "scanview-server", "serve", "--port",
              str(ALT_PORT)]
    return starte_dienst(befehl, server, umgebung, log, ALT_PORT)


def _rueck_lesen(ctx: Kontext, e: TagErgebnis, db: Path, ordner: Path
                 ) -> tuple[NeuStand | None, str | None]:
    """Datenbank `db` als `scanview.db` eines frischen Zustandsordners einspielen (wie die
    Wiederherstellung in betrieb.md: nur die Datenbank, über die Backup-API), den alten Server
    darauf starten und alles mit den alten Konten lesen. Startet er nicht, ist das Ergebnis
    `(None, Grund)` — jeder andere Fehler bricht ab."""
    if e.alt is None or e.tagordner is None:
        raise NachweisFehler("upgrade-rueckweg", f"{e.ausgang.tag}: kein Altstand")
    zustand = ordner / "state"
    sichere_db(db, zustand / "scanview.db")
    try:
        with _starte_alt(ctx, e, zustand, ordner / "server-alt.log") as dienst:
            stand = lese_neustand(Klient(ALT_PORT), e.alt, ctx.pid)
            dienst.stoppen()
    except NachweisFehler as f:
        if f.regel != "upgrade-start":
            raise
        return None, f.text
    stand.db = lies_db(zustand / "scanview.db", ctx.pid)
    stand.manifest_sha256 = sha256(e.tagordner / "data" / ctx.pid / MANIFEST)
    return stand, None


def bewerte_rueckweg(a: Ausgang, alt: AltStand, rueck: NeuStand) -> list[Punkt]:
    """Nach der Wiederherstellung ist der alte Server wieder genau der alte: Version und
    Migrationsstand des Tags, Anmeldung, Projektliste, Manifest, Messung und Rechte wie vorher."""
    version = Punkt(1, "version-alt", rueck.version_api == a.version,
                    {"soll": a.version, "ist": rueck.version_api})
    soll = list(range(1, a.hoechste_migration + 1))
    migrationen = Punkt(2, "migrationen-alt", sorted(rueck.db.versionen) == soll,
                        {"soll": f"0001…{a.hoechste_migration:04d}",
                         "hoechste": max(rueck.db.versionen, default=0)})
    rechte_je = {"admin:manifest": (alt.authz.get("admin:manifest"),
                                    rueck.authz.get("admin-alt:manifest")),
                 **{k: (alt.authz.get(k), rueck.authz.get(k))
                    for k in ("betrachter:manifest", "betrachter:pano", "bearbeiter:pano")}}
    rechte = Punkt(7, "rechte", all(v is not None and v == n for v, n in rechte_je.values()),
                   {k: {"vorher": v, "nach_rueckweg": n} for k, (v, n) in rechte_je.items()})
    punkte = [version, migrationen, punkt_anmeldung(alt, rueck), punkt_projektliste(alt, rueck),
              punkt_manifest(alt, rueck), punkt_messung(alt, rueck), rechte]
    return [Punkt(i, p.name, p.ok, p.beleg) for i, p in enumerate(punkte, 1)]


def rueckwegprobe(ctx: Kontext, juengster: TagErgebnis) -> dict[str, Any]:
    """Zurück zur vorigen Version (betrieb.md „Zurück zur vorigen Version“, K-UPGRADE-PFAD): die
    vor dem Update gezogene Sicherung (`db-alt.sqlite`, wie die Update-Sicherung von
    `einrichten.sh` nach dem Stopp des Dienstes) wird nach dem HEAD-Lauf wieder eingespielt, der
    alte Server startet darauf, und alles ist wie vor dem Update (`bewerte_rueckweg`).

    Kontrolle: derselbe Rückweg auf der Datenbank der Kontrollprobe (HEAD mit Migration N+1, die
    Messungen löscht) statt auf der Sicherung muss auffallen — der alte Server startet nicht, oder
    Prüfpunkt 6 (Messung) ist rot. Sonst prüft die Probe nichts (`upgrade-rueckweg-kontrolle`)."""
    if juengster.alt is None or juengster.tagordner is None:
        raise NachweisFehler("upgrade-rueckweg", "jüngster Tag ohne Altstand")
    a, ordner = juengster.ausgang, ctx.ordner / "rueckweg"
    rueck, grund = _rueck_lesen(ctx, juengster, juengster.tagordner / "db-alt.sqlite",
                                ordner / "sicherung")
    if rueck is None:
        punkte = [Punkt(1, "start-alt", False, {"grund": grund})]
    else:
        punkte = bewerte_rueckweg(a, juengster.alt, rueck)
    kontroll_db = ctx.ordner / "kontrolle" / "state" / "scanview.db"
    if not kontroll_db.is_file():
        raise NachweisFehler("upgrade-rueckweg-kontrolle", "Kontrollprobe ohne Datenbank — "
                                                           "Rückweg-Kontrolle nicht möglich")
    k_rueck, k_grund = _rueck_lesen(ctx, juengster, kontroll_db, ordner / "kontrolle")
    if k_rueck is None:
        kontrolle = {"ergebnis": "wirksam", "alter_server_startet": False, "grund": k_grund}
    else:
        k_punkte = bewerte_rueckweg(a, juengster.alt, k_rueck)
        if next(p for p in k_punkte if p.name == "messung").ok:
            raise NachweisFehler("upgrade-rueckweg-kontrolle",
                                 "Rückweg auf einer Datenbank ohne Messungen bleibt grün — die "
                                 "Probe prüft nichts")
        kontrolle = {"ergebnis": "wirksam", "alter_server_startet": True,
                     "punkte_rot": [p.nr for p in k_punkte if not p.ok]}
    return {"tag": a.tag, "punkte": [p.als_json() for p in punkte],
            "rot": [f"Rückweg {a.tag} Punkt {p.nr} ({p.name})" for p in punkte if not p.ok],
            "kontrolle": kontrolle}


# --- Stufe ----------------------------------------------------------------------------------------

@dataclass
class Ergebnis:
    bericht: dict[str, Any]
    blockiert: list[str]
    netzschritte: list[Netzschritt]


def geheimnisfrei(text: str, geheimnisse: Iterable[str]) -> None:
    treffer = sum(1 for g in geheimnisse if g and g in text)
    if treffer:
        raise NachweisFehler("upgrade-bericht", f"Bericht enthielte {treffer} Zugangswert(e) — "
                                                "nicht geschrieben")


def _schreibe(pfad: Path, daten: object, geheimnisse: Iterable[str]) -> None:
    text = json.dumps(daten, indent=2, ensure_ascii=False) + "\n"
    geheimnisfrei(text, geheimnisse)
    pfad.parent.mkdir(parents=True, exist_ok=True)
    with pfad.open("x", encoding="utf-8") as f:
        f.write(text)


def _n_soll(worktree: Path) -> int:
    try:
        n = hoechste_migration(p.name for p in (worktree / MIGRATIONEN).iterdir())
    except OSError as e:
        raise NachweisFehler("upgrade-liste", f"{worktree / MIGRATIONEN}: {e.strerror}") from None
    if n < MIN_MIGRATION:
        raise NachweisFehler("upgrade-liste", f"höchste Migration im Worktree {n:04d} < "
                                              f"{MIN_MIGRATION:04d}")
    return n


def pruefen(repo: Path, worktree: Path, version: str, berichte: Path, arbeitsordner: Path, *,
            je_tag: Callable[[Kontext, Ausgang], TagErgebnis] = pruefe_tag,
            kontrolle: Callable[[Kontext, TagErgebnis], dict[str, Any]] = kontrollprobe,
            rueckweg: Callable[[Kontext, TagErgebnis], dict[str, Any]] = rueckwegprobe,
            frist_sekunden: float = FRIST_SEKUNDEN,
            laeufer: Laeufer = ausfuehren) -> Ergebnis:
    """Liste und Wächter, je Tag `je_tag`, danach Kontroll- und Rückweg-Probe am jüngsten Tag;
    Berichte `berichte/upgrade-<tag>.json`. Der Stufenbericht ist der Rückgabewert (die Kette
    schreibt `upgrade.json`). Rote Prüfpunkte stehen in `blockiert`, jeder andere Fehler bricht
    ab."""
    start = time.monotonic()
    frist = Frist(frist_sekunden)
    if not (worktree / "server" / ".venv").is_dir():
        raise NachweisFehler("release-reihenfolge", "Upgrade braucht die Server-venv aus "
                                                    "`einfrieren`")
    liste = lade_liste(worktree / LISTE)
    abdeckung = pruefe_liste(liste, lese_tags(repo), version)
    ordner = arbeitsordner / "upgrade"
    try:
        ordner.mkdir(parents=True)
    except FileExistsError:
        raise NachweisFehler("upgrade-ordner", f"{ordner}: existiert schon") from None
    ctx = Kontext(repo, worktree, ordner, berichte, _n_soll(worktree), frist,
                  bau_umgebung(ordner / "umgebung"), fuzzing._paket_kennung(worktree / PAKET),
                  laeufer)
    ergebnisse: list[TagErgebnis] = []
    for a in liste.ausgaenge:
        frist.pruefe(a.tag)
        e = je_tag(ctx, a)
        _schreibe(berichte / BERICHT_TAG.format(a.tag), e.bericht, ctx.geheimnisse)
        ergebnisse.append(e)
        if e.tagordner is not None and a != liste.ausgaenge[-1]:
            shutil.rmtree(e.tagordner, ignore_errors=True)
    frist.pruefe("Kontrollprobe")
    probe = kontrolle(ctx, ergebnisse[-1])
    frist.pruefe("Rückweg-Probe")
    zurueck = rueckweg(ctx, ergebnisse[-1])
    blockiert = [r for e in ergebnisse for r in e.rot] + list(zurueck.get("rot", []))
    bericht = {
        "abdeckung": abdeckung, "n_soll": ctx.n_soll, "ports": {"alt": ALT_PORT, "neu": NEU_PORT},
        "paket": PAKET.as_posix(), "projekt": ctx.pid,
        "je_tag": {e.ausgang.tag: {"commit": e.ausgang.commit,
                                   "version_api": e.bericht.get("echtheit", {}).get("version_api"),
                                   "migration_vorher": e.bericht.get("echtheit", {})
                                   .get("migration_vorher"),
                                   "migration_nachher": e.bericht.get("migration_nachher"),
                                   "punkte": {p["name"]: p["ergebnis"]
                                              for p in e.bericht.get("punkte", [])},
                                   "bericht": BERICHT_TAG.format(e.ausgang.tag),
                                   "dauer_sekunden": e.bericht.get("dauer_sekunden")}
                   for e in ergebnisse},
        "kontrollprobe": {k: v for k, v in probe.items() if k != "punkte"},
        "rueckweg": zurueck,
        "netzschritte": len(ctx.netzschritte), "blockierend": blockiert,
        "dauer_sekunden": round(time.monotonic() - start),
    }
    geheimnisfrei(json.dumps(bericht, ensure_ascii=False), ctx.geheimnisse)
    if ergebnisse and ergebnisse[-1].tagordner is not None:
        for rest in ("data", "quelle"):
            shutil.rmtree(ergebnisse[-1].tagordner / rest, ignore_errors=True)
    return Ergebnis(bericht, blockiert, list(ctx.netzschritte))
