# Betriebsanleitung scanview-Plattform

Diese Anleitung beschreibt, wie eine scanview-Plattform eingerichtet, aktualisiert, gesichert und
gehärtet wird. Sie richtet sich an Administratoren eines eigenen Linux-Servers. Hersteller- und
Kontaktangaben, Zweck und Supportzeitraum stehen im [README](../../README.md).

## Aufbau

- **Caddy** nimmt HTTPS-Anfragen an, setzt die Sicherheits-Header, liefert das Web-Bundle
  (Portal und Viewer) und die Projektpakete aus und fragt vor jeder Paketdatei den Dienst.
- **scanview-server** (systemd-Dienst, Nutzer `scanview`) lauscht nur auf `127.0.0.1:8803` und
  verwaltet Konten, Sitzungen, Rechte, Bearbeitungen und das Bearbeitungsprotokoll in einer
  SQLite-Datenbank.
- **Projektpakete** liegen als Dateien unter `/srv/scanview/data/<projectId>/`; der Dienst liest
  sie nur.

| Pfad | Inhalt | Rechte |
|---|---|---|
| `/opt/scanview/server`, `/opt/scanview/web` | Programm und Web-Bundle | root, nur lesbar |
| `/etc/scanview/scanview-server.env` | Einstellungen (keine Geheimnisse) | root:scanview 0640 |
| `/srv/scanview/state` | Datenbank, Sicherungen, Git-Export | scanview 0700 |
| `/srv/scanview/data` | Projektpakete | root:scanview 0750, Caddy lesend per ACL |

Die Dateien für Einrichtung und Betrieb liegen in `deploy/platform/`:

| Datei | Zweck |
|---|---|
| `einrichten.sh` | Einrichten und Aktualisieren auf dem Host (root, wiederholbar); `--release <ordner>` spielt nur ein geprüftes Release ein |
| `release-pruefen.sh`, `release_pruefen.py` | Release-Ordner gegen das signierte Manifest prüfen (Signatur, Prüfsummen, Inhalt der Archive) |
| `scanview-server.service` | gehärtete systemd-Unit des Dienstes |
| `scanview-server.env.beispiel` | Vorlage der Einstellungen mit Erklärungen |
| `scanview.caddy` | Caddy-Konfiguration für die Plattform |
| `Caddyfile.lokal`, `docker-compose.caddy.yml` | vollständiges Caddy-Beispiel für einen lokalen Test |
| `caddy-haertung.conf` | systemd-Härtung für Caddy |
| `scanview-backup.{service,timer}` | tägliche Datenbanksicherung |
| `scanview-git-export.{service,timer}` | optionaler Git-Export der Bearbeitungen |
| `paket-bereitstellen.sh` | Projektpaket auf den Host bringen und freischalten |
| `fail2ban/` | Filter und Jail für fehlgeschlagene Passwort-Anmeldungen |
| `test/caddy-pruefen.sh` | Prüfung von Status, Headern und Zugriffsschutz von außen |

## Voraussetzungen

- Debian 12 oder 13 (oder vergleichbar), Python 3.11 bis 3.13 aus dem System (Debian 13 bringt 3.13 mit).
- Caddy, gewöhnlich auf demselben Host als Nutzer `caddy`, mit gültigem TLS-Zertifikat für den
  Namen der Plattform. Bei Fremd-Caddy übernimmt der Betreiber Dateizugriff und Weiterleitung
  zum Dienst selbst (siehe „Aktualisieren“, `SCANVIEW_CADDY=0`). HTTPS ist Pflicht: Passkeys
  funktionieren nur in einem sicheren Kontext.
- Pakete `acl`, `rsync`, `curl`, `sqlite3`, `git`; `uv` in einer bewusst gewählten, geprüften
  Version, systemweit unter `/usr/local/bin/uv` (oder `/usr/bin/uv`) — das Bootstrap-Skript setzt
  den PATH fest auf Debians `secure_path`
  (`/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin`), ein uv nur im
  Heimatverzeichnis wird dort nicht gefunden; für die Installation aus einem Release zusätzlich `python3` (ab 3.11) und
  `ssh-keygen` (`openssh-client`). Das Einrichtungsskript prüft diese Voraussetzungen und
  installiert selbst nichts.

## Einrichten

Die Ersteinrichtung ist derselbe Weg wie ein Update: Vertrauensanker installieren, Release-Ordner
prüfen und `einrichten.sh --release <ordner>` aufrufen (Einzelheiten und die einmalige
Einrichtung je Host im Abschnitt [„Aktualisieren“](#aktualisieren)):

```bash
sudo deploy/platform/einrichten.sh --release <ordner>
```

Nur für einen lokalen Test aus einem ausgecheckten Quelltext-Stand (meldet
`WARNUNG: kein geprüftes Release`):

```bash
cd web && npm ci && npm run build && cd ..
sudo deploy/platform/einrichten.sh "$PWD"
```

Das Skript legt Nutzer, Verzeichnisse, Einstellungen (nur wenn sie fehlen) und die systemd-Units
an, installiert die Python-Abhängigkeiten ausschließlich aus dem Lockfile, startet den Dienst neu
und fragt `/api/gesundheit` ab. Danach:

1. `/etc/scanview/scanview-server.env` anpassen: `SCANVIEW_ORIGIN` (z. B.
   `https://scanview.example.org`) und `SCANVIEW_RP_ID` (Hostname). Die RP-ID **nie nachträglich
   ändern** — alle Passkeys hängen daran. `SCANVIEW_QUELLTEXT_URL` setzt den Link zum Quelltext
   (EUPL-1.2, Art. 5) in der Fußzeile des Portals; wer eine Instanz für andere betreibt, muss den
   Quelltext der laufenden Version anbieten. `SCANVIEW_BARRIEREFREIHEIT_KONTAKT` und
   `SCANVIEW_BARRIEREFREIHEIT_ERKLAERUNG` setzen den Link „Barriere melden“ und die Erklärung
   zur Barrierefreiheit ([`barrierefreiheit.md`](barrierefreiheit.md)); fehlt eine der beiden
   Angaben, schreibt `einrichten.sh` eine Warnung ins Update-Protokoll.
   `SCANVIEW_IMPRESSUM_URL` und `SCANVIEW_DATENSCHUTZ_URL` setzen die Links „Impressum“ und
   „Datenschutz“ in der Fußzeile jeder Portalseite, auch auf der Anmeldeseite. scanview liefert
   keinen Rechtstext; beide Seiten stellt der Betreiber. Erlaubt ist eine `https://`-Adresse ohne
   Zugangsdaten (`https://stelle.example.org/impressum`) oder ein Pfad auf derselben Origin
   (`/datenschutz.html`, nicht `//…`); einen solchen Pfad muss die Instanz selbst ausliefern, etwa
   als statische Datei über Caddy vor dem scanview-Zweig. Nur druckbare ASCII-Zeichen ohne
   Leerzeichen und Backslash, höchstens 2000 Zeichen; ein ungültiger Wert verhindert den Start.
   Die Datenschutzhinweise sollten alle Daten aus der Übersicht in der
   [Sicherheitsarchitektur](sicherheitsarchitektur.md#verarbeitete-daten-und-zweck) nennen, auch
   die im Browser gespeicherten: lokale Merkpunkte und den lokalen Befundentwurf (IndexedDB, je
   Konto und Projekt). Fehlt einer der beiden Links, fehlt er in der Fußzeile; der Dienst warnt beim
   Start, und `einrichten.sh` schreibt `warnung=impressum-datenschutz-fehlen` ins
   Update-Protokoll. Ein Abbruch ist das nicht.
2. `journalctl -u scanview-server -b` prüfen.
3. Caddy einbinden (nächster Abschnitt), dann das erste Admin-Konto einladen (Abschnitt
   „Konten“).

Für Kommandozeilenbefehle braucht der Dienst seine Umgebung und muss als `scanview` laufen:

```bash
sv() { sudo -u scanview bash -c 'set -a; . /etc/scanview/scanview-server.env; set +a; exec /opt/scanview/server/.venv/bin/scanview-server "$@"' _ "$@"; }
```

Für eine benannte Instanz einen eigenen Helfer verwenden. `sv-beispiel` lädt ausschließlich
deren Umgebung und startet deren Python-Umgebung; die bisherigen `sv`-Beispiele gelten weiter
für die Standardinstanz:

```bash
sv-beispiel() { sudo -u scanview-beispiel bash -c 'set -a; . /etc/scanview-beispiel/scanview-server.env; set +a; exec /opt/scanview-beispiel/server/.venv/bin/scanview-server "$@"' _ "$@"; }
```

### Caddy einbinden

`scanview.caddy` nach `/etc/caddy/scanview.caddy` kopieren und im Site-Block einbinden,
Beispiel für eine Wildcard-Domain:

```caddy
*.example.org {
	@scanview host scanview.example.org
	handle @scanview {
		import /etc/caddy/scanview.caddy
	}
	handle {
		abort
	}
}
```

Umgebung für Caddy: `SCANVIEW_WEB=/opt/scanview/web`, `SCANVIEW_DATA=/srv/scanview/data`
(`SCANVIEW_UPSTREAM` ist standardmäßig `127.0.0.1:8803`). `Caddyfile.lokal` zeigt einen
vollständigen Block mit allen Headern. Danach mit der Unit-Umgebung prüfen:
`sudo python3 -I deploy/platform/caddy_umgebung.py /etc/caddy/Caddyfile`, bei Erfolg
`sudo systemctl reload caddy`. Die Ersteinrichtung bleibt bewusst manuell; spätere Updates
übernehmen das Snippet automatisch (Abschnitt „Aktualisieren“, Schritt 4).

Prüfen von außen (Cookie eines Testkontos mit Recht auf `PROJEKT`, ohne Recht auf `FREMD`):

```bash
PROJEKT=<sichtbares-projekt> FREMD=<nicht-sichtbares-projekt> \
  deploy/platform/test/caddy-pruefen.sh https://scanview.example.org '__Host-scanview=<wert>'
```

Alle Punkte müssen `OK` melden. Optional prüft `ABMELDEN_COOKIE=<Sitzung eines zweiten
Testkontos>`, dass Abmelden den Browser-Cache leert (`Clear-Site-Data`); diese Sitzung endet dabei.

## Weitere Instanz auf demselben Host

`einrichten.sh --instanz beispiel --port 8811 --release <release-ordner>` richtet eine getrennte
Instanz ein oder aktualisiert sie. Ohne Instanzangabe bleibt die Standardinstanz auf Port 8803
mit ihren bisherigen Dateien und Konten unverändert. Benannte Instanzen brauchen einen freien
Port von 1024 bis 65535 außer 8803; zulässig sind Namen nach `^[a-z][a-z0-9-]{1,19}$`, außer
`scanview` und Namen mit dem Ende `-deploy`.

Die Einrichtung verwendet `/opt/scanview-beispiel`, `/srv/scanview-beispiel` und
`/etc/scanview-beispiel`; Log, Sicherungen und Installstatus liegen unter
`/var/log/scanview-beispiel`, `/var/backups/scanview-beispiel` und
`/var/lib/scanview-install-beispiel`. Der Dienst heißt `scanview-beispiel-server`, die Sicherung
`scanview-beispiel-backup.{service,timer}`. Es werden keine Git-Export-Units angelegt.
Update-Erkennung, Datenbank, Sicherungen und `updates.log` betreffen nur diese Instanz.
Portkollisionen und Symlinks oder aufgelöste Pfade in fremde Instanzen führen vor jeder
Änderung zum Abbruch. Vorher je Instanz eine geprüfte reguläre Kopie von `allowed_signers`
installieren; fremde Vertrauensdateien werden nie still als Ersatz verwendet.

Der Betreiber setzt DNS und einen eigenen Host-Zweig im bestehenden Caddy-Wildcard-Block:

```caddyfile
@scanview_beispiel host beispiel.example.org
handle @scanview_beispiel {
    import /etc/caddy/scanview-beispiel.caddy
}
```

`python3 deploy/platform/instanz_rendern.py --instanz beispiel --port 8811 --render-root
<vorlagen-ziel>` erzeugt die Vorlagen mit dem eigenen Port und den eigenen Pfaden. Das Caddy-Snippet
sowie `fail2ban/filter.d/scanview-beispiel.conf` und `fail2ban/jail.d/scanview-beispiel.local`
aus diesem Ziel nach `/etc/` installieren (vollständige Befehle im
[Plattform-Runbook](../../deploy/platform/README.md#weitere-instanz-auf-demselben-host)).
Beim Rendern lautet der relative fail2ban-Pfad `etc/fail2ban/…`. Caddy vor dem Reload validieren;
fail2ban neu laden und das Jail `scanview-beispiel` prüfen. Bei der Ersteinrichtung werden die
Dateien von Hand installiert; spätere Updates übernehmen
das Caddy-Snippet automatisch. Die fail2ban-Dateien bleiben Betreibersache. Das benannte Caddy-Snippet verwendet
feste Ziele, unabhängig von globalen `SCANVIEW_*`-Variablen im Caddy-Dienst.

Eigene Origin und RP-ID sowie Barrierefreiheitsangaben, Impressum und Datenschutz in
`/etc/scanview-beispiel/scanview-server.env` setzen und den eigenen Dienst neu starten.
Für CLI-Aufrufe den oben gezeigten Helfer `sv-beispiel` verwenden; er lädt die eigene Umgebung
und startet `/opt/scanview-beispiel/server/.venv/bin/scanview-server` als `scanview-beispiel`.

```bash
deploy/platform/paket-bereitstellen.sh --instanz beispiel <quellordner> <ssh-host>
sv-beispiel nutzer
sudo systemctl start scanview-beispiel-backup.service
```

Das eigene Deploy-Konto gehört ausschließlich zur Gruppe `scanview-beispiel-deploy`, nie zu
Dienstgruppen oder Deploy-Gruppen anderer Instanzen. Seine sudoers-Regel erlaubt nur
`/usr/local/sbin/scanview-beispiel-paket-freischalten`. Eingang, Datenwurzel und Reload-Unit sind
in diesem Skript fest eingebaut; es akzeptiert keine fremden Pfade oder Instanzschalter.
Bootstrap und Upload brauchen die begleitende `instanz_rendern.py`; das geprüfte Bootstrap
benötigt außerdem `release_pruefen.py`. Vor Go-live die vollständige Anmeldung einschließlich
Passkey, Einladungen, Upload/Freischaltung, Viewer, Export, Backup, sudo-Rechtegrenze und DAST
an der zweiten Instanz prüfen. Rootlose Hashlisten prüfen die Isolation, ersetzen diese Probe
auf dem Host aber nicht.

## Härtung

Zusätzlich zur gehärteten Unit des Dienstes (ohne Netz nach außen, nur Schreibrecht auf den
Zustand, Systemaufruf-Filter, keine Capabilities) werden für Caddy empfohlen:

1. **Header auch auf Fehlerantworten:** `handle_errors` mit denselben Sicherheits-Headern wie der
   Site-Block und ohne `Server`/`Via` (Wortlaut in `Caddyfile.lokal`). Sonst fehlen HSTS, CSP und
   `nosniff` auf 404/413/502.
2. **`-Server` und `-Via`** im äußeren `header`-Block; die strenge CSP des Site-Blocks mit `?`
   setzen, damit der Viewer seine eigene CSP behält.
3. **Port 80 ohne Banner:** eigener Block `http://*.example.org { header -Server; redir
   https://{host}{uri} 308 }`.
4. **Admin-Schnittstelle von Caddy auf einen Unix-Socket:** globale Option
   `admin unix//run/caddy/admin.sock|0600`. Beim ersten Umstellen `systemctl restart caddy`.
5. **systemd-Härtung für Caddy:** `caddy-haertung.conf` nach
   `/etc/systemd/system/caddy.service.d/haertung.conf`, `systemctl daemon-reload && systemctl
   restart caddy`, danach das Journal von Caddy auf Schreibfehler prüfen (bei weiteren Sites unter
   derselben Caddy-Instanz ggf. `ReadWritePaths` ergänzen).
6. **IP-Adressen im Zugriffslog kürzen:** im `log`-Block `request>remote_ip` und
   `request>client_ip` mit `ip_mask { ipv4 24  ipv6 48 }`.
7. **Automatische Sicherheitsupdates des Betriebssystems** (z. B. `unattended-upgrades`)
   einschalten.

### Anmeldeschutz

| Ebene | Wirkung | Einstellung |
|---|---|---|
| Sperre je Konto | 5 Fehlversuche → 15 min gesperrt (Passwort-Anmeldung dieses Kontos) | fest |
| Globale Bremse | mehr als N Fehlversuche je Minute über alle Konten → jede Passwort-Anmeldung 429 bis zur nächsten Minute | `SCANVIEW_ANMELDE_FEHLER_PRO_MINUTE` (Standard 30) |
| fail2ban | 10 Fehlversuche einer IP in 10 min → IP 1 h gesperrt | `fail2ban/scanview.local` |

Passkey-Anmeldungen und bestehende Sitzungen sind von Sperre und Bremse nicht betroffen.

```bash
sudo install -m 0644 deploy/platform/fail2ban/scanview.conf /etc/fail2ban/filter.d/scanview.conf
sudo install -m 0644 deploy/platform/fail2ban/scanview.local /etc/fail2ban/jail.d/scanview.local
sudo systemctl reload fail2ban
sudo fail2ban-client status scanview
```

Voraussetzung: Caddy reicht die Client-Adresse per `X-Forwarded-For` durch; der Dienst vertraut
dem Header nur von `127.0.0.1`.

## Aktualisieren

Updates werden als signierte Release-Artefakte ausgeliefert und mit
`einrichten.sh --release <ordner>` eingespielt. Der Aufruf mit einem Quelltext-Stand
(`einrichten.sh <pfad>`) bleibt für lokale Tests erhalten, meldet aber
`WARNUNG: kein geprüftes Release` und vermerkt das im Update-Protokoll.

**Einmalige Einrichtung je Host (Bootstrap).** Zwei Dinge liegen danach dauerhaft auf dem Host
und stammen nie aus einem ungeprüften Release: der Vertrauensanker und eine geprüfte Kopie der
Prüfskripte.

1. **Vertrauensanker:** Das Skript prüft Signaturen ausschließlich gegen
   `/etc/scanview/allowed_signers` — nie gegen eine Datei aus dem Release, sonst könnte ein
   Release seinen eigenen Schlüssel mitbringen. Die Datei stammt aus `nachweise/allowed_signers`
   des Quelltexts (siehe [`release.md`](release.md)); den Fingerabdruck vor der Installation über
   einen zweiten Weg abgleichen:

   ```bash
   awk '!/^#/ {print $3" "$4}' allowed_signers | ssh-keygen -lf -
   sudo install -d -m 0755 /etc/scanview
   sudo install -o root -g root -m 0644 allowed_signers /etc/scanview/allowed_signers
   ```

   Ein Schlüsselwechsel wird als neue Zeile angehängt und auf jedem Host von Hand nachgetragen.
2. **Bootstrap-Skript anlegen — aus dieser Anleitung, nie aus dem Release.** Die Schritte laufen
   nicht als lose Befehle in einer interaktiven root-Shell (dort liefe nach einer gescheiterten
   Prüfung der nächste Befehl trotzdem), sondern als Skript mit `set -euo pipefail`: jede Prüfung
   muss gelingen, bevor irgendetwas aus dem Release entpackt oder ausgeführt wird. Den folgenden
   Block als `/root/scanview-bootstrap.sh` speichern (root, 0700):

   ```bash
   #!/bin/bash
   # scanview-bootstrap.sh <upload-ordner> <X.Y.Z> — erste Einrichtung je Host, als root.
   set -euo pipefail
   export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin   # secure_path, nie der PATH der Shell
   umask 077
   [[ $# -eq 2 ]] || { echo "Aufruf: $0 <upload-ordner> <X.Y.Z>" >&2; exit 2; }
   UPLOAD=$1
   V=$2
   [[ $V =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || { echo "Version X.Y.Z erwartet" >&2; exit 2; }
   ANKER=/etc/scanview/allowed_signers   # Vertrauensanker: fest, nie aus der Umgebung
   WURZEL=/root
   K=$WURZEL/scanview-release/$V   # root-eigene Kopie des Release-Ordners
   S=$WURZEL/scanview-deploy/$V    # geprüfte Kopie der Prüfskripte
   [[ -f $ANKER && ! -L $ANKER ]] || { echo "Vertrauensanker $ANKER fehlt" >&2; exit 1; }
   [[ ! -e $K && ! -e $S ]] || { echo "$K oder $S existiert schon" >&2; exit 1; }
   install -d -m 0700 "$WURZEL/scanview-release" "$WURZEL/scanview-deploy"
   # 1. Root-eigene Kopie: der Upload-Ordner kann sich sonst zwischen Prüfen und Verwenden
   #    ändern. Nur reguläre Dateien und Ordner (Links werden nicht aufgelöst).
   cp -R --no-preserve=all -- "$UPLOAD" "$K"
   [[ -z $(find "$K" ! -type f ! -type d) ]] || { echo "unzulässiger Eintrag" >&2; exit 1; }
   cd "$K"
   # 2. Signaturen über genau die Bytes dieser Kopie (Manifest und Abschlussnachweis).
   /usr/bin/ssh-keygen -Y verify -f "$ANKER" -I release@scanview -n scanview-release \
     -s manifest.json.sig <manifest.json
   /usr/bin/ssh-keygen -Y verify -f "$ANKER" -I release@scanview -n scanview-abschluss \
     -s abschluss.json.sig <abschluss.json
   # 3. Inhalt: Version, kein Trockenlauf, Abschluss gehört zum Manifest, Prüfsummen der
   #    ausgelieferten Archive (Menge je Manifest-Schema: bis /2 drei, ab /3 mit import).
   /usr/bin/python3 -I - "$V" <<'PY'
   import hashlib, json, sys
   def pruefe(ok, was):
       if not ok:
           sys.exit(f"Abbruch: {was}")
   v = sys.argv[1]
   roh = open("manifest.json", "rb").read()
   m = json.loads(roh)
   a = json.loads(open("abschluss.json", "rb").read())
   pruefe(m["version"] == v and m["trockenlauf"] is False, "Version oder Trockenlauf")
   pruefe(a["version"] == v and a["manifest_sha256"] == hashlib.sha256(roh).hexdigest(),
          "Abschluss gehört nicht zu diesem Manifest")
   soll = {"scanview-release-manifest/1": ["mcp", "server", "web"],
           "scanview-release-manifest/2": ["mcp", "server", "web"],
           "scanview-release-manifest/3": ["import", "mcp", "server", "web"],
           "scanview-release-manifest/4": ["import", "mcp", "server", "web"]}.get(m["schema"])
   pruefe(soll is not None, "Schema unbekannt (neueres Bootstrap-Skript aus der Anleitung nehmen)")
   geliefert = [x for x in m["artefakte"] if x["ausgeliefert"] is True]
   pruefe(sorted(x["name"] for x in geliefert) == soll, "Artefakte")
   for x in geliefert:
       pruefe("/" not in x["datei"], x["datei"])
       ist = hashlib.sha256(open("artefakte/" + x["datei"], "rb").read()).hexdigest()
       pruefe(ist == x["sha256"], "Prüfsumme " + x["datei"])
   print(f"Release {v}: Signaturen und Prüfsummen gültig")
   PY
   # 4. Erst jetzt: Prüfskripte aus dem geprüften Server-Archiv entpacken und mit dieser
   #    Kopie einrichten (einrichten.sh prüft alles noch einmal vollständig).
   install -d -m 0700 "$S"
   tar -xzf "artefakte/scanview-server-$V.tar.gz" -C "$S" --no-same-owner \
     --no-same-permissions deploy/platform
   exec "$S/deploy/platform/einrichten.sh" --release "$K"
   ```

3. **Ausführen:** `sudo bash /root/scanview-bootstrap.sh <upload-ordner> X.Y.Z`. Jede Abweichung
   (Signatur, Abschluss, Prüfsumme, Trockenlauf, unzulässiger Eintrag) beendet das Skript mit
   Fehler, bevor etwas entpackt wird. Danach liegen die geprüfte Release-Kopie unter
   `/root/scanview-release/X.Y.Z` und die geprüfte Skriptkopie unter
   `/root/scanview-deploy/X.Y.Z`.
4. **Skriptkopie behalten:** Diese Kopie (oder die eines später geprüften Releases) ruft künftig
   `release-pruefen.sh` bzw. `einrichten.sh --release` auf.
5. **Folgende Updates** laufen genauso über eine root-eigene Kopie des Release-Ordners (Skript, Teil 1)
   und mit der geprüften Skriptkopie oder der aus dem zuletzt geprüften Release — nie mit dem
   `einrichten.sh` eines noch ungeprüften Releases. Die geprüften Release-Ordner unter
   `/root/scanview-release/` bis zur Abnahme des Nachfolgers aufbewahren: sie sind der Weg
   zurück (siehe unten).
6. **Neues Manifest-Schema:** Ein Release kann ein neueres Manifest-Schema tragen, als die
   vorhandene geprüfte Skriptkopie kennt (Beispiel: 0.2.0 mit `scanview-release-manifest/2`,
   Skriptkopie aus 0.1.0 kennt nur `/1`). Dann lehnt die alte Kopie es ab
   (`NACHWEIS-FEHLER manifest: unbekanntes Schema …`) — gewollt, nichts wird verändert. Ein
   solches Release wird wie beim ersten Mal über das Bootstrap-Skript eingespielt (Schritt 3):
   es prüft Signaturen und Prüfsummen selbst, entpackt erst danach die Prüfskripte des neuen
   Releases und richtet mit ihnen ein. Nie ein Prüfskript aus dem noch ungeprüften Release direkt
   aufrufen. Ändert ein Schema die Menge der ausgelieferten Archive (`/3`: dazu import), muss
   vorher das Bootstrap-Skript selbst aus der aktuellen Fassung dieser Anleitung erneuert werden
   (Schritt 2) — ein älteres bricht mit `Abbruch: Artefakte` bzw. `Abbruch: Schema unbekannt` ab,
   ohne etwas zu verändern. `/4` (Upgrade-Prüfung im Release-Lauf) kennt die geprüfte Skriptkopie
   ab 0.12.6: wer 0.12.6 oder später eingespielt hat, braucht für das erste `/4`-Release weder
   Bootstrap noch eine neue Skriptkopie; sonst gilt der Bootstrap-Weg oben.

**Release-Ordner** — genau diese Einträge, jede weitere oder fehlende Datei bricht ab. Auf der
Release-Workstation stellt `scanview-nachweise deploy-ordner --version X.Y.Z --ziel <ordner>` ihn
aus dem Nachweis-Archiv zusammen:

```
<ordner>/manifest.json
<ordner>/manifest.json.sig
<ordner>/abschluss.json
<ordner>/abschluss.json.sig
<ordner>/artefakte/scanview-web-X.Y.Z.tar.gz
<ordner>/artefakte/scanview-server-X.Y.Z.tar.gz
<ordner>/artefakte/scanview-mcp-X.Y.Z.tar.gz
<ordner>/artefakte/scanview-import-X.Y.Z.tar.gz   (ab Manifest-Schema /3)
```

Der MCP-Server wird mitgeprüft, aber nicht auf dem Host installiert (er läuft beim Nutzer). Das
Import-Archiv (ab Schema /3) wird entpackt: `einrichten.sh` baut daraus die Import-Umgebung des
Jobläufers (nur mit `SCANVIEW_JOBLAEUFER=1`).

**Ablauf:**

1. Hochgeladenen Ordner als root in einen nur für root zugänglichen Ordner kopieren (wie im
   Bootstrap-Skript, Teil 1); `<ordner>` ist im Folgenden immer diese Kopie.
2. Nur prüfen (verändert nichts):
   `<geprüfte Kopie>/deploy/platform/release-pruefen.sh <ordner> /etc/scanview/allowed_signers`
   → Exit 0 oder `NACHWEIS-FEHLER <regel>: …`.
3. `sudo <geprüfte Kopie>/deploy/platform/einrichten.sh --release <ordner>`:
   - prüft die Signatur über genau die gelesenen Manifest-Bytes, den signierten
     Abschlussnachweis (nur vorhanden, wenn Archivierung und Tag des Releases gelungen sind;
     Namensraum `scanview-abschluss`, gehört zu genau diesem Manifest), das Manifest (vollständig: Exportcommit, SBOMs der ausgelieferten Artefakte, Berichte,
     Werkzeuge, Datenbankstand und jede Pflichtprüfung „bestanden“; kein
     Probe-Manifest mit `"trockenlauf": true`, ausgeliefert genau die Menge des Schemas: bis /2
     web, server, mcp, ab /3 dazu import), SHA-256 und
     SHA-512 jedes Archivs und dessen Inhalt (nur Dateien und Ordner unter den erwarteten Pfaden,
     keine absoluten Pfade, kein `..`, keine Links oder Gerätedateien);
   - entpackt aus den geprüften Kopien in ein temporäres Verzeichnis — **bei jeder Abweichung
     bricht es ab, bevor etwas verändert wird**;
   - bricht ab, bevor etwas verändert wird, wenn Reste einer Installation da sind
     (`/srv/scanview/state`, `/etc/scanview/scanview-server.env`, `/opt/scanview/server`,
     `/var/lib/scanview-install`), die
     Datenbank aber fehlt (fehlender Mount, verlorener Bestand gilt nie als Ersteinrichtung),
     oder wenn das Update-Protokoll nicht schreibbar ist;
   - sichert die Datenbank (`.backup` nach `/var/backups/scanview/update-sicherungen/`, nur für
     root lesbar und außerhalb des Dienstverzeichnisses; übernommen wird eine neue, root-eigene
     Kopie, die ein offen gehaltener Schreibzugriff des Dienstes nicht erreicht, und genau diese
     prüft `PRAGMA integrity_check` als `nobody` im Arbeitsspeicher — dafür etwa das Dreifache der
     Datenbankgröße an freiem Arbeitsspeicher einplanen; eine fehlerhafte Sicherung bleibt nur als
     `*.ungueltig` liegen) — Pflichtschritt, ohne gültige Sicherung kein Update;
   - führt die übrigen Schritte wie beim Einrichten aus und fragt `/api/gesundheit` ab;
   - schreibt je Lauf eine Zeile nach `/var/log/scanview/updates.log` (root, 0640):
     `<zeit> <version> <manifest-sha256> <quellcommit> sicherung=<pfad> artefakte=<name:sha256,…> ergebnis=ok|abgebrochen`;
     ein abgelehntes Release ebenfalls, mit `sicherung=- artefakte=- ergebnis=abgelehnt grund=<regel>`
     (Version und Quellcommit nur, wenn die Signatur schon gültig war, sonst `-`). Scheitert
     diese Zeile, endet der Lauf mit Fehler, auch wenn alles andere gelungen ist. Fehlen Kontakt
     oder Erklärung der Barrierefreiheit, hängt die ok-Zeile `warnung=barrierefreiheit-angaben-fehlen`
     an, fehlt der Link zu Impressum oder Datenschutzhinweisen, `warnung=impressum-datenschutz-fehlen`
     (je fehlender Angabe eine Kennung, also auch beide hintereinander;
     `warnung=barrierefreiheit-nicht-pruefbar` allein, wenn `/api/barrierefreiheit` nicht lesbar
     antwortet) — ein Hinweis, kein Abbruch.
4. **Caddy übernimmt das Update (Skriptkopie ab 0.14.0).** Entscheidend ist die ausgeführte,
   bereits geprüfte Skriptkopie; für ältere Kopien siehe
   [„Update von Versionen vor 0.14.0“](#update-von-versionen-vor-0140).
   Bei einer aktiven lokalen `caddy.service` rendert
   `einrichten.sh` die Instanzvorlage in eine Arbeitsdatei und vergleicht sie mit
   `/etc/caddy/scanview.caddy` (benannt: `/etc/caddy/scanview-<name>.caddy`). Gleicher Inhalt:
   erneute Validierung, kein Reload. Fehlt bei unverändertem Snippet die Standard-Hauptdatei
   `/etc/caddy/Caddyfile`, wird dies ausdrücklich als nicht prüfbar protokolliert; das Update
   läuft weiter. Bei geändertem Snippet verhindert eine fehlende Hauptdatei die Übernahme.
   Wer eine andere Hauptdatei verwendet, setzt `SCANVIEW_CADDY=0` und verwaltet Caddy selbst. Bei Änderungen sichert es die alte Datei
   neben der DB-Sicherung als `<sicherung>.db.caddy` (root:root 0600 im Ordner 0700), installiert
   die neue Datei atomar und validiert **`/etc/caddy/Caddyfile` einschließlich aller Imports**.
   Die Prüfung liest `Environment=` über `systemctl show caddy -p Environment --value` und die
   `EnvironmentFile=`-Dateien der Unit (Dateiwerte haben Vorrang, `UnsetEnvironment=` wird
   berücksichtigt). Keine Shell-Auswertung und keine Ausgabe der Umgebungswerte. Änderungen
   an der Unit vorher mit `systemctl daemon-reload` einlesen lassen.

   Die Übernahme erfolgt **nach** Codekopie, Python-Umgebung, Dienstneustart und erfolgreicher
   Gesundheitsprüfung in Schritt 9. Ein zuvor ausgefallener Dienst blockiert dadurch kein
   Folge-Update. Abbrüche in Schritt 1–9 lassen das Snippet unverändert. Nur nach erfolgreicher
   Caddy-Validierung folgt `systemctl reload caddy`, danach eine weitere lokale Backend-Probe.
   Scheitert Validierung, Reload oder diese Probe, stellt das Skript die alte Datei samt Modus
   und Eigentümer wieder her, validiert erneut und lädt Caddy erneut. Ein gescheiterter Rückweg
   wird ausdrücklich gemeldet; dann Sicherung und Dienstzustand prüfen. Code und DB können
   bereits verändert sein: dafür gilt der manuelle Rückweg unter
   [„Zurück zur vorigen Version“](#zurück-zur-vorigen-version).
   Fehlte die Datei vorher, dokumentiert `<sicherung>.db.caddy-fehlte` dies, und der Rückweg
   entfernt nur die gerade installierte Datei. Auch Fehler beim Abschlussprotokoll nehmen die
   Caddy-Änderung zurück. Das hostweite Schloss liegt in `/run/scanview` (root, 0700).

   Validierungs- und Reload-Diagnosen sowie unveränderte/übersprungene Dateien stehen maskiert
   als `# caddy <zeit> …` in `/var/log/scanview/updates.log`; Fehler zusätzlich auf stderr.
   Von curl wird nur der HTTP-Status protokolliert, kein Antwortkörper. Der Nachweisleser trennt
   ausschließlich an LF. „Backend gesund; Routen prüft caddy-pruefen.sh“ bedeutet: Die lokale
   Probe prüft den Dienst, keine HTTPS-Header oder Caddy-Routen. Schritt 5 bleibt nötig.

   **Eigener Caddy im Container, auf einem anderen Host oder bewusst manuell verwaltet:**
   `sudo env SCANVIEW_CADDY=0 <geprüfte Kopie>/deploy/platform/einrichten.sh --release <release>`
   (benannt zusätzlich `--instanz <name> --port <port>`). Ohne aktive lokale Caddy-Unit greift
   derselbe Hinweisweg automatisch. Das Skript zeigt den Diff, verändert Caddy aber nicht.
   Die Vorlage aus dem geprüften Release dann am tatsächlichen Caddy-Host übernehmen; für
   benannte Instanzen vorher mit `instanz_rendern.py --instanz <name> --port <port>
   --render-root <vorlagen-ziel>` rendern. Alte Datei sichern, neue installieren, die Hauptdatei
   mit der Umgebung des dortigen Caddy validieren und erst dann neu laden. Bei Fehler die alte
   Datei wiederherstellen, erneut validieren und neu laden. Bei lokaler systemd-Verwaltung
   kann dieselbe Prüfung separat aufgerufen werden:

   ```bash
   sudo python3 -I <geprüfte Kopie>/deploy/platform/caddy_umgebung.py /etc/caddy/Caddyfile
   ```

   **Ersteinrichtung:** Snippet, Hostname/TLS und die `import`-Zeile in der Hauptdatei bleiben
   einmalige Betreiberschritte. Das Skript kennt weder den gewünschten Site-Block noch die
   Zertifikatsverwaltung und ändert deshalb keine Haupt-Caddyfile. Es zeigt die benötigte
   Vorlage an. Spätere Updates übernehmen das Snippet einschließlich `/plan` und der
   Uploadgrenzen selbst. Eigene Anpassungen am Snippet werden dabei ersetzt; wer sie behalten
   muss, verwendet `SCANVIEW_CADDY=0` und führt den angezeigten Diff selbst zusammen.
5. `/api/gesundheit`, Journal und `deploy/platform/test/caddy-pruefen.sh` prüfen (aus einem
   Quell-Checkout starten — das Prüfskript ist nicht Teil des Server-Archivs); Hinweise im
   [`CHANGELOG.md`](../../CHANGELOG.md) der Version beachten. Die Update-Sicherungen werden nicht
   automatisch rotiert — nach erfolgreicher Abnahme von Hand aufräumen.

### Update von Versionen vor 0.14.0

Updates laufen mit der **vorhandenen geprüften Skriptkopie**. Eine Kopie aus 0.13.x erhält
nicht während ihres Laufs die Caddy-Automatik von 0.14.0. Auch wenn sie bereits 0.14.0 installiert,
muss der Betreiber das neue Snippet für dieses Übergangsupdate von Hand übernehmen. Dies gilt
für die Dokument-Uploadgrenze und `/plan` ebenso wie für die übrigen Routen.

Die neue Skriptkopie zuerst wie unter „Erstes geprüftes Release“ aus einem vollständig
geprüften Release gewinnen (Signaturen, Prüfsummen und Archivinhalte); nie die ungeprüfte Kopie
starten. Die alte Kopie darf das Update weiterhin ausführen. Erst nach Neustart und gesunder
neuer Anwendung folgt die manuelle Caddy-Übernahme. Für spätere Updates die **neue geprüfte
Skriptkopie ab 0.14.0** aufrufen und behalten.

Beispiel für die Standardinstanz in einer root-Shell (`NEU` ist die bereits geprüfte neue Kopie):

```bash
set -e
NEU=/root/scanview-deploy/0.14.0
ZIEL=/etc/caddy/scanview.caddy
SICHERUNG=$(mktemp /root/scanview-caddy-vor-0.14.0.XXXXXXXX)
cp --preserve=mode,ownership -- "$ZIEL" "$SICHERUNG"
install -o root -g root -m 0644 "$NEU/deploy/platform/scanview.caddy" "$ZIEL"
systemctl daemon-reload
if python3 -I "$NEU/deploy/platform/caddy_umgebung.py" /etc/caddy/Caddyfile && systemctl reload caddy; then
    echo "Caddy übernommen; Routen jetzt mit caddy-pruefen.sh abnehmen."
else
    cp --preserve=mode,ownership -- "$SICHERUNG" "$ZIEL"
    python3 -I "$NEU/deploy/platform/caddy_umgebung.py" /etc/caddy/Caddyfile && systemctl reload caddy
    echo "Übernahme gescheitert; Rückweg und Caddy-Dienst prüfen." >&2
    exit 1
fi
```

Die Sicherung liegt unter `/root` und bleibt bis zur Abnahme erhalten. Die Validierung verwendet
`Environment=` und `EnvironmentFile=` der Caddy-Unit; keine Umgebungsdatei mit `source` laden.
Für benannte Instanzen zuerst mit der neuen geprüften Kopie `instanz_rendern.py --instanz <name>
--port <port> --render-root <vorlagen-ziel>` rendern und oben Quelle und `ZIEL` auf
`scanview-<name>.caddy` anpassen. Bei Fremd-Caddy Sicherung, Installation, Validierung mit dessen
Dienstumgebung und Reload auf dem tatsächlichen Caddy-Host ausführen. Eine neue Skriptkopie mit
`SCANVIEW_CADDY=0` zeigt dafür den Diff. Die Routenabnahme bleibt `caddy-pruefen.sh` (für Dokumente
zusätzlich `DOKUMENT_LEITUNG=1`).

**Zurück zur vorigen Version.** Steht im Update-Protokoll `ergebnis=abgebrochen` und kam der Lauf
über den Schritt „Code kopieren“ hinaus (Ausgabe `== 3.`), ist der Host teilweise aktualisiert.
Dann die vorige Version auf demselben geprüften Weg wieder einspielen:

1. `systemctl stop scanview-server`.
2. Datenbank aus der Sicherung wiederherstellen, deren Pfad in derselben Protokollzeile steht
   (`sicherung=…`) — wie im Abschnitt [„Sicherung“](#sicherung) beschrieben (aktuelle
   `scanview.db` samt `-wal`/`-shm` beiseitelegen, Sicherung als `scanview.db`, Eigentümer
   `scanview`, 0600). Nötig, weil Migrationen nur vorwärts laufen und der Dienst der neuen
   Version sie beim Start schon ausgeführt haben kann.
3. `einrichten.sh --release` mit dem aufbewahrten, root-eigenen Ordner der vorigen Version
   (`/root/scanview-release/<vorige>`) und der dazugehörigen geprüften Skriptkopie aufrufen. Es
   prüft erneut Signatur und Prüfsummen und schreibt eine eigene Protokollzeile.

Schritt 2 probt jeder Release-Lauf am jüngsten Ausgangsstand (Stufe `upgrade`, Rückweg-Probe):
Sicherung einspielen, alter Server startet darauf, Konten, Projekte und Messungen sind wie vor
dem Update.

**Abgebrochene Ersteinrichtung.** Vor der ersten Änderung an einem leeren Host legt
`einrichten.sh` den root-eigenen Marker `/etc/scanview/.ersteinrichtung-laeuft` an und entfernt
ihn erst nach erfolgreichem Lauf. Bricht die Ersteinrichtung ab, **bevor der Dienst zum ersten
Mal gestartet wurde** (etwa `uv sync` ohne Netz), setzt derselbe Aufruf sie beim nächsten Mal
einfach fort. Unmittelbar vor dem ersten Dienststart legt `einrichten.sh` den root-eigenen
Installationsstatus `/var/lib/scanview-install/installiert` an, der nie entfernt wird: ab dann
kann es eine Datenbank geben, und ein Host mit diesem Status gilt nie wieder als Ersteinrichtung
(fehlt die Datenbank, folgt der Abbruch unten); das
Update-Protokoll vermerkt `ersteinrichtung=fortgesetzt`. Nichts ist von Hand zu löschen, eine
schon angepasste `/etc/scanview/scanview-server.env` bleibt erhalten.

**Installation ohne Datenbank.** Liegen Reste einer Installation vor (`/srv/scanview/state`,
`/etc/scanview/scanview-server.env`, `/opt/scanview/server` oder
`/var/lib/scanview-install`), fehlt aber
`/srv/scanview/state/scanview.db` und ist es keine vor dem ersten Dienststart abgebrochene
Ersteinrichtung, bricht `einrichten.sh` ab, bevor
etwas verändert wird, und schreibt `ergebnis=abgebrochen grund=db-fehlt` ins Update-Protokoll.
Das ist nie eine Ersteinrichtung: meist fehlt ein Mount oder der Datenbestand ging verloren.
Zuerst den Mount bzw. die Platte prüfen, sonst die Datenbank aus einer Sicherung zurückholen
(Abschnitt [„Sicherung“](#sicherung), Update-Sicherungen unter
`/var/backups/scanview/update-sicherungen/`). Nur wenn der Host wirklich neu aufgesetzt werden
soll: alle oben genannten Reste bewusst entfernen (vorher die env-Datei sichern); die
Fehlermeldung von `einrichten.sh` zählt dieselben Pfade auf.

Datenbankmigrationen laufen beim Dienststart automatisch und nur vorwärts. Die installierte
Version zeigt `GET /api/v1/version` (angemeldet). Fristen und Supportzeitraum:
[`support-und-patches.md`](support-und-patches.md).

## Projektpakete bereitstellen

`deploy/platform/paket-bereitstellen.sh <paketordner> <ssh-ziel>` überträgt ein Paket in einen
Eingangsordner auf dem Host, prüft es dort und schaltet es frei.

- **Rechte auf dem Host:** Der Deploy-Nutzer braucht keine root-Shell. Er ist Mitglied der Gruppe
  `scanview-deploy` (von `einrichten.sh` angelegt; Mitglied von Hand:
  `sudo usermod -aG scanview-deploy <deploy-nutzer>`; er darf weder root noch Mitglied der Gruppe
  `scanview` sein, sonst verweigern Freischalt-Skript und `einrichten.sh`), lädt ohne sudo nach
  `/srv/scanview/eingang/<projekt>/` und darf per sudo nur das root-eigene Freischalt-Skript
  `/usr/local/sbin/scanview-paket-freischalten` starten. Die Regel
  `/etc/sudoers.d/scanview-deploy` installiert `einrichten.sh` nach `visudo -cf`.
- **Ältere Installationen:** Eine frühere, breite sudo-Regel für den Deploy-Nutzer (`bash`,
  `rsync`, `test`, `du`, `true`) machte ihn faktisch zu root. Sie ist von Hand zu entfernen
  (`sudo visudo -c`, danach `sudo -l -U <deploy-nutzer>` zeigt nur noch das Freischalt-Skript).
- Das Freischalt-Skript nimmt den Upload zuerst weg (für den Deploy-Nutzer unerreichbar), sperrt
  ihn und prüft erst dann: nur reguläre Dateien und Ordner, keine Hardlinks, keine ACLs oder
  anderen erweiterten Attribute, alles vom Deploy-Nutzer hochgeladen. Dann kopiert es den Inhalt
  in neue, nur root zugängliche Dateien (ein vorher geöffneter Schreibzugriff des Hochladenden
  erreicht die Kopie nicht; die Upload-Dateien werden gelöscht) und prüft nur noch die Kopie:
  `project.json` im Schema 2 mit passender `projectId`. Danach Rechte für den Dienst und Caddy,
  Freischalten, Katalog neu laden. Das Paket braucht dafür zweimal seine Größe an freiem Platz
  (plus 10 GiB Reserve). Scheitert eine Prüfung, bleibt das Paket unsichtbar in
  `/srv/scanview/data/.freischalten-<projekt>` (bzw. `….kopie`) liegen; die Meldung nennt den
  Befehl zum Entfernen (root).

- Nur Pakete im Schema 2; Zielname ist die `projectId` aus `project.json`.
- Ein vorhandenes Paket wird nie überschrieben. Austauschen geht ohne Ausfall mit
  `deploy/platform/paket-bereitstellen.sh --ersetzen <paketordner> <ssh-ziel>`: Upload und
  Prüfung laufen wie beim Freischalten, das alte Paket bleibt bis zum Schluss sichtbar. Erst dann
  legt das Freischalt-Skript (`ersetzen <projekt>`) das alte Paket nach
  `/srv/scanview/data/.ersetzt-<projekt>` und das neue an seinen Platz (zwei Umbenennungen in der
  Datenwurzel). Scheitert die zweite, kommt das alte Paket zurück, nichts ist ersetzt. Die
  Vorabfrage `pruefen-ersetzen <projekt>` prüft Eingang und Reste vor dem Ziel; ohne vorhandenes
  Ziel bricht `--ersetzen` vor der Übertragung ab. Platzbedarf wie beim Freischalten (zweimal die
  Paketgröße plus 10 GiB), dazu bleibt das alte Paket liegen.
- `.ersetzt-<projekt>` ist für Caddy und Katalog unsichtbar und bleibt liegen, bis root es nach
  einer Sichtprüfung des neuen Pakets entfernt (`sudo rm -r -- /srv/scanview/data/.ersetzt-<projekt>`).
  Bis dahin verweigert das Skript ein weiteres Ersetzen derselben ID. Die sudoers-Regel bleibt
  unverändert (sie erlaubt das Freischalt-Skript, das seine Argumente selbst prüft); das
  geänderte Skript kommt beim Update per `install -o root -g root -m 0755` nach
  `/usr/local/sbin/`.
- Nach dem Ersetzen gelten die Dateien unter denselben Namen neu: Freigaben einzelner Panoramen
  und Fotos hängen am Dateiinhalt, geänderte Bilder bleiben für Betrachter gesperrt, bis sie in den
  Projekt-Einstellungen erneut freigegeben sind (Abschnitt „Panoramen und Fotos freigeben“). Browser halten Datendateien (außer `.json`) bis zu einer
  Stunde im Zwischenspeicher; wer das Projekt während des Tauschs offen hatte, lädt es nach
  dieser Zeit oder mit geleertem Zwischenspeicher neu.
- **2D-Ansichten (Orthofotos und Pläne, experimentell)** erzeugt der Datenaufbereiter mit
  `scanview-import ansicht2d-hinzufuegen` im Paket (Import-README). Sie kommen mit dem Paket auf den
  Host: neues Projekt wie oben, vorhandenes Projekt mit `--ersetzen`. Auf dem Host braucht es dafür
  weder Jobläufer noch Anhang-Speicher; Kacheln (`.webp`, `.jpg`, `.png`) und `ansichten2d.json`
  gehen über `/data` mit derselben Zugriffsprüfung wie jede Paketdatei. Pläne (`ansichten2d/`)
  sieht jede Rolle im Projekt. Orthofotos (`orthofotos/`) liegen hinter der Freigabe wie Fotos:
  Betrachter und Rückmelder sehen sie erst, wenn ein Admin sie in den Projekt-Einstellungen als
  „personenfrei“ freigibt (der Import schreibt keinen Anonymisierungsblock, „anonymisiert“ geht
  deshalb nicht); Bearbeiter, Projektleitung und Admin sehen sie immer, Gäste nie. Ein später
  hinzugefügtes Orthofoto ist gesperrt, bis die Freigabe zurückgenommen und neu erteilt ist.
  Migration 0023 (läuft beim Start) nimmt die Ebene `orthofotos` in die Freigabe-Tabelle auf. Viele Kacheln verlängern das Neuladen des
  Katalogs (gemessen etwa 1,9 s je 100 000 Dateien). Bedienung: [2D-Ansichten](ansichten-2d.md).
- **Betreiberhinweis 2D-Ansicht `/plan`:** Die Seite ist ein eigener Einstieg (`plan.html`) mit
  eigener Content-Security-Policy. Mit einer geprüften Skriptkopie ab 0.14.0 übernimmt das Update
  den Zweig `handle /plan` automatisch; ältere Kopien brauchen den Handschritt unter
  [„Update von Versionen vor 0.14.0“](#update-von-versionen-vor-0140). Die Automatik greift
  auch bei benannten Instanzen mit deren festen Pfaden. Bei `SCANVIEW_CADDY=0` oder ohne aktive
  lokale Caddy-Unit muss der Betreiber den angezeigten Diff übernehmen (Abschnitt
  [„Aktualisieren“](#aktualisieren), Schritt 4). Ein altes Snippet lässt `/plan` auf das Portal
  zurückfallen. Prüfen mit `deploy/platform/test/caddy-pruefen.sh` (Prüfpunkt 6e: genau eine CSP
  mit `worker-src 'none'`, `Cache-Control: no-cache`). Der Wildcard-Block muss die CSP wie für
  `/ansicht` mit `?Content-Security-Policy` setzen, sonst gewinnt die äußere Richtlinie.
- Symlinks werden beim Übertragen aufgelöst und auf dem Host abgelehnt.
- Ein abgebrochener Upload bleibt im Eingang (außerhalb der ausgelieferten Daten) liegen und wird
  beim nächsten Lauf fortgesetzt.
- Nach neuem oder entferntem Paket: `sudo systemctl reload scanview-server` (das Skript tut es
  selbst). Das Journal meldet `Katalog: N Pakete`; abgelehnte Pakete stehen dort als Warnung
  `Paket … übersprungen` mit Grund.

## Konten

```bash
sv einladen --name "Vorname Name" --email person@example.org --projekt <projekt>=betrachter
sv einladen --name "Admin" --email admin@example.org --admin
sv nutzer
```

Rollen je Projekt: `betrachter`, `rueckmelder`, `bearbeiter`, `projektleitung`; Admins sehen alle Projekte. Die
Ausgabe ist ein Einladungslink (einmalig, 7 Tage gültig), der nur über einen vertraulichen Kanal
weitergegeben werden darf. Die Verwaltung im Portal (`/verwaltung`, nur Admins) bietet dieselben
Funktionen.

### Rolle Rückmelder

Für Personen, die Befunde ansehen und dazu antworten sollen, ohne die Arbeit der Fachleute zu
verändern (etwa Auftraggeber oder Nutzer eines Gebäudes). Vergeben wird sie in der Verwaltung des
Portals oder bei der Einladung per `sv einladen … --projekt <projekt>=rueckmelder`.

Ein Rückmelder

- sieht alles, was ein Betrachter sieht, auch alle Befunde und Rückmeldungen mit dem Namen des
  Urhebers;
- legt eigene Einträge an und ändert oder löscht nur diese. Der Server erzwingt dabei die
  Kategorie „Rückmeldung“; ein Eintrag mit anderer Kategorie wird abgewiesen;
- hat höchstens 100 aktive Einträge je Projekt (zusätzlich zur Grenze des Projekts);
- misst nur lokal im Browser, ändert keine Projektbeschreibung und sieht weder Export noch
  Verlauf.

Ein API-Token eines Rückmelders hat nie mehr Rechte als die Rolle; ein Lese-Token schreibt gar
nicht.

Grenzen, die Betreuende eines Projekts kennen sollten:

- **Schutz eines Befunds hängt an der Kategorie.** Eine Rückmeldung bleibt für ihren Urheber
  änderbar, solange sie die Kategorie „Rückmeldung“ trägt — auch wenn ein Bearbeiter Titel oder
  Notiz inzwischen überarbeitet hat. Wer aus einer Rückmeldung einen Befund machen will, der nicht
  mehr überschrieben werden darf, ändert die Kategorie.
- **Eine so übernommene Rückmeldung kann ihr Urheber nur noch löschen**, nicht mehr ändern und
  nach dem Löschen nicht wiederherstellen.
- **Was die Betreuung gelöscht hat, bleibt gelöscht:** Eine von einem Bearbeiter gelöschte
  Rückmeldung kann der Rückmelder nicht wiederherstellen; selbst gelöschte eigene Rückmeldungen
  schon. Einen neuen Eintrag kann er jederzeit anlegen (innerhalb der Grenze).
- **Frühere Einträge zählen mit.** Wer vorher Bearbeiter war und zum Rückmelder herabgestuft
  wird, behält seine Einträge. Sie zählen gegen die Grenze von 100, und Einträge mit anderer
  Kategorie als „Rückmeldung“ kann er nur noch löschen, nicht mehr ändern.

Die Rolle kommt mit der Datenbankmigration 0009. Sie läuft beim ersten Start der neuen Version
automatisch und baut dabei die Tabelle der Projektrollen neu auf; die Rollen bleiben erhalten.
Zurück geht es wie bei jeder Migration nur über die Sicherung, die `einrichten.sh` vor dem Update
anlegt (Abschnitt „Aktualisieren“).

### Projektleitung

Für die Person, die ein Bauprojekt organisiert (etwa die Bauherrin). Die Instanzverwaltung macht sie
zur Projektleitung; danach pflegt sie ihr Projekt ohne Hilfe der Administration, auf der Portalseite
„Projekt-Einstellungen“ (Link auf der Projektkarte).

Eine Projektleitung

- darf alles, was ein Bearbeiter darf;
- lädt Beteiligte in ihr Projekt ein oder fügt bestehende Konten hinzu, vergibt und entzieht die
  Rollen Betrachter, Rückmelder und Bearbeiter, legt Gewerke an und ordnet sie zu, pflegt die
  Kategorien und die Schalter des Projekts und sieht im Verlauf zusätzlich die Rechte-,
  Einladungs- und Einstellungsereignisse ihres Projekts;
- vergibt, entzieht oder ändert **nie** die Rolle Projektleitung (auch nicht ihre eigene), ändert
  keine Admins und keine andere Projektleitung, setzt keine Konten zurück, sperrt oder
  anonymisiert keine, legt keine Projekte an und lädt keine Pakete hoch;
- verwaltet nur im Browser: Ein API-Token, auch mit Schreibrecht, verwaltet nichts.

Vergeben wird die Rolle in der Verwaltung des Portals (Einladung oder Rechte-Matrix, Rolle
„Projektleitung“) oder bei der Einladung per
`sv einladen … --projekt <projekt>=projektleitung`.

**Projekt einrichten.** Vor der Übergabe wählt ein Admin auf „Projekt-Einstellungen“ die Vorlage:
„Bestandsaufnahme“ (Kategorien Raum, Anlage, Zugang, Mangel, Sonstiges) oder „Bauprojekt“ (Mangel,
Frage, Hinweis, Entscheidung, Sonstiges). Ändert vorher jemand Kategorien oder Schalter, gilt
„Bestandsaufnahme“, und die Vorlage lässt sich nicht mehr wechseln. Die Kategorien sind die Startwerte;
danach pflegt sie die Projektleitung.

**Einladung durch die Projektleitung.** Ist die E-Mail-Adresse neu, entsteht ein Einladungslink
(7 Tage gültig, einmal verwendbar), den die Projektleitung selbst weitergibt; die Plattform verschickt
nichts. Hat die Adresse schon ein Konto, gilt der Zugriff sofort, ohne Link und ohne Zurücksetzen der
Anmeldung; eine vorhandene gleiche oder höhere Rolle wird nie herabgestuft, und ein gesperrtes Konto
bleibt gesperrt (Freischalten nur in der Verwaltung). Die Projektleitung erfährt auf diesem Weg, ob eine
E-Mail-Adresse schon ein Konto hat.

**Gewerke** sind Zuordnungen je Projekt (Name, Kurzzeichen bis 4 Zeichen, Bauherrenseite ja oder nein;
höchstens 50, eines je Person). Das Löschen eines Gewerks lässt Zugeordnete „ohne Gewerk“ zurück.
Solange das Gewerk an einem nicht gelöschten Befund zuständig ist (gleich welcher Status), lehnt der
Server das Löschen ab und nennt die Anzahl; erst dort die Zuständigkeit ändern. Nur an weich
gelöschten Befunden wird die Zuständigkeit beim Löschen des Gewerks leer.

**Offene Einladungen** sind je Projekt auf 200 begrenzt (noch nicht eingelöst, noch nicht abgelaufen).
Darüber weist der Server weitere Einladungen mit einer Meldung ab; Widerrufen oder Ablauf macht wieder
Platz.

**Kategorien** sind die Vorschläge im Viewer, in der Reihenfolge der Liste (höchstens 30). Es gibt nur
Anhängen, Ausschalten und Umordnen, kein Löschen und kein Umbenennen. Der Server nimmt weiterhin jede
Kategorie bis 60 Zeichen an (Pakete, Import, API); „Rückmeldung“ ist fest.

**Schalter.** „Rückmeldungen erlaubt“ aus: Rückmelder wirken überall wie Betrachter. „Export für
Bearbeiter“ aus: nur Projektleitung und Admins exportieren CSV, JSON und Mängellisten (auch per
Token). Der Export-Schalter ordnet den Ablauf, er ist keine Datenschutzgrenze: Bearbeiter lesen
dieselben Daten weiterhin über die Listen der Portal- und API-Ansichten (POIs, Messungen).
„Befund-Fäden“: ab Werk an bei der Vorlage „Bauprojekt“, aus bei „Bestandsaufnahme“ (Abschnitt
„Befund-Faden“); aus heißt: alles wie ohne Fäden, die Faden-Wege antworten mit 404, vorhandene
Einträge bleiben erhalten und erscheinen beim Wiedereinschalten wieder.

### Befund-Faden

Mit eingeschaltetem Schalter hat jeder Befund (POI) einen Faden: Kommentare, Links, Statuswechsel,
Zuständigkeit, Frist und automatisch jede Änderung an Titel, Kategorie, Notiz, Position oder
Standpunkt — in zeitlicher Reihenfolge, mit Person und Zeit. Einträge lassen sich weder ändern noch
löschen; wer einen Kommentar oder Link geschrieben hat, kann ihn **zurückziehen**: Der Text ist dann
für alle ersetzt, Person und Zeit bleiben sichtbar, der Ursprungstext bleibt im Bearbeitungsprotokoll.

**Status:** `offen` → `in_arbeit` → `erledigt` (von der Firma gemeldet) → `abgeschlossen` (von der
Bauherrenseite geprüft); daneben `abgelehnt` (kein Mangel, nicht zuständig). Abgelehnt und
Wiederöffnen (zurück nach `offen` aus erledigt, abgeschlossen oder abgelehnt) verlangen eine
Begründung. Jede Änderung an Status, Zuständigkeit oder Frist braucht die zuletzt gelesene Version
(sonst 409 mit dem aktuellen Stand); Kommentare nicht.

**Wer darf was:** Bauherrenseite sind Projektleitung, Admins und Bearbeiter in einem Gewerk mit
„Bauherrenseite“. Nur sie schließen ab, lehnen ab und öffnen wieder. Bearbeiter setzen Zuständigkeit
(ein Gewerk, optional eine Person daraus), Frist und die übrigen Status. Rückmelder kommentieren an
jedem Befund und setzen `in_arbeit`/`erledigt`, wenn sie selbst oder ihr Gewerk zuständig sind.
Betrachter lesen. Verlässt eine zuständige Person das Projekt, bleibt sie eingetragen.

**Interne Einträge** (nur Kommentar oder Link) schreiben und lesen nur die Bauherrenseite, nie per
Lese-Token. Alle anderen sehen sie nirgends: nicht im Faden, in der Befundliste, in der Mängelliste,
im CSV-/JSON-Export, im Verlauf oder über den MCP-Server.

**Frist** ist ein Kalendertag; überfällig ab dem Folgetag (Europe/Berlin), solange der Befund offen
oder in Arbeit ist. Die Liste „Fällig/überfällig“ (`GET /api/v1/projekte/{id}/befunde`) zeigt
überfällige Befunde zuerst; die Projektkarte zählt die überfälligen, für die man selbst oder das
eigene Gewerk zuständig ist.

Grenzen: Text bis 4000 Zeichen, höchstens 1000 eigene Einträge je Befund (öffentliche und interne
getrennt gezählt; automatische Markierungseinträge zählen nicht), Links nur mit `https://` oder als
Befundlink dieser Instanz. Nach außen trägt jeder Eintrag eine zufällige Kennung (`schluessel`),
keine fortlaufende Nummer.

Die Fäden kommen mit der Datenbankmigration 0011. Sie ergänzt die Befunde um Status, Zuständigkeit
und Frist (vorhandene Befunde: `offen`, ohne Zuständigkeit und Frist), legt die Tabelle der
Einträge an und schaltet den Schalter für vorhandene Projekte nach ihrer Vorlage. Vorher sichern;
zurück geht es nur über die Sicherung.

Die Rolle kommt mit der Datenbankmigration 0010. Sie läuft beim ersten Start der neuen Version
automatisch, baut die Tabelle der Projektrollen neu auf (die Rollen bleiben erhalten), ergänzt die
Einladungen um Projekt und Gewerk und legt die Tabellen für Gewerke, Projekt-Einstellungen und
Kategorien an. Vorher sichern; zurück geht es nur über die Sicherung, die `einrichten.sh` vor dem
Update anlegt (Abschnitt „Aktualisieren“).

```bash
sv widerrufen --email person@example.org          # offene Einladungen ungültig machen
sv sperren --email person@example.org             # Konto sperren, Sitzungen und Tokens beenden
sv entsperren --email person@example.org
sv entziehen --email person@example.org --projekt <projekt>
sv entziehen --email person@example.org --alle
sv abmelden-ueberall --email person@example.org   # Sitzungen und API-Tokens beenden
sv einladen --name "…" --email person@example.org --zuruecksetzen   # neuer Zugang
sv anonymisieren --email person@example.org       # Personendaten löschen (unwiderruflich)
```

Rechteänderungen wirken ab der nächsten Anfrage. Ein Zurücksetzen ersetzt alle Anmeldemittel
des Kontos; die Projektrechte bleiben.

## API, Tokens und MCP-Server

- Alle Funktionen von Portal und Viewer sind REST-Routen unter `/api/v1/…`; die
  OpenAPI-Beschreibung gibt es angemeldet unter `/api/v1/openapi.json`.
- Persönliche API-Tokens (Portal → Einstellungen → „API-Zugänge“): Umfang lesen bzw. lesen und
  schreiben, Gültigkeit bis 365 Tage, höchstens 10 je Konto, nur einmal sichtbar, in der
  Datenbank nur als Hash. Tokens gelten nur für `/api/v1/*` ohne Verwaltung, Statistik und Konto
  und nie für Paketdateien; 120 Anfragen je Minute und Token.
- Der MCP-Server läuft beim Nutzer, nicht auf dem Host. Einrichtung und Datenschutzhinweise:
  `mcp-server/README.md`.

## Aufzeichnung sicherheitsrelevanter Vorgänge

| Was | Wo | Aufbewahrung |
|---|---|---|
| Konto-, Rechte-, Einladungs- und Token-Änderungen (angelegt, gesperrt, zurückgesetzt, anonymisiert, Recht vergeben/entzogen, Token erstellt/widerrufen) | Bearbeitungsprotokoll (Datenbank) | unbegrenzt, unveränderlich |
| Änderungen an Metadaten, Merkpunkten und Messungen mit Vorher/Nachher | Bearbeitungsprotokoll | unbegrenzt, unveränderlich |
| schreibende Nutzung per API-Token (mit Token-Name) | Bearbeitungsprotokoll | unbegrenzt |
| fehlgeschlagene Passwort-Anmeldung (gekürzter Konto-Schlüssel, IP) | Systemjournal (WARNING) | nach Journal-Rotation des Hosts |
| erfolgreiche Anmeldung | Zeitpunkt der letzten Anmeldung am Konto | bis zum Anonymisieren |
| Zugriffsentscheidungen für Paketdateien (Status, Projekt, Dauer) | Systemjournal, nur bei `SCANVIEW_LOG_LEVEL=DEBUG` | nach Journal-Rotation |
| Lesezugriffe auf Projekte (Konto, Zeit, Projekt, Art), je 15 Minuten zusammengefasst | Lesezugriffsprotokoll (Datenbank) | `SCANVIEW_LESEZUGRIFFE_TAGE`, Standard 90 Tage, dann automatisch gelöscht |
| jede HTTP-Anfrage (IP-Adresse, Pfad, Status, Zeit) | Zugriffslog von Caddy — Log des Betreibers, nicht der Anwendung | nach Einstellung des Betreibers; IP-Adressen gekürzt nach Härtung 6 |

Das Bearbeitungsprotokoll enthält Nutzer-IDs, aber keine Namen, E-Mail-Adressen, IP-Adressen
oder Tokens. Lesen: Portal → „Verlauf“ je Projekt (Bearbeiter, Admin), gesamt per
`GET /api/v1/protokoll` bzw. `/api/v1/protokoll.jsonl` (Admin).

**Abschalten:** Das Bearbeitungsprotokoll lässt sich nicht abschalten. Es ist der Nachweis, wer
wann was geändert hat, gegenüber allen Beteiligten eines Projekts, und enthält nur das dafür
Nötige. Die Ausführlichkeit des Systemjournals steuert `SCANVIEW_LOG_LEVEL` (`DEBUG`, `INFO`,
`WARNING`; Standard `INFO`); die Zeile für fehlgeschlagene Passwort-Anmeldungen bleibt auf jeder
Stufe, weil fail2ban sie braucht. Wer auf fail2ban verzichtet, kann die IP-Angabe über das
Journal des Hosts begrenzen (Aufbewahrung, `journald`-Einstellungen).

## Lesezugriffsprotokoll — Datenschutz

Neben dem Bearbeitungsprotokoll führt der Dienst ein Lesezugriffsprotokoll: wer hat wann welches
Projekt gelesen. **Das Protokoll ist personenbezogen** und deshalb bewusst eng gefasst.

- **Zweck:** ausschließlich die Nachvollziehbarkeit des Need-to-know und die Aufklärung von
  Sicherheitsvorfällen. Es dient **nicht** der Leistungs- oder Verhaltenskontrolle und darf dafür
  nicht ausgewertet werden.
- **Rechtsgrundlage und Mitbestimmung:** Der Betreiber klärt sie für seinen Einsatz selbst, bei
  Beschäftigten gegebenenfalls einschließlich der Mitbestimmung des Betriebsrats. Die Plattform
  nimmt dem Betreiber diese Klärung nicht ab; wer sie nicht leisten will oder kann, schaltet das
  Protokoll ab (siehe unten).
- **Inhalt:** Konto, Zeit, Projekt und Art des Zugriffs (Projekt geöffnet, Projektdaten geladen,
  Export, Lesen von Merkpunkten, Messungen oder Verlauf), dazu der Kanal (Web oder API) und bei
  API-Zugriff der Name des Tokens. **Keine** IP-Adresse, **kein** Gerät oder User-Agent, **keine**
  E-Mail-Adresse, nie ein Sitzungs- oder Token-Wert. Die Zeit ist der erste Zugriff im
  15-Minuten-Fenster: Wer ein Projekt dauerhaft offen hat, erzeugt je Fenster eine Zeile, nicht
  eine je Anfrage. Protokolliert wird erst nach bestandener Rechteprüfung, nie bei abgewiesenen
  Anfragen.
- **Aufbewahrung:** `SCANVIEW_LESEZUGRIFFE_TAGE`, Standard **90 Tage**; erlaubt sind 7 bis 730
  Tage oder `0`. Abgelaufene Einträge löscht der Dienst selbst (beim Start, einmal je Stunde
  beim Erfassen und vor jeder Einsicht, auch vor dem Export); es gibt keinen anderen Löschweg und
  keine nachträgliche Änderung. Gelöschte Einträge stecken noch in den täglichen Sicherungen
  (bis sie nach 7 Tagen auslaufen), in den Update-Sicherungen (werden nicht automatisch rotiert,
  siehe „Aktualisieren“) und bis zu Checkpoint und `VACUUM` im WAL bzw. in freien Seiten der
  Datenbank; entfernen wie unter „Daten löschen und übertragen“, „Reste auf der Platte“. Bei `0`
  ist das Protokoll aus: es wird nichts mehr erfasst, und vorhandene Einträge werden beim nächsten
  Start gelöscht. Der Dienst schreibt beim Start eine
  Logzeile mit dem wirksamen Wert und der Zahl der gelöschten Einträge (bei `0` als WARNING).
  **Vor dem Verkürzen der Frist oder dem Abschalten den JSON-Lines-Export sichern**
  (`/api/v1/lesezugriffe.jsonl`), besonders während einer laufenden Vorfallaufklärung: Das
  Löschen ist endgültig.
- **Einsicht:** nur Admins, angemeldet per Browser-Sitzung (Portal → Verwaltung → „Lesezugriffe“,
  filterbar nach Projekt und Konto; geladen wird erst auf den Knopf „Anzeigen“, nicht beim Öffnen
  der Verwaltung). Mit einem API-Token ist das Protokoll auch für ein
  Admin-Konto nicht erreichbar. **Jede Einsicht wird selbst protokolliert** (je Projekt, das in
  der gezeigten Seite oder im Export vorkommt); sie erscheint beim nächsten Abruf in der Liste.
- **Auskunft nach Art. 15 DSGVO:** Der Admin-Export als JSON Lines
  (`/api/v1/lesezugriffe.jsonl?nutzer=<Konto-ID>`) liefert alle Einträge eines Kontos.
- **Anonymisieren eines Kontos** (Abschnitt „Daten löschen und übertragen“) lässt die Einträge
  stehen, sie zeigen danach aber nur „Gelöschtes Konto n“. Sie laufen wie alle anderen mit der
  Aufbewahrungsfrist ab.
- **Abgrenzung:** Das Bearbeitungsprotokoll wird nie gelöscht und geht in den Git-Export; das
  Lesezugriffsprotokoll wird nach der Frist gelöscht und gelangt nie in den Git-Export.
- **Nicht erfasst:** die Projektliste (nur Karten, kein Projektinhalt) und das globale
  Administrationsprotokoll.

Fällt die Erfassung aus (Datenbank nicht beschreibbar), schlägt die zugehörige Anfrage fehl,
statt unprotokolliert zu lesen.

## Integrität und Meldung von Beschädigungen

- **Programm:** Release-Artefakte tragen SHA-256-Prüfsummen in einem signierten Manifest.
  Vorgesehen ist, dass die Installation sie vor jeder Änderung prüft und mit Meldung abbricht
  (Abschnitt „Aktualisieren“, in Vorbereitung). Bis dahin prüft der Betreiber selbst:
  Signatur mit `ssh-keygen -Y verify`, Prüfsummen mit `scanview-nachweise manifest pruefen
  manifest.json --artefakte <ordner>` bzw. den signierten Tag mit `git tag -v`; jede Abweichung
  meldet das Werkzeug mit Exit ≠ 0.
- **Projektpakete:** Beim Start und nach jedem Neuladen prüft der Dienst jedes Paket (Schema,
  `projectId`, Ordnername, Symlinks, lesbares `project.json`). Beschädigte Pakete werden nicht
  angeboten und als Warnung `Paket … übersprungen` mit Grund ins Journal geschrieben.
- **Datenbank:** SQLite im WAL-Modus; Bearbeitungsprotokoll per Trigger unveränderlich. Der
  Restore-Test (unten) prüft jede Sicherung mit `PRAGMA integrity_check`; alles andere als `ok`
  ist eine Beschädigung — dann die nächstältere Sicherung prüfen und den Vorfall melden
  (Kontakt im README).

## Meldeweg: security.txt

Der vertrauliche Meldeweg steht in `SECURITY.md`; zusätzlich wird er maschinenlesbar nach
RFC 9116 unter `/.well-known/security.txt` ausgeliefert, samt Richtlinie
(`/.well-known/sicherheitsrichtlinie.txt`) und öffentlichem OpenPGP-Schlüssel
(`/.well-known/psirt-openpgp.asc`). Die drei Pfade bedient Caddy öffentlich und ohne Anmeldung
aus dem Verzeichnis `/etc/scanview/meldeweg` (Umgebung `SCANVIEW_MELDEWEG`); `einrichten.sh`
legt es leer an und schreibt nie hinein. **Ist das Verzeichnis leer, antworten die Pfade mit
404** — das ist der Sollzustand, solange kein Meldepostfach eingerichtet ist (eine genannte,
aber nicht erreichbare Adresse wäre eine falsche Zusage). Prüfen:
`curl -sI https://<host>/.well-known/security.txt` → `404`.

**Aktivieren** (erst wenn das Postfach eingerichtet und eine Testmeldung angekommen ist):

1. Postfach einrichten und eine Testmail von außen empfangen. OpenPGP-Schlüssel erzeugen; den
   öffentlichen Teil als `psirt-openpgp.asc` (`gpg --armor --export <fingerabdruck>`) bereitlegen.
   Der Export enthält den Signier-Unterschlüssel mit; der Schlüssel, mit dem `--clearsign` signiert,
   muss darin stehen, sonst scheitert die Prüfung in Schritt 4.
   Marker und Platzhalter in `SECURITY.md` durch Adresse und Fingerabdruck ersetzen.
2. Je Instanz eine eigene Datei erzeugen (die Adresse der einen Instanz steht nie in der Datei
   der anderen) und mit dem Schlüssel klar signieren:

   ```bash
   scanview-nachweise securitytxt erzeugen --kontakt <postfach> \
     --schluessel-url https://<host>/.well-known/psirt-openpgp.asc \
     --kanonisch https://<host>/.well-known/security.txt \
     --richtlinie-url https://<host>/.well-known/sicherheitsrichtlinie.txt > security.txt.roh
   gpg --clearsign --output security.txt security.txt.roh
   ```

   `erzeugen` verweigert, solange `SECURITY.md` den Postfach-Marker trägt. `Expires` liegt
   standardmäßig 180 Tage in der Zukunft (höchstens 364, `--tage`).
3. Dateien `security.txt`, `sicherheitsrichtlinie.txt` (Kopie von `SECURITY.md`) und
   `psirt-openpgp.asc` nach `/etc/scanview/meldeweg/` legen (root:root, 0644); Caddy muss nicht
   neu geladen werden.
4. Von außen prüfen — Abruf, Felder, `Expires` und Signatur gegen den veröffentlichten Schlüssel:

   ```bash
   scanview-nachweise securitytxt pruefen \
     --url https://<host>/.well-known/security.txt --schluessel psirt-openpgp.asc
   ```

   Mit `--archiv <pfad> --instanz L|S` wird das Ergebnis als Nachweis im Archiv abgelegt.
   `deploy/platform/test/caddy-pruefen.sh` erwartet danach `MELDEWEG_AKTIV=1`.

**Wartung (vierteljährlich):** `Expires` erneuern (Schritte 2 bis 4 wiederholen) und den Ablauf
des OpenPGP-Schlüssels prüfen. Bis zur Aktivierung: prüfen, ob Postfach und Schlüssel inzwischen
vorhanden sind.

## Sicherung

`scanview-backup.timer` (täglich 03:15) sichert die Datenbank per SQLite-Online-Backup nach
`/srv/scanview/state/backups/JJJJ-MM-TT.db` und behält die 7 neuesten.

```bash
systemctl list-timers scanview-backup.timer
sudo systemctl start scanview-backup.service     # sofort sichern
```

Die Sicherungen liegen auf derselben Platte wie das Original. Sie schützen vor Fehlbedienung,
nicht vor Plattenverlust — dafür zusätzlich eine Sicherung des ganzen Hosts oder des Verzeichnisses
`/srv/scanview/state` an einen anderen Ort einrichten. Projektpakete sind Kopien der beim
Aufbereiter liegenden Originale.

Die Dateien der Dokumentablage (`/srv/scanview/state/dokumente/`) stehen nicht in der
Datenbanksicherung; sie sind nur über die Sicherung des Hosts bzw. von `/srv/scanview/state`
geschützt.

Mit eingeschaltetem Jobläufer sichert derselbe Lauf auch die Auftragsdatenbank nach
`/srv/scanview/state/backups/jobs/JJJJ-MM-TT.db` (7 Stück) und spiegelt die Berichte nach
`/srv/scanview/state/backups/berichte/` (ein Stand; gelöschte Berichte verschwinden mit dem nächsten
Lauf auch dort). Wiederherstellen: Worker und Webdienst stoppen, Sicherung als
`/srv/scanview/jobs/jobs.db` einsetzen (Eigentümer `root:scanview-jobs`, 0660, alte
`-wal`/`-shm` beiseitelegen), Berichte nach `/srv/scanview/berichte/` zurückkopieren (Eigentümer
`scanview-import:scanview-jobs`, Ordner 0750, Dateien 0640), beide Dienste starten.

### Restore-Test (regelmäßig, mindestens nach jeder Schemaänderung)

```bash
t=$(sudo -u scanview mktemp -d)
neueste=$(sudo -u scanview bash -c 'ls -1t /srv/scanview/state/backups/*.db | head -1')
sudo -u scanview cp "$neueste" "$t/scanview.db"
sudo -u scanview sqlite3 "$t/scanview.db" 'PRAGMA integrity_check'      # erwartet: ok
sudo -u scanview bash -c 'set -a; . /etc/scanview/scanview-server.env; set +a; SCANVIEW_STATE='"$t"' exec /opt/scanview/server/.venv/bin/scanview-server nutzer'
sudo rm -r "$t"
```

Erwartet: `ok` und dieselben Nutzer wie `sv nutzer`.

**Restore-Probe mit Nachweis:** `sudo deploy/platform/test/restore-probe.sh [--instanz NAME]
[--sicherung DATEI] [--port PORT] [--ausgabe DATEI]` spielt die neueste (oder die angegebene)
Sicherung auf eine Wegwerf-Instanz zurück und schreibt das Ergebnis als JSON. Geprüft werden
Integrität, Schema, das Bearbeitungsprotokoll (jedes Ereignis der Sicherung muss unverändert in der
laufenden Datenbank stehen), der Start eines Wegwerf-Servers auf der Sicherung (nur `127.0.0.1`,
Standardport 18899, muss frei sein; migriert auf den aktuellen Stand) und das Lesen der Konten. Die
laufende Instanz wird nur gelesen. Für eine Sicherung außer Haus diese erst zurückholen und mit
`--sicherung` angeben.

**Wiederherstellen:** Dienst stoppen, aktuelle `scanview.db` (mit `-wal`, `-shm`) beiseitelegen,
Sicherung als `scanview.db` einsetzen (Eigentümer `scanview`, 0600), Dienst starten.

## Daten löschen und übertragen

- **Konto löschen:** `sv anonymisieren` entfernt in einer Transaktion Name, E-Mail, Sitzungen,
  Passkeys, Passwort, Tokens, Projektrechte und offene Einladungen; das Konto bleibt als
  gesperrte, namenlose Zeile, weil das Bearbeitungsprotokoll auf seine ID verweist.
  Freitexte in Merkpunkten, Messungen, Beschreibungen und Kommentaren der Befund-Fäden gehören zum
  unveränderlichen Verlauf und werden nicht geschwärzt; die Eingabedialoge weisen darauf hin, dort keine Personendaten
  einzutragen.
- **Reste auf der Platte** nach dem Anonymisieren entfernen:

  ```bash
  systemctl stop scanview-server
  sudo -u scanview sqlite3 /srv/scanview/state/scanview.db 'PRAGMA wal_checkpoint(TRUNCATE); VACUUM;'
  systemctl start scanview-server
  ```

  Die Sicherungen der letzten 7 Tage enthalten die Daten, bis sie auslaufen; muss es sofort sein,
  die betroffenen Sicherungen löschen.
- **Projekt entfernen:** Paketordner unter `/srv/scanview/data/` löschen und
  `systemctl reload scanview-server`. Metadaten, Merkpunkte und Messungen des Projekts bleiben in
  der Datenbank, bis die Installation entfernt wird.
  Dokumente der Dokumentablage liegen unter `/srv/scanview/state/dokumente/<projekt>/`; sie
  einzeln mit `sv dokument-entfernen` entfernen oder den Ordner bei gestopptem Dienst löschen
  (die Zeilen bleiben dann als Nachweis ohne Datei, der Download antwortet 404).
- **Daten übertragen:** Bearbeiter exportieren Merkpunkte und Messungen je Projekt als CSV, JSON oder
  GeoJSON (Portal-Karte „Export“ bzw. `GET /api/v1/projekte/{id}/export.csv|json|geojson`). Der Export ist
  nur angemeldet und mit Recht auf das Projekt möglich und läuft über HTTPS; CSV-Zellen, die als
  Formel gelesen würden, werden entschärft. Der optionale Git-Export überträgt per SSH mit
  geprüftem Host-Schlüssel.
- **Installation entfernen:**

  ```bash
  sudo systemctl disable --now scanview-server.service scanview-backup.timer scanview-git-export.timer
  sudo rm /etc/systemd/system/scanview-server.service \
    /etc/systemd/system/scanview-backup.{service,timer} /etc/systemd/system/scanview-git-export.{service,timer}
  sudo systemctl daemon-reload
  # Caddy: Einbindung von scanview.caddy entfernen, /etc/caddy/scanview.caddy löschen, caddy reload
  sudo rm -f /etc/fail2ban/filter.d/scanview.conf /etc/fail2ban/jail.d/scanview.local
  sudo rm -f /etc/sudoers.d/scanview-deploy /usr/local/sbin/scanview-paket-freischalten
  sudo visudo -c
  sudo rm -r /opt/scanview /etc/scanview /srv/scanview   # löscht Datenbank, Sicherungen und Pakete
  sudo userdel scanview
  sudo groupdel scanview-deploy
  ```

  Vorher sichern, falls Daten aufbewahrt werden müssen. Externe Sicherungen des Hosts separat
  löschen.

## Messgeometrie als GeoJSON exportieren

`GET /api/v1/projekte/{pid}/export.geojson` liefert eine `FeatureCollection` mit
`application/geo+json`. Im Portal steht „Export GeoJSON“ neben CSV/JSON; die Messliste im Viewer
bietet ebenfalls „GeoJSON“. Im Einzelmodus enthält der lokale Download die Messungen und POIs
im Speicher. Ohne wirksame Server-Exportfreigabe lädt der Viewer ebenfalls nur diese lokalen
Inhalte herunter (wie CSV/JSON daneben); Serverfehler erscheinen im Viewer. Für den
Server-Export gelten dieselben Rechte und die Export-Erlaubnis wie bei JSON:
Bearbeiter, Projektleitung und Admin; Betrachter und Gäste dürfen nicht exportieren. Der Zugriff
wird im Leseprotokoll erfasst. Offene KI-Vorschläge fehlen, angenommene Vorschläge behalten ihre
Herkunft; Befund-Fäden enthalten nur die für den Exportierenden sichtbaren Einträge.

POIs werden `Point`, Strecke/Höhe/Polylinie/Winkel `LineString`, Flächen ein geschlossenes
`Polygon`. Jede Position enthält X, Y, Z in Metern ohne Rundung. Feature-Properties enthalten
`id`, `kind`, bei POIs `title`, `category`, `note`, außerdem `grundlage`, `herkunft`, `pruefstand`,
`hinweise`, `messwerte` (je Wert `{wert, einheit}`) und gegebenenfalls `erfassung`.
Der gemeinsame Property-Vertrag umfasst außerdem `station`, `positionSource` (POI),
`pointSources` (Messungen), `areaM2`, `planarityM` (Fläche) sowie `angleDeg`,
`inclinationsDeg`, `unit` (Winkel). Optionale Felder werden nur bei vorhandenen Daten
übernommen; Geometrien stehen ausschließlich in `geometry`. Interne Viewer-Rechenfelder
wie `distanceM`, `centroid` oder `segmentsM` gehören nicht zu diesem Vertrag.
Neue POI-/Messkoordinaten sind auf ±100.000.000 m je Achse begrenzt, auch beim Einlesen
und in Deep-Links. Das umfasst UTM (einschließlich südlichem Hochwert und Zonenvorsatz wie EPSG:5650), deutsche
Gauß-Krüger-Zonen und lokale Projektsysteme und verhindert Rechenüberläufe.
Nichtendliche oder degenerierte Messwerte aus Altdaten werden im GeoJSON als `null`
mit einem Hinweis am Feature ausgegeben; die übrigen Einträge bleiben exportierbar.
Befunde enthalten bei eingeschalteten Fäden `status`, `zustaendig`, `frist` und `faden` wie JSON.

**Koordinaten bleiben im Paket-KBS. Dies ist ausdrücklich kein RFC-7946-WGS84.** Für QGIS und
andere Werkzeuge, die benannte GeoJSON-KBS unterstützen, steht bei ableitbarem EPSG-Code
beispielsweise `crs: {type: "name", properties: {name: "urn:ogc:def:crs:EPSG::25833"}}` an der
Collection. Ohne EPSG-Code stehen `properties.crs_wkt` und ein Hinweis dort; das Zielwerkzeug
muss dieses KBS übernehmen. `properties.hoehensystem` übernimmt `frame.crs.verticalDatum`, ohne
Höhenumrechnung. Ohne Paketangabe sind WKT/Höhensystem `null`. Der Server hat keine
Umprojektionsbibliothek; eine WGS84-Option wird deshalb nicht angeboten.

Die Messart `angle` verlangt genau drei Punkte, Scheitel ist der mittlere. Innenwinkel
`angleDeg` (0–180°) und `inclinationsDeg` (zwei signierte Neigungen, −90 bis 90°) entstehen aus
3D-Vektoren. Die Neigungen laufen vom Scheitel nach außen, positiv nach oben. Schenkel unter
0,0001 m werden abgelehnt. CSV ergänzt bei Winkeln die Spalten „Winkel [°]“, „Neigung 1 [°]“ und
„Neigung 2 [°]“. JSON enthält diese Werte; GeoJSON führt sie als `winkel`, `neigung1`, `neigung2`
in `messwerte` mit Einheit `°`. Die Mängelliste XLSX enthält weiterhin ausschließlich POIs,
keine Messungen. Git exportiert Winkel wie andere Messarten mit ihren unveränderten Eckpunkten.
Alte Streckenlinks `m=` bleiben gültig; Winkel verwenden im bestehenden Geometrieparameter
`g=` das neue Kürzel `w`, die Reihenfolge steht wie bisher in `o=` und VR-Belege in `vr=`.

MCP: `messung_anlegen(art="angle", punkte=[…])`, `messungen_lesen` und `export_geojson`.
Client: `exportGeojson`; der lokale OpenAPI-Schnappschuss beschreibt die neue Route.

## Befund-/Mängelliste exportieren

Die Projektkarte im Portal bietet „Mängelliste XLSX“ zum Weiterbearbeiten in einer
Tabellenkalkulation und „Mängelliste drucken“ für eine Druckansicht. Dort öffnet
„Drucken / als PDF speichern“ den Druckdialog des Browsers; als Ziel einen Drucker oder
„Als PDF speichern“ wählen. Die Druckansicht verwendet A4 im Querformat.

Beide Ansichten enthalten die aktiven Befunde (POIs), nummeriert nach Erstellungszeit,
mit Titel, Kategorie, Notiz, Standpunkt, Weltkoordinaten in Metern (drei Nachkommastellen),
Urhebern und Erstellungs-/Änderungszeiten in UTC; mit eingeschalteten Befund-Fäden zusätzlich
Status, Zuständig (Gewerk-Kurzzeichen / Person) und Frist. Dieselben drei Spalten bekommt der
CSV-Export; der JSON-Export enthält je Befund außerdem den Faden (interne Einträge nur für die
Bauherrenseite). Projektname, Paket-Revision und Exportzeit
stehen im Kopf. Gelöschte Befunde und Messungen werden nicht aufgenommen.

Bearbeiter, Projektleitung und Admins dürfen exportieren. Ist „Export für Bearbeiter“
abgeschaltet, bleiben die Mängellisten der Projektleitung und Admins vorbehalten.
Die Server-Endpunkte `GET /api/v1/projekte/{id}/maengelliste.xlsx` (Download) und
`GET /api/v1/projekte/{id}/maengelliste` (Druckdaten) prüfen diese Rechte wie der CSV-Export.
Texte in der XLSX-Datei bleiben Text, auch wenn sie mit einem Formelzeichen beginnen.

## Jobläufer: Auswertungen auf dem Server (optional)

Der Jobläufer `scanview-import-worker` rechnet Auswertungen (z. B. den Prüfbericht) in einem
eigenen Dienst unter dem eigenen Nutzer `scanview-import`; der Webdienst reiht nur Aufträge ein und
liefert Berichte aus. Jeder Auftrag läuft als eigene, gesperrte systemd-Unit ohne Netz
([Sicherheitsarchitektur](sicherheitsarchitektur.md), Abschnitt „Import-Worker und
Auswertungsjobs“). Ab Werk aus; nur für die Standardinstanz, nicht für weitere Instanzen auf dem
Host.

**Voraussetzungen** (prüft `einrichten.sh` vor jeder Änderung und bricht sonst mit Meldung ab):

- Debian 13 (systemd 257 oder neuer), cgroup v2 mit dem Controller `memory`, systemd-logind,
  Paket `dbus-user-session`.
- Arbeitsspeicher (bei Containern: deren Grenze) mindestens `SCANVIEW_JOBS_RAM_GB` + 1 GB, also
  3 GB für das Standardbudget von 2 GB. In einem LXC-Container zusätzlich `nesting=1`, damit die
  Aufträge eigene Namensräume bekommen, und `memory` muss bis in den Container delegiert sein.
- Die Import-Umgebung mit `scanview-pruefen` (root-eigen, für niemanden sonst beschreibbar); ihr
  `bin`-Ordner steht in `SCANVIEW_IMPORT_BIN`.
- Bei `SCANVIEW_IMPORT=1`: C++-Compiler `c++` im PATH, Paket `g++` (in `build-essential`).
  `meshoptimizer` wird aus dem Quelltext gebaut; fehlt der Compiler, bricht die Vorprüfung ab.

**Einschalten:**

1. `/etc/scanview/scanview-joblaeufer.env` (legt `einrichten.sh` beim ersten Lauf an) bearbeiten:
   `SCANVIEW_JOBLAEUFER=1`, `SCANVIEW_IMPORT_BIN` prüfen, bei Bedarf `SCANVIEW_JOBS_RAM_GB`
   (2 bis 40) und `SCANVIEW_JOBS_RESERVE_GB` (freier Platz vor jedem Auftrag, Standard 10).
   `SCANVIEW_JOBS_DB` und `SCANVIEW_BERICHTE` bleiben auf den vorgegebenen Pfaden.
2. `einrichten.sh` wie beim Aktualisieren erneut laufen lassen. Es legt Nutzer, Gruppe
   `scanview-jobs`, `/srv/scanview/jobs` und `/srv/scanview/berichte` an, schaltet Linger für
   `scanview-import` ein, begrenzt den Arbeitsspeicher aller Aufträge und startet den Dienst. Der
   Lauf gilt erst als gelungen, wenn der Worker seinen Selbsttest bestanden hat (bis 60 s).

**Rechte** (so eng wie möglich):

| Ort / Konto | Eigentümer, Modus | Webdienst `scanview` | Worker `scanview-import` |
|---|---|---|---|
| Nutzer `scanview-import` | Systemnutzer ohne Anmeldung, eigene Gruppe, Home `/var/lib/scanview-import` (0700) | — | Linger an: sein User-Manager läuft ohne Anmeldung |
| Gruppe `scanview` | Mitglied `scanview-import` | — | liest Pakete (`/srv/scanview/data` root:scanview 0750); schreiben kann dort nur root |
| Gruppe `scanview-jobs` | Mitglied `scanview-import`; der Webdienst erhält sie nur über sein Drop-in | ohne Drop-in kein Zugriff | — |
| `/srv/scanview/jobs` | `root:scanview-jobs` 3770 (setgid + sticky: keiner tauscht `jobs.db` aus) | schreibt `jobs.db` (+ `-wal`/`-shm`) | schreibt `jobs.db` |
| `jobs.db` | `root:scanview-jobs` 0660 | Aufträge einreihen, Löschwunsch | abarbeiten, Herzschlag |
| `/srv/scanview/berichte` | `scanview-import:scanview-jobs` 2750 (setgid) | nur lesen | schreibt (Ordner 0750, Dateien 0640) und löscht |
| `/srv/scanview/state`, `/srv/scanview/eingang` | wie bisher | wie bisher | unsichtbar |

Webdienst und Sicherung bekommen Drop-ins (`scanview-server.service.d/joblaeufer.conf`,
`scanview-backup.service.d/joblaeufer.conf`), ihre Units bleiben unverändert. Jeder Auftrag ist
eine transiente Unit im User-Manager von `scanview-import`; der Worker erreicht ihn über
`/run/user/<uid>/bus` (Drop-in `scanview-import-worker.service.d/laufzeit.conf` mit der uid) und hat
selbst kein IP-Netz. Die RAM-Grenze aller Aufträge zusammen steht deshalb auf `user@<uid>.service`
(`SCANVIEW_JOBS_RAM_GB` + 256 MB für den User-Manager, ohne Swap), nicht in der Worker-Unit.

**Gesundheit:** `curl -s http://127.0.0.1:8803/api/gesundheit` zeigt bei eingeschaltetem Jobläufer
das Feld `worker`: `aktiv` (Herzschlag frisch), `still` (Herzschlag zu alt — Dienst hängt oder ist
beendet) oder `aus` (nie gestartet bzw. Auftragsdatenbank nicht lesbar). Bei `still` oder `aus`:
`systemctl status scanview-import-worker` und `journalctl -u scanview-import-worker`. Ein
gescheiterter Selbsttest (Isolation greift nicht) beendet den Dienst ohne Neustart; erst die Ursache
beheben, dann `systemctl restart scanview-import-worker`.

**„Isolation greift nicht: netzraum“:** Jeder Auftrag braucht einen eigenen Netz-Namensraum
(`PrivateNetwork=yes`). Darf der User-Manager keinen anlegen, lässt systemd die Property still weg
(Journal des Nutzers: „PrivateNetwork=yes is configured, but network namespace setup not permitted,
proceeding without“), und der Auftrag sähe Netz, LAN und Loopback des Hosts. Das prüft der Worker
zweimal: beim Start im Selbsttest (Dienst endet mit Exit 3, die Meldung nennt die gefundenen
Geräte) und vor jedem Auftrag in dessen Unit, bevor das Werkzeug startet (Auftrag scheitert mit
„Isolation greift nicht (kein eigener Netz-Namensraum) …“, die Geräte stehen im Journal des
Workers). Als eigen gilt der Namensraum nur, wenn `/proc/self/net/dev` und `/sys/class/net` darin
übereinstimmen, `lo` enthalten und sonst nur Fallback-Tunnel des Kernels (`tunl0`, `gre0`,
`gretap0`, `erspan0`, `sit0`, `ip6tnl0`, `ip6gre0`, `ip6gretap0`, `ip6erspan0`, `ip_vti0`,
`ip6_vti0`). Auswege:

- Unprivilegierte User-Namensräume zulassen. Zu prüfen, soweit vorhanden:
  `sysctl user.max_user_namespaces` (größer als 0), `kernel.unprivileged_userns_clone` (`1`) und
  `kernel.apparmor_restrict_unprivileged_userns` (`0`, oder ein AppArmor-Profil erlaubt es).
  Dauerhaft per Datei in `/etc/sysctl.d/`.
- Stehen in der Meldung neben `lo` nur Tunnelgeräte, die ein geladenes Kernel-Modul in jedem
  neuen Namensraum anlegt: `sysctl -w net.core.fb_tunnels_only_for_init_net=1` (dauerhaft in
  `/etc/sysctl.d/`) legt Fallback-Tunnel nur noch im Namensraum des Hosts an; neue
  Namensräume enthalten dann nur `lo`.

Danach `systemctl restart scanview-import-worker`; `journalctl -u scanview-import-worker` zeigt
„Selbsttest bestanden“.

**Ausschalten:** `SCANVIEW_JOBLAEUFER=0` und `einrichten.sh` erneut: Der Dienst wird angehalten,
Unit, Drop-ins und Linger entfernt; die Auswertungsrouten antworten wieder 404. Nutzer,
Auftragsdatenbank und Berichte bleiben liegen; sie zu löschen ist ein bewusster eigener Schritt
(Berichte können Ort und Lage eines Projekts nennen).

### Punktwolken importieren: PDAL-Umgebung

Neue Projekte aus einer Punktwolke (LAS, LAZ, E57; Auftragstyp `neu_wolke`) rechnet der Worker
mit PDAL 2.10.2 und untwine 1.5.1 — **ohne Docker**: `einrichten.sh` installiert dafür bei
`SCANVIEW_IMPORT=1` eine gelockte conda-forge-Umgebung nach `/opt/scanview/pdal`
(`import/pdal-umgebung/pixi.lock`, SHA-256 je Paket, rund 300 MB). Gebaut wird als `nobody`
direkt am Zielort, danach gehört alles root; Aufträge starten `pdal` und `untwine` nur als
Prozess im gesperrten Auftrag ohne Netz. Den Ort nennt der Drop-in
`scanview-import-worker.service.d/import.conf` (`SCANVIEW_PDAL_UMGEBUNG`, nicht in der
Umgebungsdatei setzen).

**Voraussetzung:** `pixi` im `PATH` von root, bewusst installiert wie `uv` — gepinnte Version mit
Prüfsumme, mindestens 0.82.0 (steht als `requires-pixi` in `pixi.toml`), z. B.:

```sh
curl -fsSLo /usr/local/bin/pixi \
  https://github.com/prefix-dev/pixi/releases/download/v0.82.0/pixi-x86_64-unknown-linux-musl
echo "1dff1db704884f078c44b4c7fb3c5bc6f946fc3d1fa679edf214ad79187a9c64  /usr/local/bin/pixi" \
  | sha256sum -c && chmod 0755 /usr/local/bin/pixi
```

Die Prüfsumme ist das SHA-256, das GitHub für dieses Release-Asset angibt (Feld `digest` von
`GET /repos/prefix-dev/pixi/releases/tags/v0.82.0`, nachgesehen am 05.11.2026). Wer eine andere
Version installiert, nimmt deren Prüfsumme von derselben Stelle.

Beim Einrichten lädt pixi die Pakete einmal von conda-forge (Netz nur in diesem Schritt) und bricht
ab, wenn eine Prüfsumme nicht zum Lock passt; dann startet der Jobläufer nicht.

**Lizenzen:** Die Umgebung enthält neben permissiven Paketen GPL-Programme und -Bibliotheken
(untwine, librttopo, readline) und MPL-1.1 (libspatialite, freexl). Sie laufen ausschließlich als
eigene Prozesse; siteBits linkt und importiert nichts davon. Version, Build, Prüfsumme sowie Rezept und
Upstream-Quelle jedes Pakets stehen in `import/pdal-umgebung/quellen.json` (Übersicht in
[THIRD_PARTY](../THIRD_PARTY.md), Abschnitt `import/pdal-umgebung`). Die vollständigen Lizenztexte
erzeugt `einrichten.sh` beim Einrichten aus den installierten Paketen als
`/opt/scanview/pdal/LIZENZEN.txt`; gelingt das nicht, bricht `einrichten.sh` ab und startet den
Jobläufer nicht. Geprüft wird das nur bei diesem Durchlauf, nicht beim Start eines Auftrags: Wer
die Datei danach löscht, bemerkt es erst beim nächsten `einrichten.sh`. Wer die Umgebung
weitergibt, gibt diese Beilage mit.

**Budget:** `neu_wolke` rechnet mit 4 GB Arbeitsspeicher, höchstens 6 Stunden und bis zu 512
Prozessen/Threads (untwine startet je Kern Threads); vor dem Start müssen frei sein: Reserve plus
das Sechsfache der Quelldatei (gemessen: 5,1-GB-LAZ mit 340 Mio. Punkten auf 16 Kernen — Umwandeln
41 min, Prüfen 14 min, Arbeitsordner bis 28,9 GB). Mit `SCANVIEW_IMPORT=1` verlangt `einrichten.sh`
`SCANVIEW_JOBS_RAM_GB` ≥ 4 (alle Importaufträge rechnen mit 4 GB), der Host braucht also mindestens
5 GB Arbeitsspeicher; kleinere Hosts können neue Projekte nicht importieren.

## Panoramen und Fotos freigeben

Personen auf Panoramen und Baustellenfotos sehen Betrachter und Rückmelder erst nach einer Freigabe
in den Projekt-Einstellungen („Freigabe von Panoramen und Fotos“). Die Freigabe gilt genau für die
Dateien, die beim Freigeben vorlagen: Der Server speichert Pfad und SHA-256 jeder Datei. Wer danach
ein Bild austauscht (oder neu importiert), muss neu freigeben; bis dahin ist die geänderte Datei für
Betrachter gesperrt. Original- und Sicherungsordner im Paket (`panos.alt/`, `fotos-alt/` …) sind
für sie nie sichtbar — trotzdem gehören unanonymisierte Originale **nicht** ins Paketverzeichnis,
sondern an einen eigenen Ort mit Löschfrist.

- **Panoramen mit geprüfter Anonymisierung:** `scanview-import panos-kameras --anonymisiert
  <manifest.json>` (siehe `import/README.md`), danach im Portal „freigeben (anonymisiert)“.
- **Ohne Personen** (Altbestand, Innenräume ohne Menschen): ein Admin erklärt die Ebene als
  „personenfrei“. Die Erklärung steht mit Namen im Verlauf.
- **Altpakete ohne Anonymisierungsblock** sind ab 0.12.5 gesperrt, bis sie freigegeben sind: Das
  Update (Migration 0021) schaltet „Panoramen nur freigegeben zeigen“ für jedes Projekt ein, auch
  für Projekte, die nie eingerichtet wurden. Die Projektleitung kann den Schalter bewusst
  abschalten; das steht im Verlauf, und das Portal zeigt dann eine Warnung. Fotos waren schon vorher gesperrt; eine Freigabe
  über `images.json` allein gilt nicht.
- **Betreiberhinweis zum Update auf 0.12.5:** Bestandsprojekte zeigen Panoramen ohne Freigabe nicht
  mehr an Betrachter und Rückmelder. Wer das nicht will, gibt die Panoramen **vor** dem Update frei
  (nach Durchsicht bzw. Anonymisierung). Gast-Links betrifft das nicht: Sie liefern nie Panoramen
  oder Fotos.
- „Dateien prüfen“ hasht alle freigegebenen Dateien (Sekunden je GB) und zeigt, ob welche seit der
  Freigabe verändert wurden. Das Ergebnis bleibt mit Zeitpunkt gespeichert.
- **Orthofotos der 2D-Ansichten** (experimentell, Kacheln unter `orthofotos/`) sind gesperrt wie
  Fotos, bis sie freigegeben sind (Zeile „Orthofotos (2D-Ansichten)“). Der Import schreibt keinen
  Anonymisierungsblock: Nach Durchsicht erklärt ein Admin sie als „personenfrei“. Ein später
  hinzugefügtes Orthofoto braucht „zurücknehmen“ und neu „freigeben“. Pläne sind nicht gegatet.
- **Nicht gegatet** sind Punktwolke (RGB/Intensität), Mesh-Texturen und die Draufsicht der
  Minikarte. Vor dem Teilen von Daten aus dem öffentlichen Raum diese Ebenen an den Stellen mit
  Passanten selbst ansehen (Sichtprüfung, Betreiberpflicht; Einzelheiten in `fotos.md`,
  „Was das Tor nicht abdeckt“).

## Fotos und PDFs am Befund-Faden (optional)

Ab Werk aus. Setze `SCANVIEW_ANHAENGE` für Webdienst und Import-Worker auf denselben absoluten
Pfad außerhalb von `SCANVIEW_DATA`, zum Beispiel `/srv/scanview/anhaenge`. Ohne diesen Wert sind
die Anhang-Routen nicht verfügbar (404). Voraussetzung ist der eingerichtete Jobläufer mit
`SCANVIEW_JOBS_DB`, `SCANVIEW_BERICHTE`, `SCANVIEW_DATA` und `SCANVIEW_IMPORT_BIN`; seine
Import-Umgebung muss den Befehl `scanview-import anhang-bereinigen` einschließlich Pillow enthalten.
Ein Upload-Import mit `SCANVIEW_IMPORT=1` ist dafür nicht nötig.

Die Einrichtung erfolgt von Hand; `einrichten.sh` richtet die Anhang-Ablage noch nicht ein:

1. Lege die Wurzel root-eigen und für `scanview-jobs` durchsuchbar an (0750). Darunter braucht
   `eingang` den Eigentümer `scanview:scanview-jobs`, `geprueft` den Eigentümer
   `scanview-import:scanview-jobs`, jeweils Modus 2750. `ablage` gehört
   `scanview:scanview` mit Modus 0750. Der Webdienst schreibt Eingang und Ablage und liest die
   geprüfte Ausgabe; der Worker liest den Eingang und schreibt ausschließlich unter `geprueft`.
2. Trage `SCANVIEW_ANHAENGE=/srv/scanview/anhaenge` in
   `/etc/scanview/scanview-server.env` ein, die auch der Worker liest. Optional begrenzt
   `SCANVIEW_ANHAENGE_QUOTE_MB` die Ablage je Projekt (Standard **2048 MB**, ganze Zahl ab 1).
   Die Quote zählt bereite und noch geprüfte Anhänge; vor jedem Upload müssen zusätzlich
   20 MB frei in der Quote sein. Höchstens **50 Anhänge je Befund**, je Datei **20 MB**;
   die Ablage hält 10 Prozent Plattenreserve frei.
3. Ergänze die vorhandenen systemd-Drop-ins: Webdienst mit `SupplementaryGroups=scanview-jobs`,
   `ReadWritePaths=/srv/scanview/anhaenge/eingang /srv/scanview/anhaenge/ablage` und
   `ReadOnlyPaths=/srv/scanview/anhaenge/geprueft`; Worker mit
   `ReadOnlyPaths=/srv/scanview/anhaenge/eingang` und
   `ReadWritePaths=/srv/scanview/anhaenge/geprueft`. Der Pfad liegt außerhalb der Paketwurzel
   und wird niemals direkt von Caddy ausgeliefert. Verwende die aktuelle Caddy-Konfiguration,
   die den rohen Uploadkörper dieser Route gesondert auf 21 MiB begrenzt. Der Webdienst
   erzwingt selbst die 20-MiB-Grenze.
4. Lade systemd neu und starte Webdienst und Worker neu. Prüfe danach im Browser mit einem
   synthetischen Foto den Übergang von „in Prüfung“ zum Bild und ein PDF als Download.
   Bei Ablehnung zeigt der Faden die Fehlermeldung. Ein Lesekonto darf nichts hochladen,
   ein Gast-Link darf keinen Anhang erreichen.

Die Worker-Umgebung bleibt ohne Netz. Jeder Bildauftrag setzt `OPENBLAS_NUM_THREADS=1`,
`OMP_NUM_THREADS=1` und `MKL_NUM_THREADS=1`, damit Bibliotheken nicht die Prozessgrenze durch
zusätzliche Threads verbrauchen. Diese Werte setzt der Worker selbst im isolierten Auftrag;
Budget: 512 MB, 60 Sekunden, 8 Prozesse. Für die Neukodierung wurde eine Speicherspitze von
324,5 MB für 40 Megapixel protokolliert (gedreht 353,6 MB, Stand `5bea336`);
diese Einzelmessungen ersetzen nicht die Grenze. Bilder werden zu JPEG ohne
EXIF/GPS und Geräte- oder Personennamen in den Metadaten, PDFs bleiben unverändert und werden
nur als Download mit dem Hinweis „PDF aus externer Quelle“ angeboten. Personen in Bildpixeln
werden dadurch nicht anonymisiert.

**Löschverhalten:** Bereite Anhänge haben keine automatische Altersfrist. Zieht der Verfasser
seinen Eintrag zurück, wird die Datei sofort entfernt, sofern kein anderer aktiver Anhang im
selben Projekt denselben Hash nutzt. Der Protokolleintrag bleibt. Bei erfolgreicher Übernahme
wird das Original im Eingang entfernt; bei fehlgeschlagenen Aufträgen geschieht dies beim
nächsten Abgleich durch einen Faden-/Anhangabruf. Nicht übernommene geprüfte Worker-Ausgaben
unter `geprueft` räumt der Worker nach **7 Tagen** auf. Das Löschen eines Befunds sperrt den
Zugriff sofort, löscht aber nicht automatisch alle zugehörigen Anhang-Dateien. Plane daher die
Aufbewahrung und Sicherung der Ablage mit der Projektdatenbank gemeinsam; eine allgemeine
Löschfrist für Originale im Eingang oder bereite Dateien ist nicht implementiert. Sicherungskopien
und Dateisystemreste haben die Aufbewahrung des Betreibers.

## Dokumentablage je Projekt (experimentell)

Projektleitung und Admins legen Pläne und Zeichnungen (PDF, DXF, DWG, PNG, JPEG, höchstens
**200 MB** je Datei) an einem Projekt ab; alle Projektbeteiligten laden sie herunter. Die
API-Routen unter `/api/v1/projekte/{id}/dokumente` sind **experimentell** (OpenAPI
`x-stabilitaet: experimentell`) und können sich auch nach 1.0 ändern. Bedienung im Portal (Seite „Dokumente“
je Projekt, Menüpunkt „Dokumente“ in der 3D-Ansicht) und Rechte: [Dokumentablage](dokumente.md).

Die Ablage ist immer an und braucht **keinen Jobläufer** und kein `SCANVIEW_ANHAENGE`. Der
Webdienst legt die Dateien selbst unter `/srv/scanview/state/dokumente/<projekt>/<sha256>.<endung>`
ab (bei einer benannten Instanz unter `/srv/scanview-<name>/state/dokumente/`), Ordner 0700,
Dateien 0600, Eigentümer `scanview`. Der Ordner entsteht beim ersten Ablegen im vorhandenen
Zustandsordner, den die Unit schon beschreiben darf (`ReadWritePaths`); `einrichten.sh` und die
Units ändern sich dafür nicht. Optional begrenzt `SCANVIEW_DOKUMENTE_QUOTE_MB` die Ablage je
Projekt (Standard **5120 MB**, ganze Zahl ab 1); höchstens 500 Dokumente je Projekt; vor jedem
Empfang müssen 200 MB plus 10 Prozent der Platte (höchstens 10 GiB) frei sein, und während des
Schreibens prüft der Dienst je Block, dass die Reserve (10 Prozent, höchstens 10 GiB) nicht
unterschritten wird — sonst bricht er mit 507 ab und löscht den Eingang. Je Instanz laufen
höchstens **2 Uploads gleichzeitig**; ein dritter bekommt 429 (`zu_viele_anfragen`) und kann
gleich wiederholt werden. Reste abgebrochener Uploads (`.eingang-*`, `.entfernt-*`, älter als eine
Stunde) räumt der Dienst beim Start und vor jedem Upload auf.

Der Webdienst prüft nur die Signatur der Kopfbytes und verändert nichts: Bilder behalten ihre
Metadaten (EXIF, GPS), PDFs ihren Inhalt. Ausgeliefert wird jede Datei nur als Download.

**Caddy-Zweig der Dokumentablage:** `@dokument_upload` begrenzt den rohen Körper von
`POST /api/v1/projekte/<id>/dokumente` auf 201 MiB und nimmt ihn aus der allgemeinen
1-MB-Grenze heraus. Eine geprüfte Skriptkopie ab 0.14.0 übernimmt diesen Zweig automatisch für Standard- und benannte
Instanzen, einschließlich Sicherung, Validierung mit der Unit-Umgebung, Reload und Rückweg
([„Aktualisieren“](#aktualisieren), Schritt 4). Bei `SCANVIEW_CADDY=0` oder ohne aktive lokale
Caddy-Unit bleibt die Übernahme am tatsächlichen Caddy-Host Betreiberschritt; der Installer
zeigt den Diff. Mit einer älteren Skriptkopie gilt der Handschritt unter
[„Update von Versionen vor 0.14.0“](#update-von-versionen-vor-0140). Ein altes Snippet antwortet auf Dokumente über 1 MB mit einem leeren 413,
und das Portal meldet „Caddy-Grenze nicht ausgerollt – Betreiberhinweis“.

- **Abnahme:** `deploy/platform/test/caddy-pruefen.sh` mit `DOKUMENT_LEITUNG=1` und der Sitzung
  einer Projektleitung oder eines Admins von `PROJEKT` (Prüfpunkt 9h): 1,1 MB Nullbytes müssen
  den Dienst erreichen (415, nichts wird abgelegt); ein leeres 413 heißt, der Zweig fehlt noch.

Kommandozeile für Betreiber (als Dienstnutzer, siehe `sv` oben; Kanal `cli` im Verlauf):

```bash
sv dokument-ablegen --projekt <id> --datei /pfad/zum/plan.pdf [--titel "Grundriss EG"]
sv dokument-entfernen --projekt <id> --dokument <32-stellige-id>
```

Die Datei muss für den Dienstnutzer lesbar sein; Symlinks werden nicht gelesen.

**Löschverhalten und Sicherung:** Entfernen ist weich: Die Zeile (Titel, Typ, Größe, SHA-256,
Konto, Zeiten) bleibt als Nachweis, die Datei wird sofort gelöscht, sofern kein anderes nicht
entferntes Dokument desselben Projekts denselben Hash nutzt. Eine Altersfrist gibt es nicht. Die
tägliche Sicherung (`scanview-backup`) enthält **nur die Datenbank**, nicht die Dateien: den Ordner
`state/dokumente` in die Sicherung des Hosts aufnehmen.

## E-Mail-Benachrichtigung (optional)

Ab Werk aus. Beteiligte, die in ihren Einstellungen einwilligen und ihre Adresse bestätigen,
bekommen bei Neuem an ihren Befunden (Kommentar, Link, Status, Zuständigkeit) eine kurze Mail:
nur die Art des Ereignisses und Links, **keine** Projektnamen, Titel, Texte oder Koordinaten.
Geantwortet wird im Browser; Antworten auf die Mail kommen nicht an. Entscheidung: ADR 0017.

Der Webdienst bleibt ohne Netz. Er legt fertige Nachrichten in ein Spool-Verzeichnis; versendet
werden sie vom eigenen Dienst `scanview-post` (eigener Nutzer, keine Datenbank). `einrichten.sh`
richtet ihn noch nicht ein — die Schritte von Hand:

1. Nutzer und Ordner (Gruppen trennen die Richtungen):

   ```bash
   sudo useradd --system --no-create-home --shell /usr/sbin/nologin scanview-post
   sudo install -d -o root -g root -m 0755 /srv/scanview/post
   sudo install -d -o scanview -g scanview-post -m 2750 /srv/scanview/post/ausgang
   sudo install -d -o scanview-post -g scanview -m 2750 /srv/scanview/post/erledigt
   ```
2. Webdienst: in `/etc/scanview/scanview-server.env` `SCANVIEW_POST=/srv/scanview/post` und
   `SCANVIEW_POST_ABSENDER=benachrichtigung@<domain>`; Drop-in
   `deploy/platform/scanview-server.service.d/post.conf.beispiel` als
   `/etc/systemd/system/scanview-server.service.d/post.conf` installieren.
3. Postdienst: `deploy/platform/scanview-post.env.beispiel` nach `/etc/scanview/scanview-post.env`
   (root:scanview-post, 0640), SMTP-Host, Sicherheit (`tls` oder `starttls`), Benutzer und Absender
   eintragen. Das Passwort (Anwendungspasswort des Anbieters) in eine eigene Datei
   `/etc/scanview/scanview-post.passwort` mit Eigentümer `scanview-post` und Rechten **0600** — der
   Dienst startet nicht, wenn sie für andere lesbar ist. Nie ins Repository, nie in die
   Umgebungsdatei, nie in ein Ticket.
4. Netz: `deploy/platform/scanview-post.service` installieren. Die Unit hat ab Werk kein Netz;
   ein Drop-in `/etc/systemd/system/scanview-post.service.d/smtp.conf` gibt nur den SMTP-Server und
   den Resolver frei:

   ```ini
   [Service]
   IPAddressAllow=<IPv4 des SMTP-Servers> <IPv6 des SMTP-Servers> 127.0.0.53
   ```

   Ändert der Anbieter seine Adressen, stockt der Versand (Journal: „später erneut“), bis der Drop-in
   nachgezogen ist; nichts geht verloren.
5. `sudo systemctl daemon-reload && sudo systemctl restart scanview-server && sudo systemctl enable
   --now scanview-post`. Prüfen: im Portal in den Einstellungen „E-Mail bei Neuem …“ einschalten,
   die Bestätigungsmail muss ankommen (`journalctl -u scanview-post` zeigt nur ID, Zustand und
   SMTP-Code).
6. Absenderdomain: SPF, DKIM und DMARC nach Anleitung des Anbieters, sonst landen die Mails im Spam.

Projektleitungen können Mails im Projekt ganz ausschalten (Schalter „E-Mail-Benachrichtigungen“).
Grenzen: höchstens 10 Mails je Person und Stunde, eine je Befund in 15 Minuten.

**Datenschutz (für das Verzeichnis der Verarbeitungstätigkeiten des Betreibers):**

- Zweck: Benachrichtigung über Neues an Befunden, an denen die Person beteiligt ist. Rechtsgrundlage
  in der Regel Einwilligung; Widerruf jederzeit in den Einstellungen oder per Link in jeder Mail.
- Daten: die Konto-Adresse (wie bisher), dazu nur der SHA-256 der bestätigten Adresse mit Zeitpunkt,
  Abbestellungen je Befund, Mail-Ausgang ohne Text (Konto, Projekt, Befund, Ereignisart, Zustand,
  Zeiten). „Konto löschen (DSGVO)“ entfernt all das.
- Löschfristen: Ausgangszeilen nach 91 Tagen automatisch; Spool-Dateien, sobald der Postdienst das
  Ergebnis gemeldet hat; Ergebnisdateien nach 30 Tagen; Einwilligung und Abbestellungen bis zum
  Anonymisieren des Kontos (Ausschalten beendet den Versand sofort).
- Empfänger: der SMTP-Anbieter des Betreibers (Auftragsverarbeitung prüfen) und das Postfach der
  Person. Projektinhalte gehen nicht mit.

## Git-Export der Bearbeitungen (optional)

Ab Werk aus. `SCANVIEW_GIT_EXPORT=1` in der Umgebungsdatei und erneutes `einrichten.sh` schalten
ihn ein (`scanview-git-export.timer`, alle 5 Minuten): Je Projekt entsteht unter
`/srv/scanview/state/git/<projekt>/` ein Repository mit Metadaten, Merkpunkten und Messungen,
jede Bearbeitung ein Commit. Autoren erscheinen pseudonym (`Nutzer <id>`), Klarnamen nur, wenn
die Person es in ihrem Konto eingeschaltet hat. Punktwolken und Pakete gehen nie ins Git.
Befund-Fäden stehen unter `faeden/<befund>/<schluessel>.json` — **vollständig**, auch interne
Einträge und (in der Historie) der Ursprungstext zurückgezogener Kommentare. Das Repository ist
Sache des Betreibers; wer darauf Zugriff bekommt, sieht alles.

```bash
sv git-export                     # alle Projekte, nur lokal
sv git-export --projekt <projekt> # ein Projekt
```

### Push an ein Git-Ziel

Die Unit `scanview-git-export.service` ist wie die Sicherung **ohne Netz** gehärtet
(`PrivateNetwork=yes`, nur `AF_UNIX`). Gepusht wird erst, wenn `SCANVIEW_GIT_REMOTE` gesetzt ist;
ohne die folgende Netzfreigabe scheitert der Push dann bei jedem Lauf laut (Unit „failed“),
statt still nichts zu tun.

1. **SSH-Schlüssel des Dienstes** anlegen — nie im Repository, nie in der Umgebungsdatei:

   ```bash
   sudo -u scanview install -d -m 0700 /srv/scanview/state/git-ssh
   sudo -u scanview ssh-keygen -t ed25519 -N '' -f /srv/scanview/state/git-ssh/id_ed25519
   ```

   `known_hosts` in demselben Ordner mit dem geprüften Host-Schlüssel des Git-Servers füllen und
   den öffentlichen Schlüssel dort als Deploy-Key mit Schreibrecht nur auf die Export-Repositorys
   hinterlegen. Der Dienst liest den Schlüssel von diesem Pfad (das Heimatverzeichnis des
   Dienstnutzers ist `/nonexistent`); die Unit darf nur unter `/srv/scanview/state` lesen und
   schreiben.
2. **Umgebungsdatei:** `SCANVIEW_GIT_REMOTE=ssh://git@git.example.org/scanview/{projekt}.git`
   und `GIT_SSH_COMMAND` mit `-i /srv/scanview/state/git-ssh/id_ed25519 -o IdentitiesOnly=yes
   -o UserKnownHostsFile=/srv/scanview/state/git-ssh/known_hosts -o StrictHostKeyChecking=yes
   -o BatchMode=yes` (Vorlage in `scanview-server.env.beispiel`). Zugangsdaten nie in die URL.
3. **Netz nur für diese Unit freigeben** — Drop-in per `sudo systemctl edit
   scanview-git-export.service`:

   ```ini
   [Service]
   PrivateNetwork=no
   RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6
   # Nur der Git-Host, sonst nichts (der Dienst liest die ganze Datenbank):
   IPAddressDeny=any
   IPAddressAllow=<IP des Git-Hosts>
   ```

   **Namensauflösung:** `IPAddressDeny=any` sperrt auch DNS und Loopback. Mit einem Hostnamen in
   `SCANVIEW_GIT_REMOTE` muss deshalb zusätzlich der Resolver erlaubt werden
   (`IPAddressAllow=<IP des Git-Hosts> <IP des Resolvers>`; bei systemd-resolved `127.0.0.53`,
   also `… localhost`), **oder** der Remote wird per IP angegeben bzw. der Name über
   `/etc/hosts` aufgelöst (dann in `GIT_SSH_COMMAND` zusätzlich `-o HostKeyAlias=<name>`, damit
   die Host-Schlüssel-Prüfung weiter greift). Ohne eins davon scheitert der Push mit einem
   Namensauflösungsfehler.

Die Remote-URL landet nie in `.git/config`; Fehlermeldungen zeigen sie ohne Benutzer und
Passwort. Die Begrenzung auf den Git-Host ist eine Aufgabe des Betreibers: Die Unit öffnet das
Netz nur mit diesem Drop-in, und das Drop-in bestimmt, welche Adressen erreichbar sind.
