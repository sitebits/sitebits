"""Vollständiger Installer rootlos: nur Pfade/Rootprüfung umgebogen, Hostwerkzeuge im PATH.

Wie test_einrichten_probe, aber ohne Container-Root. SQLite und Dateikopien sind echt;
systemctl/caddy/curl sind strenge Attrappen. Keine Produktions-Testschalter.
"""
from __future__ import annotations

import json
import os
import re
import runpy
import shutil
import sqlite3
import subprocess
from pathlib import Path

import pytest

from scanview_nachweise.betrieb import lies_updates

PLATFORM = Path(__file__).resolve().parents[2] / "deploy/platform"
RENDERER = runpy.run_path(str(PLATFORM / "instanz_rendern.py"))
UMGEBUNG = runpy.run_path(str(PLATFORM / "caddy_umgebung.py"))

STUB = r'''
import json, os, pathlib, shutil, sqlite3, subprocess, sys
p = pathlib.Path
cfg = json.loads(p(CONFIG).read_text())
root = p(cfg["root"])
name, args = p(sys.argv[0]).name, sys.argv[1:]
with (root / "aufrufe").open("a") as f:
    f.write(json.dumps([name, *args]) + "\n")
def fail(text):
    print(text, file=sys.stderr)
    sys.exit(1)
def count(kind):
    path = root / (kind + "-anzahl")
    n = int(path.read_text()) + 1 if path.exists() else 1
    path.write_text(str(n))
    return n
if name == "systemctl":
    if args[:2] == ["show", "caddy"]:
        key = args[3]
        values = {"LoadState": "not-found" if cfg.get("ohne_unit") else "loaded",
                  "Environment": cfg["environment"], "EnvironmentFiles": cfg["files"],
                  "UnsetEnvironment": "ENTFERNEN"}
        print(values[key])
    elif args == ["is-active", "--quiet", "caddy"]:
        sys.exit(1 if cfg.get("inaktiv") else 0)
    elif args == ["reload", "caddy"]:
        n = count("reload")
        if cfg.get("fehler") == "reload" and n == 1:
            fail("RELOAD FEHLER")
        if cfg.get("rueckweg_fehler") and n > 1:
            fail("RUECKWEG RELOAD FEHLER")
        if cfg.get("fehler") == "protokoll" and n == 1:
            log = root / "var/log/scanview/updates.log"
            log.unlink()
            log.mkdir()
    elif (args[0] == "restart" and args[1].startswith("scanview-")
          and args[1].endswith("-server.service")):
        (root / "neu-gestartet").touch()
        if cfg.get("fehler") == "neustart":
            fail("NEUSTART FEHLER")
    elif args[0] not in ("daemon-reload", "enable", "restart", "start", "disable", "--no-pager"):
        fail("UNERWARTETER SYSTEMCTL-AUFRUF")
elif name == "caddy":
    n = count("validate")
    assert args == ["validate", "--config", str(root / "etc/caddy/Caddyfile"),
                    "--adapter", "caddyfile"], args
    if (os.environ.get("SCANVIEW_WEB") != "/opt/test web" or
            os.environ.get("SCANVIEW_DATA") != "/srv/test data"):
        fail("wrong argument count after root: UNIT-UMGEBUNG FEHLT")
    assert os.environ.get("LITERAL") == "$(touch /tmp/niemals) $HOME `id`"
    assert "ENTFERNEN" not in os.environ and "AUS_AUFRUFER" not in os.environ
    if cfg.get("fehler") == "validate" and n == 1:
        fail("VALIDATE FEHLER mit Diagnose")
    if cfg.get("diagnose"):
        print(cfg["diagnose"])
    if cfg.get("hash"):
        assert os.environ.get("HASH") == cfg["hash"]
        assert os.environ.get("BEFEHL") == "`id`"
    print("Valid configuration (Attrappe)")
elif name == "curl":
    n = count("curl")
    if not (root / "neu-gestartet").exists():
        fail("ALTER DIENST UNTEN")
    if cfg.get("fehler") == "gesundheit":
        fail("GESUNDHEIT FEHLER")
    if cfg.get("fehler") == "probe" and (root / "reload-anzahl").exists():
        print("503", end="")
        sys.exit(22)
    if args[-1].endswith("/api/barrierefreiheit"):
        print(json.dumps(dict(kontakt="mailto:test@example.org", erklaerung="/e",
                              impressum="/i", datenschutz="/d")))
    else:
        if "-o" not in args or args[args.index("-o") + 1] != "/dev/null":
            print(cfg.get("koerper", '{"ok":true}'))
        if "-w" in args:
            print("200", end="")
elif name == "id":
    if args == ["caddy"] and cfg.get("ohne_nutzer"):
        sys.exit(1)
    if "-nG" in args:
        print("scanview")
elif name == "getent":
    print("scanview-deploy:x:992:")
elif name == "install":
    filtered = []
    it = iter(args)
    for arg in it:
        if arg in ("-o", "-g"):
            next(it)
        else:
            filtered.append(arg)
    sys.exit(subprocess.run(["/usr/bin/install", *filtered]).returncode)
elif name in ("chown", "setfacl"):
    pass
elif name == "git":
    print("a" * 40)
elif name == "runuser":
    sys.exit(subprocess.run(args[args.index("--") + 1:]).returncode)
elif name == "sqlite3":
    db, command = args
    assert command.startswith(".backup "), command
    with sqlite3.connect(db) as source, sqlite3.connect(command[8:].strip("'")) as dest:
        source.backup(dest)
elif name == "rsync":
    source, dest = map(p, args[-2:])
    shutil.copytree(source, dest, dirs_exist_ok=True)
elif name == "uv":
    if cfg.get("fehler") == "spaeter":
        fail("UV FEHLER")
    p(".venv").mkdir(exist_ok=True)
else:
    fail("UNERWARTETES WERKZEUG " + name)
'''


class Probe:
    def __init__(self, tmp_path: Path, *, instanz: str = "", **optionen):
        self.root = tmp_path / "host"
        self.root.mkdir()
        self.instanz = instanz
        self.nutzer = "scanview" + ("-" + instanz if instanz else "")
        self.repo = tmp_path / "repo"
        shutil.copytree(PLATFORM, self.repo / "deploy/platform")
        for datei in ("server/uv.lock", "web/dist/index.html", "web/dist/portal.html"):
            pfad = self.repo / datei
            pfad.parent.mkdir(parents=True, exist_ok=True)
            pfad.write_text("neue Version\n")
        for ordner in ("etc/caddy", "run/lock", "var/tmp", "etc/systemd/system",
                       "var/log", "var/backups", "var/lib", "usr/local/sbin"):
            (self.root / ordner).mkdir(parents=True, exist_ok=True)
        self.ziel = self.root / "etc/caddy" / (self.nutzer + ".caddy")
        self.ziel.write_text("# alte Caddy-Datei\n")
        self.ziel.chmod(0o640)
        (self.root / "etc/caddy/Caddyfile").write_text(f"import {self.ziel}\n")
        envdatei = self.root / "caddy umgebung.env"
        envdatei.write_text("# systemd, keine Shell\nSCANVIEW_DATA='/srv/test data'\n"
                           "LITERAL='$(touch /tmp/niemals) $HOME `id`'\nENTFERNEN=ja\n")
        self.config = tmp_path / "config.json"
        self.werte = {"root": str(self.root),
                      "environment": '"SCANVIEW_WEB=/opt/test web" SCANVIEW_DATA=falsch',
                      "files": f'"{envdatei}" (ignore_errors=no) '
                               f'{self.root}/fehlt (ignore_errors=yes)', **optionen}
        self.bin = tmp_path / "bin"
        self.bin.mkdir()
        for name in ("systemctl", "caddy", "curl", "id", "getent", "install", "chown",
                     "setfacl", "git", "runuser", "sqlite3", "rsync", "uv"):
            stubdatei = self.bin / name
            stubdatei.write_text("#!/usr/bin/python3\nCONFIG=" + repr(str(self.config)) + STUB)
            stubdatei.chmod(0o755)
        self.skript = tmp_path / "einrichten.sh"
        self.text = RENDERER["installer_rendern"](
            PLATFORM, RENDERER["Instanz"](instanz, 8811 if instanz else None))
        # Nur Hostpfade ersetzen, nicht Interpreter/Werkzeuge. Keine Ablaufzweige abschneiden.
        self.text = re.sub(r"/(?:etc|opt|srv|var|run|usr/local/sbin)(?=/)",
                           lambda m: str(self.root) + m[0], self.text)
        self.text = self.text.replace('[[ $EUID -eq 0 ]]',
                                      '[[ $EUID -eq ' + str(os.geteuid()) + ' ]]')
        self.text = self.text.replace('== 0 ]]', '== ' + str(os.geteuid()) + ' ]]')
        self.text = self.text.replace('== 0:600:1 ]]', f'== {os.geteuid()}:600:1 ]]')
        self.text = self.text.replace('== 0:700 ]]', f'== {os.geteuid()}:700 ]]')
        # Standard: Helfer neben der aufgerufenen Kopie. Benannt: SKRIPT_ORDNER aus Renderer.
        shutil.copyfile(PLATFORM / "caddy_umgebung.py", tmp_path / "caddy_umgebung.py")
        self.db = self.root / "srv" / self.nutzer / "state/scanview.db"
        self.db.parent.mkdir(parents=True)
        with sqlite3.connect(self.db) as db:
            db.execute("CREATE TABLE bestand (wert TEXT)")
            db.execute("INSERT INTO bestand VALUES ('vorher')")
        self.code = self.root / "opt" / self.nutzer / "web/index.html"
        self.code.parent.mkdir(parents=True)
        self.code.write_text("vorher\n")

    def lauf(self, **env):
        self.config.write_text(json.dumps(self.werte))
        self.skript.write_text(self.text)
        return subprocess.run(["bash", str(self.skript), str(self.repo)],
                              capture_output=True, text=True, check=False, timeout=30,
                              env={**os.environ, "PATH": f"{self.bin}:{os.defpath}",
                                   "AUS_AUFRUFER": "nicht-erben", **env})

    @property
    def log(self):
        return (self.root / "var/log" / self.nutzer / "updates.log").read_text()

    @property
    def aufrufe(self):
        return [json.loads(z) for z in (self.root / "aufrufe").read_text().splitlines()]

    @property
    def backups(self):
        return self.root / "var/backups" / self.nutzer / "update-sicherungen"


def test_geaendert_erfolgreich(tmp_path):
    p = Probe(tmp_path)
    r = p.lauf()
    assert r.returncode == 0, r.stderr
    assert p.ziel.read_bytes() == (PLATFORM / "scanview.caddy").read_bytes()
    assert p.code.read_text() == "neue Version\n"
    assert [a for a in p.aufrufe if a == ["systemctl", "reload", "caddy"]] == [
        ["systemctl", "reload", "caddy"]]
    assert "Valid configuration" in p.log
    assert lies_updates(p.log)[0].ergebnis == "ok"
    [sicherung] = p.backups.glob("*.db.caddy")
    assert sicherung.read_text() == "# alte Caddy-Datei\n"
    assert sicherung.stat().st_mode & 0o777 == 0o600
    assert ["install", "-o", "root", "-g", "root", "-m", "0600", str(p.ziel),
            str(sicherung)] in p.aufrufe
    assert p.backups.stat().st_mode & 0o777 == 0o700
    assert p.ziel.stat().st_mode & 0o777 == 0o644
    reload_index = p.aufrufe.index(["systemctl", "reload", "caddy"])
    assert reload_index > p.aufrufe.index(["systemctl", "restart", "scanview-server.service"])
    assert reload_index > next(i for i, a in enumerate(p.aufrufe) if a[0] == "curl")
    assert "Backend gesund" in p.log and "caddy-pruefen.sh" in p.log


def test_unveraendert_ohne_reload(tmp_path):
    p = Probe(tmp_path)
    p.ziel.write_bytes((PLATFORM / "scanview.caddy").read_bytes())
    inode = p.ziel.stat().st_ino
    r = p.lauf()
    assert r.returncode == 0, r.stderr
    assert p.ziel.stat().st_ino == inode
    assert "unverändert" in p.log
    assert len([a for a in p.aufrufe if a[0] == "caddy"]) == 1
    assert not [a for a in p.aufrufe if a[:2] == ["systemctl", "reload"]]
    assert not list(p.backups.glob("*.caddy"))


@pytest.mark.parametrize("fehler", ["validate", "reload", "probe"])
def test_rueckweg_nach_neustart(tmp_path, fehler):
    p = Probe(tmp_path, fehler=fehler)
    db_vorher = p.db.read_bytes()
    r = p.lauf()
    assert r.returncode != 0
    if fehler == "probe":
        assert "Gesundheitsprobe nach Caddy-Reload gescheitert" in r.stderr
        assert "HTTP 503 (curl Exit 22)" in p.log
    else:
        assert fehler.upper() + " FEHLER" in r.stderr
        assert fehler.upper() + " FEHLER" in p.log
    assert "Rückweg abgeschlossen" in p.log
    assert p.ziel.read_text() == "# alte Caddy-Datei\n"
    assert p.ziel.stat().st_mode & 0o777 == 0o640
    assert p.code.read_text() == "neue Version\n" and p.db.read_bytes() == db_vorher
    assert lies_updates(p.log)[0].ergebnis == "abgebrochen"
    assert len([a for a in p.aufrufe if a[0] == "caddy"]) == 2
    assert ["systemctl", "restart", "scanview-server.service"] in p.aufrufe


def test_rueckweg_scheitert_laut(tmp_path):
    p = Probe(tmp_path, fehler="reload", rueckweg_fehler=True)
    r = p.lauf()
    assert r.returncode != 0
    assert "Caddy-Rückweg gescheitert" in r.stderr
    assert "RUECKWEG RELOAD FEHLER" in r.stderr and "RUECKWEG RELOAD FEHLER" in p.log
    assert p.ziel.read_text() == "# alte Caddy-Datei\n"


@pytest.mark.parametrize("fehler", ["spaeter", "neustart", "gesundheit"])
def test_abbruch_vor_caddy_laesst_snippet_unberuehrt(tmp_path, fehler):
    p = Probe(tmp_path, fehler=fehler)
    r = p.lauf()
    assert r.returncode != 0
    assert not [a for a in p.aufrufe if a[0] == "caddy" or a[:2] == ["systemctl", "reload"]]
    assert not list(p.backups.glob("*.caddy*"))
    assert p.ziel.read_text() == "# alte Caddy-Datei\n"
    assert lies_updates(p.log)[0].ergebnis == "abgebrochen"


def test_defektes_abschlussprotokoll_verhindert_rueckweg_reload_nicht(tmp_path):
    p = Probe(tmp_path, fehler="protokoll")
    r = p.lauf()
    assert r.returncode != 0 and "Update-Protokoll" in r.stderr
    assert "Caddy zurückgesetzt" in r.stderr
    assert p.ziel.read_text() == "# alte Caddy-Datei\n"
    assert p.aufrufe.count(["systemctl", "reload", "caddy"]) == 2


@pytest.mark.parametrize("modus", ["aus", "ohne_unit", "inaktiv"])
def test_fremd_caddy_nur_diff(tmp_path, modus):
    p = Probe(tmp_path, **{modus: True}, ohne_nutzer=True)
    r = p.lauf(SCANVIEW_CADDY="0" if modus == "aus" else "1")
    assert r.returncode == 0, r.stderr
    assert p.ziel.read_text() == "# alte Caddy-Datei\n"
    assert "vom Betreiber verwaltet" in p.log
    assert "--- " in r.stdout and "+handle /plan" in r.stdout
    assert not [a for a in p.aufrufe if a[0] in ("caddy", "setfacl")]
    assert ["systemctl", "reload", "caddy"] not in p.aufrufe


def test_benannte_instanz_gerendert(tmp_path):
    p = Probe(tmp_path, instanz="beispiel")
    andere = [p.root / "etc/caddy/scanview.caddy", p.root / "opt/scanview/web/index.html"]
    for pfad in andere:
        pfad.parent.mkdir(parents=True, exist_ok=True)
        pfad.write_text("andere Instanz\n")
    vorher = [(pfad.read_bytes(), pfad.stat().st_mode, pfad.stat().st_ino) for pfad in andere]
    r = p.lauf()
    assert r.returncode == 0, r.stderr
    text = p.ziel.read_text()
    assert "127.0.0.1:8811" in text and "/opt/scanview-beispiel/web" in text
    assert "{$SCANVIEW_" not in text
    assert any(a[-1] == "http://127.0.0.1:8811/api/gesundheit" for a in p.aufrufe)
    assert list(p.backups.glob("*.db.caddy"))
    assert vorher == [(pfad.read_bytes(), pfad.stat().st_mode, pfad.stat().st_ino)
                      for pfad in andere]


def test_negativkontrolle_ohne_unit_umgebung(tmp_path):
    p = Probe(tmp_path)
    p.werte["environment"] = ""
    r = p.lauf()
    assert r.returncode != 0
    assert "UNIT-UMGEBUNG FEHLT" in r.stderr and "UNIT-UMGEBUNG FEHLT" in p.log
    assert p.code.read_text() == "neue Version\n"


def test_ersteinrichtung_nur_hinweis(tmp_path):
    p = Probe(tmp_path)
    shutil.rmtree(p.db.parents[1])
    shutil.rmtree(p.code.parents[1])
    r = p.lauf()
    assert r.returncode == 0, r.stderr
    assert "Ersteinrichtung" in p.log
    assert p.ziel.read_text() == "# alte Caddy-Datei\n"
    assert not [a for a in p.aufrufe if a[0] == "caddy"]


def test_environment_datei_ohne_shell_expansion():
    text = "# Kommentar\n; auch Kommentar\nIGNORIEREN\n A = eins zwei  \nB='drei\nvier'\n"
    text += 'C="$HOME `id` \\" \\q"\nD=eins\\\nzwei\nE=wort"quote"\nF=\n'
    assert UMGEBUNG["environment_datei"](text) == {
        "A": "eins zwei", "B": "drei\nvier", "C": '$HOME `id` " \\q',
        "D": "einszwei", "E": 'wort"quote"', "F": ""}


def test_pflicht_environmentfile_fehlt(tmp_path):
    p = Probe(tmp_path)
    p.werte["files"] = f"{p.root}/fehlt (ignore_errors=no)"
    r = p.lauf()
    assert r.returncode != 0 and "Caddy-Umgebung nicht lesbar" in r.stderr
    assert p.ziel.read_text() == "# alte Caddy-Datei\n"


def test_systemctl_c_escapes_und_quotes():
    assert UMGEBUNG["show_woerter"](
        r'''"A=mit Leerraum" "B=\"Zitat\"" C=Gr\u00fc\u00dfe D=\x2fpfad E=\134 F=\n''') == [
            "A=mit Leerraum", 'B="Zitat"', "C=Grüße", "D=/pfad", "E=\\", "F=\n"]


def test_environmentfiles_unquotiert_und_letzter_wert_gewinnt(tmp_path):
    p = Probe(tmp_path)
    erste = p.root / "erste.env"
    erste.write_text("SCANVIEW_DATA=falsch\n")
    zweite = p.root / "caddy umgebung.env"
    p.werte["files"] = f"{erste} (ignore_errors=no) {zweite} (ignore_errors=no)"
    r = p.lauf()
    assert r.returncode == 0, r.stderr


@pytest.mark.parametrize("fehler", ["validate", "reload", "probe"])
def test_fehlende_altdatei_wird_beim_rueckweg_entfernt(tmp_path, fehler):
    p = Probe(tmp_path, fehler=fehler)
    p.ziel.unlink()
    r = p.lauf()
    assert r.returncode != 0 and "Rückweg abgeschlossen" in p.log
    assert not p.ziel.exists()
    [marker] = p.backups.glob("*.db.caddy-fehlte")
    assert marker.stat().st_mode & 0o777 == 0o600


def test_symlink_ziel_nicht_angefasst(tmp_path):
    p = Probe(tmp_path)
    fremd = tmp_path / "fremd"
    fremd.write_text("fremde Konfiguration")
    p.ziel.unlink()
    p.ziel.symlink_to(fremd)
    r = p.lauf()
    assert r.returncode != 0 and "Symlink" in r.stderr
    assert fremd.read_text() == "fremde Konfiguration"
    assert p.code.read_text() == "neue Version\n"
    assert not [a for a in p.aufrufe if a[0] == "caddy"]


def test_negativkontrolle_env_uebergabe_entfernt(tmp_path):
    p = Probe(tmp_path)
    helfer = tmp_path / "caddy_umgebung.py"
    text = helfer.read_text()
    assert "env=umgebung()" in text
    helfer.write_text(text.replace("env=umgebung()", "env={}"))
    r = p.lauf()
    # Derselbe Erfolgspfad wie test_geaendert_erfolgreich muss mit der Mutation fehlschlagen.
    assert r.returncode != 0 and "UNIT-UMGEBUNG FEHLT" in r.stderr
    assert p.ziel.read_text() == "# alte Caddy-Datei\n"


def test_log_diagnose_kann_keinen_erfolg_vortaeuschen():
    assert lies_updates("# caddy 2026-12-16T00:00:00Z ergebnis=ok\n") == []


def test_negativkontrolle_caddy_vor_neustart(tmp_path):
    p = Probe(tmp_path)
    spaet = '\t\tcaddy_update\n'
    assert p.text.count(spaet) == 1
    p.text = p.text.replace(spaet, '')
    p.text = p.text.replace('echo "== 1. Nutzer"', 'caddy_update\necho "== 1. Nutzer"')
    r = p.lauf()
    assert r.returncode != 0 and "ALTER DIENST UNTEN" in r.stderr
    assert p.code.read_text() == "vorher\n"
    assert p.ziel.read_text() == "# alte Caddy-Datei\n"


@pytest.mark.parametrize("schritt", range(1, 10))
def test_abbruch_in_installationsschritt_beruehrt_caddy_nicht(tmp_path, schritt):
    p = Probe(tmp_path)
    marker = f'echo "== {schritt}. '
    assert p.text.count(marker) == 1
    p.text = p.text.replace(marker, 'fehler "ABBRUCHKONTROLLE"\n' + marker)
    vorher = (p.ziel.read_bytes(), p.ziel.stat().st_mode, p.ziel.stat().st_ino)
    r = p.lauf()
    assert r.returncode != 0 and "ABBRUCHKONTROLLE" in r.stderr
    assert vorher == (p.ziel.read_bytes(), p.ziel.stat().st_mode, p.ziel.stat().st_ino)
    assert not [a for a in p.aufrufe if a[0] == "caddy" or a[:2] == ["systemctl", "reload"]]
    assert not list(p.backups.glob("*.caddy*"))


@pytest.mark.parametrize("trenner", [
    "\r", "\v", "\f", "\x1c", "\x1d", "\x1e", "\x85", "\u2028", "\u2029"])
def test_log_injektion_altdatei_und_negativkontrolle(trenner):
    gefaelscht = ("2026-12-17T00:00:00Z ungeprüft - - "
                 "sicherung=- artefakte=- ergebnis=ok")
    angriff = "# caddy Diagnose" + trenner + gefaelscht + "\n"
    assert lies_updates(angriff) == []
    # Alter Leser splitlines(): derselbe Angriff erzeugt eine gültige Erfolgszeile.
    [falsch] = lies_updates("\n".join(angriff.splitlines()))
    assert falsch.ergebnis == "ok"
    assert lies_updates(gefaelscht + "\n")[0].ergebnis == "ok"


def test_diagnose_maskiert_und_http_koerper_nicht_protokolliert(tmp_path):
    gefaelscht = "2026-12-17T00:00:00Z ungeprüft - - sicherung=- artefakte=- ergebnis=ok"
    diagnose = "DIAGNOSE" + "\r\v\f\x1c\x1d\x1e\x85\u2028\u2029\x1b" + gefaelscht
    p = Probe(tmp_path, diagnose=diagnose, koerper="KOERPER" + diagnose)
    r = p.lauf()
    assert r.returncode == 0, r.stderr
    assert "KOERPER" not in p.log and "KOERPER" not in r.stdout
    erwartet = "".join(z if z.isprintable() else
                       (f"\\x{ord(z):02x}" if ord(z) < 256 else f"\\u{ord(z):04x}")
                       for z in diagnose)
    assert erwartet in p.log
    assert "ungeprüft" in erwartet  # druckbares UTF-8 bleibt lesbar
    assert all(c.isprintable() for z in p.log.split("\n")
               if z.startswith("# caddy ") for c in z)
    assert len(lies_updates(p.log)) == 1


def test_hash_und_backticks_in_unit_environment(tmp_path):
    p = Probe(tmp_path, hash="$2a$14$abc")
    p.werte["environment"] += r' "HASH=\$2a\$14\$abc" "BEFEHL=\`id\`"'
    r = p.lauf()
    assert r.returncode == 0, r.stderr
    assert lies_updates(p.log)[0].ergebnis == "ok"


@pytest.mark.parametrize("wert", [r'"HASH=\$2a\$14\$abc"', r'"BEFEHL=\`id\`"'])
def test_show_escapes_ohne_expansion(wert):
    assert UMGEBUNG["show_woerter"](wert) == [wert[1:-1].replace("\\", "")]
    with pytest.raises(ValueError, match="Unbekanntes Escape"):
        UMGEBUNG["show_woerter"](r'"HASH=\q"')


def test_unveraendert_aber_ungueltig_bricht_ab(tmp_path):
    p = Probe(tmp_path, fehler="validate")
    p.ziel.write_bytes((PLATFORM / "scanview.caddy").read_bytes())
    vorher = p.ziel.stat().st_ino
    r = p.lauf()
    assert r.returncode != 0 and "Unveränderte Caddy-Konfiguration ungültig" in r.stderr
    assert p.ziel.stat().st_ino == vorher
    assert ["systemctl", "reload", "caddy"] not in p.aufrufe
    assert lies_updates(p.log)[0].ergebnis == "abgebrochen"


def test_environmentfile_systemd_werte_und_ungueltige_namen(capsys):
    # systemd.exec(5), EnvironmentFile; env-file.c: Quote-Ende -> PRE_VALUE.
    text = ('A="eins"zwei\nB=\'eins\' zwei  \nC="eins " "zwei"\n'
            'D=wert"quote"\nE=wort\\ \nF="offen\n')
    assert UMGEBUNG["environment_datei"](text) == {
        "A": "einszwei", "B": "einszwei", "C": "eins zwei", "D": 'wert"quote"',
        "E": "wort ", "F": "offen\n"}
    assert UMGEBUNG["environment_datei"](
        'A=vorher\nexport A=geheim\n1B=geheim\nA=nachher\n') == {"A": "nachher"}
    warnung = capsys.readouterr().err
    assert warnung.count("Eintrag ignoriert") == 2
    assert "geheim" not in warnung


def test_environmentfile_cr_wie_systemd():
    # env-file.c: NEWLINE = "\n\r"; CR beendet Wert und Zeile, Backslash-CR ist Fortsetzung.
    lies = UMGEBUNG["environment_datei"]
    assert lies("A=1\rB=2\n") == {"A": "1", "B": "2"}
    assert lies("A=x\\\r\nB=2\r\n") == {"A": "x", "B": "2"}
    assert lies("FOO=bar\r\n") == {"FOO": "bar"}
    assert lies('A="x\ry"\n') == {"A": "x\ry"}  # in Quotes wörtlich

def test_environmentfile_ungueltige_mehrzeile_ueberspringt_ganzen_wert(capsys):
    assert UMGEBUNG["environment_datei"](
        'export A="\nFAKE=nein\n"\nECHT=ja\n') == {"ECHT": "ja"}
    assert "Eintrag ignoriert" in capsys.readouterr().err


@pytest.mark.parametrize("unsicher", [
    "symlink", "modus", "datei", "lock-symlink", "lock-modus", "lock-hardlink"])
def test_unsicheres_schloss_abgelehnt(tmp_path, unsicher):
    p = Probe(tmp_path)
    ordner = p.root / "run/scanview"
    fremd = tmp_path / "fremd"
    fremd.mkdir()
    if unsicher == "symlink":
        ordner.symlink_to(fremd)
    elif unsicher == "datei":
        ordner.write_text("fremd")
    else:
        ordner.mkdir(mode=0o755 if unsicher == "modus" else 0o700)
        lock = ordner / "caddy.lock"
        if unsicher == "lock-symlink":
            lock.symlink_to(fremd / "fehlt")
        elif unsicher.startswith("lock-"):
            lock.write_text("fremd")
            lock.chmod(0o644 if unsicher == "lock-modus" else 0o600)
            if unsicher == "lock-hardlink":
                os.link(lock, fremd / "zweiter-name")
    r = p.lauf()
    assert r.returncode != 0 and ("Schloss" in r.stderr or "Symlink" in r.stderr)
    assert p.ziel.read_text() == "# alte Caddy-Datei\n"
    assert not [a for a in p.aufrufe if a[0] == "caddy"]


def test_schloss_ausserhalb_weltbeschreibbarem_run_lock(tmp_path):
    p = Probe(tmp_path)
    lock_alt = p.root / "run/lock/scanview-caddy.lock"
    lock_alt.write_text("von anderem Nutzer blockiert")
    lock_alt.chmod(0o666)
    r = p.lauf()
    assert r.returncode == 0, r.stderr
    ordner = p.root / "run/scanview"
    assert ordner.stat().st_mode & 0o777 == 0o700
    assert (ordner / "caddy.lock").stat().st_mode & 0o777 == 0o600
    assert lock_alt.read_text() == "von anderem Nutzer blockiert"


@pytest.mark.parametrize("geaendert", [False, True])
def test_fehlende_hauptdatei_nur_bei_uebernahme_fehler(tmp_path, geaendert):
    p = Probe(tmp_path)
    (p.root / "etc/caddy/Caddyfile").unlink()
    if not geaendert:
        p.ziel.write_bytes((PLATFORM / "scanview.caddy").read_bytes())
    vorher = p.ziel.read_bytes()
    r = p.lauf()
    assert (r.returncode != 0) == geaendert, r.stderr
    assert "SCANVIEW_CADDY=0" in (r.stderr if geaendert else p.log)
    assert p.ziel.read_bytes() == vorher
    assert not [a for a in p.aufrufe if a[0] == "caddy"]
    assert not list(p.backups.glob("*.caddy*"))


def test_eigene_hauptdatei_mit_opt_out(tmp_path):
    p = Probe(tmp_path)
    (p.root / "etc/caddy/Caddyfile").unlink()
    r = p.lauf(SCANVIEW_CADDY="0")
    assert r.returncode == 0, r.stderr
    assert p.ziel.read_text() == "# alte Caddy-Datei\n"
    assert not [a for a in p.aufrufe if a[0] == "caddy"]


@pytest.mark.parametrize("fehler", [None, "validate", "reload", "sicherung"])
def test_dokumentierter_uebergang_mit_rueckweg(tmp_path, fehler):
    p = Probe(tmp_path, fehler=fehler)
    doku = (PLATFORM.parents[1] / "docs/public/betrieb.md").read_text()
    abschnitt = doku.split("### Update von Versionen vor 0.14.0\n", 1)[1]
    skript = abschnitt.split("```bash\n", 1)[1].split("```", 1)[0]
    skript = skript.replace("NEU=/root/scanview-deploy/0.14.0", f'NEU="{p.repo}"')
    skript = skript.replace("/root/scanview-caddy-vor-0.14.0.", str(tmp_path / "sicherung."))
    skript = skript.replace("/etc/caddy/", str(p.root / "etc/caddy") + "/")
    p.config.write_text(json.dumps(p.werte))
    if fehler == "sicherung":
        p.ziel.unlink()
    r = subprocess.run(["bash", "-c", skript], capture_output=True, text=True,
                       check=False, env={**os.environ, "PATH": f"{p.bin}:{os.defpath}"})
    assert (r.returncode != 0) == bool(fehler), r.stderr
    if fehler == "sicherung":
        assert not p.ziel.exists()
        assert not (p.root / "aufrufe").exists()
        return
    if fehler:
        assert p.ziel.read_text() == "# alte Caddy-Datei\n"
        assert p.ziel.stat().st_mode & 0o777 == 0o640
        assert "Rückweg" in r.stderr
    else:
        assert p.ziel.read_bytes() == (PLATFORM / "scanview.caddy").read_bytes()
    [sicherung] = tmp_path.glob("sicherung.*")
    assert sicherung.read_text() == "# alte Caddy-Datei\n"
    assert ["systemctl", "reload", "caddy"] in p.aufrufe
    assert p.code.read_text() == "vorher\n"
