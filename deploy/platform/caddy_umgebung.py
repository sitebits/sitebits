#!/usr/bin/env python3
"""Caddy-Hauptdatei mit Environment/EnvironmentFiles der lokalen Unit validieren.

Nur Standardbibliothek; keine Shell-Auswertung, keine Ausgabe der Umgebung. Die Unit muss
vorher per daemon-reload eingelesen sein. Aufruf: python3 -I caddy_umgebung.py /etc/caddy/Caddyfile
"""

from __future__ import annotations

import glob
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path


def show_woerter(text: str) -> list[str]:
    """systemctl-show-Wörter mit Quotes und C-Escapes, ohne Shell-Expansion."""
    woerter: list[str] = []
    wert = ""
    quote = ""
    begonnen = False
    i = 0
    escapes = {"a": "\a", "b": "\b", "f": "\f", "n": "\n", "r": "\r",
               "$": "$", "`": "`", "t": "\t", "v": "\v", "s": " ", " ": " ",
               "\\": "\\", '"': '"', "'": "'"}
    while i < len(text):
        c = text[i]
        i += 1
        if c.isspace() and not quote:
            if begonnen:
                woerter.append(wert)
            wert, begonnen = "", False
            continue
        begonnen = True
        if c in "\"'" and (not quote or c == quote):
            quote = "" if quote else c
        elif c == "\\":
            if i == len(text):
                raise ValueError("Unvollständiges Escape in systemctl-Ausgabe")
            c = text[i]
            i += 1
            if c in escapes:
                wert += escapes[c]
            elif c in "xuU":
                laenge = {"x": 2, "u": 4, "U": 8}[c]
                ziffern = text[i:i + laenge]
                if len(ziffern) != laenge or not re.fullmatch(r"[0-9a-fA-F]+", ziffern):
                    raise ValueError("Ungültiges Escape in systemctl-Ausgabe")
                wert += chr(int(ziffern, 16))
                i += laenge
            elif c in "01234567" and re.fullmatch(r"[0-7]{2}", text[i:i + 2]):
                wert += chr(int(c + text[i:i + 2], 8))
                i += 2
            else:
                raise ValueError("Unbekanntes Escape in systemctl-Ausgabe")
        else:
            wert += c
    if quote:
        raise ValueError("Offene Quote in systemctl-Ausgabe")
    if begonnen:
        woerter.append(wert)
    return woerter


def environment_datei(text: str) -> dict[str, str]:
    """EnvironmentFile ohne Expansion, entsprechend systemd.exec und env-file.c.

    Nach einer Quote folgt wieder Wertanfang: Leerraum überspringen, weitere Quotes oder
    unquotierten Text anhängen. Im unquotierten Text bleiben Quotes wörtlich. Ungültige
    Namen werden nach dem vollständigen Wert übersprungen; Warnungen enthalten keine Werte.
    """
    werte: dict[str, str] = {}
    i = 0
    while i < len(text):
        # systemd (env-file.c) behandelt \n UND \r als Zeilenende.
        ende = min((k for k in (text.find("\n", i), text.find("\r", i)) if k >= 0),
                   default=len(text))
        zeile = text[i:ende].strip(" \t\r")
        if not zeile or zeile.startswith(("#", ";")) or "=" not in zeile:
            i = ende + 1
            continue
        gleich = text.index("=", i, ende)
        name = text[i:gleich].strip(" \t\r")
        i = gleich + 1
        zustand = "anfang"
        wert = ""
        leerraum: int | None = None
        while i < len(text):
            c = text[i]
            i += 1
            if zustand in ("anfang", "wert") and c in "\n\r":
                break
            if zustand == "anfang":
                if c in " \t":
                    continue
                if c in "\"'":
                    zustand = c
                    continue
                zustand = "wert"
            elif zustand in "\"'" and c == zustand:
                zustand = "anfang"
                continue
            if c == "\\" and zustand != "'":
                if i == len(text):
                    break  # systemd ignoriert einen abschließenden Backslash.
                folgend = text[i]
                i += 1
                if zustand == "wert":
                    leerraum = None
                if folgend in "\n\r":
                    continue
                if zustand == '"' and folgend not in '$`"\\':
                    wert += "\\"
                wert += folgend
            else:
                if zustand == "wert":
                    if c not in " \t":
                        leerraum = None
                    elif leerraum is None:
                        leerraum = len(wert)
                wert += c
        if zustand == "wert" and leerraum is not None:
            wert = wert[:leerraum]
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
            print("Warnung: ungültiger Variablenname in EnvironmentFile; Eintrag ignoriert.",
                  file=sys.stderr)
            continue
        werte[name] = wert
    return werte


def property_lesen(name: str) -> str:
    lauf = subprocess.run(["systemctl", "show", "caddy", "-p", name, "--value"],
                          check=True, stdout=subprocess.PIPE, text=True)
    return lauf.stdout.strip()


def umgebung() -> dict[str, str]:
    # Keine SCANVIEW_*, Proxy- oder sonstigen Werte aus der aufrufenden root-Shell erben.
    env = {"PATH": os.defpath}
    for eintrag in show_woerter(property_lesen("Environment")):
        name, trenner, wert = eintrag.partition("=")
        if not trenner or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
            raise ValueError("Ungültiger Environment-Eintrag der Caddy-Unit")
        env[name] = wert
    # systemctl show: /pfad (ignore_errors=no) /weiterer/pfad (ignore_errors=yes).
    dateien = property_lesen("EnvironmentFiles")
    while dateien:
        treffer = re.match(r"(.*?) \(ignore_errors=(yes|no)\)(?:\s+|$)", dateien, re.DOTALL)
        if treffer is None:
            raise ValueError("EnvironmentFiles-Ausgabe nicht lesbar")
        muster, optional = treffer.groups()
        dateien = dateien[treffer.end():]
        # Einige systemctl-Versionen drucken den Pfad unquotiert, auch bei Leerzeichen.
        if muster.startswith(('"', "'")):
            [muster] = show_woerter(muster)
        if not muster.startswith("/"):
            raise ValueError("EnvironmentFile-Pfad ist nicht absolut")
        pfade = sorted(glob.glob(muster))
        if not pfade and optional == "no":
            raise ValueError("Pflicht-EnvironmentFile fehlt")
        for pfad in pfade:
            # Nur fehlende optionale Dateien ignorieren, keine Lesefehler/Syntaxfehler.
            try:
                text = Path(pfad).read_bytes().decode("utf-8")
            except FileNotFoundError:
                if optional == "yes":
                    continue
                raise
            env.update(environment_datei(text))
    for eintrag in show_woerter(property_lesen("UnsetEnvironment")):
        name, trenner, wert = eintrag.partition("=")
        if not trenner or env.get(name) == wert:
            env.pop(name, None)
    return env


def main() -> int:
    if len(sys.argv) != 2:
        print("Aufruf: caddy_umgebung.py /etc/caddy/Caddyfile", file=sys.stderr)
        return 1
    try:
        caddy = shutil.which("caddy")
        if not caddy:
            raise ValueError("caddy fehlt im PATH")
        return subprocess.run([caddy, "validate", "--config", sys.argv[1],
                               "--adapter", "caddyfile"], env=umgebung(), check=False).returncode
    except (OSError, ValueError, subprocess.CalledProcessError) as e:
        # Keine Inhalte aus EnvironmentFile oder Environment ausgeben (können Secrets sein).
        print(f"Caddy-Umgebung nicht lesbar ({type(e).__name__}); "
              "Environment/EnvironmentFiles der Unit prüfen.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
