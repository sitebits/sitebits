# siteBits

[English](README.md) · **Deutsch**

Quelltext: [GitHub](https://github.com/sitebits/sitebits) · [Issues](https://github.com/sitebits/sitebits/issues) · [Releases](https://github.com/sitebits/sitebits/releases) · [Code-Karte](https://sitebits.de/de/code/)

**3D-Scans im Browser, auf dem eigenen Server.** siteBits öffnet Punktwolken, Meshes, Gaussian
Splats und Panoramen in jedem aktuellen Browser. Eingeladene messen, kommentieren und finden Pläne
und Dokumente direkt neben dem Modell. Scandaten werden einmal zu einem Projektpaket aufbereitet;
zum Ansehen braucht es keine Zusatzsoftware.

<p align="center"><img src="docs/public/bilder/readme/hero.webp" alt="Viewer mit einer Gartenlaube als Gaussian Splat, links das Ebenen-Panel"></p>
<p align="center"><sub>Eine Gartenlaube als Gaussian Splat. Das Ebenen-Panel schaltet zwischen Punktwolke, Mesh, Splat und Planmodell.</sub></p>

**Loslegen:** [Server einrichten](docs/public/betrieb.md) · [Scans importieren](import/README.md) · [Releases](https://github.com/sitebits/sitebits/releases)

## Was siteBits kann

<table>
<tr>
<td width="50%" valign="top"><img src="docs/public/bilder/readme/mesh-detail.webp" alt="Nahaufnahme einer vergoldeten Sonne auf einem texturierten Mesh"><br><b>Genau hinsehen.</b> Gekachelte Meshes laden nur, was die Ansicht braucht. So behält ein hochaufgelöstes Modell auch aus der Nähe seine Details.</td>
<td width="50%" valign="top"><img src="docs/public/bilder/readme/planmodell.webp" alt="Planmodell der Laube als hellblaue Ebene"><br><b>Mit dem Planmodell vergleichen.</b> Ein BIM- oder Planmodell ist eine eigene Ebene und deutlich als nicht messbar gekennzeichnet.</td>
</tr>
<tr>
<td width="50%" valign="top"><img src="docs/public/bilder/readme/messen.webp" alt="Strecke und Höhe am Mesh gemessen, jede Beschriftung mit Hinweis auf Modellmaß"><br><b>Ehrlich messen.</b> Strecke, Höhe, Fläche und Polylinie mit Fangen. Jeder Wert sagt, worauf er beruht, hier: Modellmaß, Maßstab nicht belegt.</td>
<td width="50%" valign="top"><img src="docs/public/bilder/readme/orthofoto.webp" alt="2D-Ansicht mit einem Orthofoto der Südansicht und Maßstabsleiste"><br><b>In 2D arbeiten.</b> Orthofotos und Planblätter mit Maßstabsleiste, einen Klick von der 3D-Ansicht entfernt (experimentell).</td>
</tr>
<tr>
<td width="50%" valign="top"><img src="docs/public/bilder/readme/standpunkte.webp" alt="Große Punktwolke eines Geländes von oben, Scan-Standpunkte als blaue Punkte"><br><b>Große Scans öffnen.</b> Hunderte Millionen Punkte mit Detailstufen. Die blauen Punkte sind Scan-Standpunkte.</td>
<td width="50%" valign="top"><img src="docs/public/bilder/readme/panorama.webp" alt="Kugelpanorama an einem Scan-Standpunkt auf einem zugewachsenen Weg"><br><b>Ins Panorama wechseln.</b> Auf einen Standpunkt springen, sich im Kugelfoto umsehen und zurück zur Punktwolke.</td>
</tr>
<tr>
<td width="50%" valign="top"><img src="docs/public/bilder/readme/portal.webp" alt="Portal mit zwei Projektkarten und ihren Aktionen"><br><b>Je Projekt einladen.</b> Konten per Einladung, Anmeldung per Passkey, Rollen je Projekt, Exporte und eine Mängelliste.</td>
<td width="50%" valign="top"><img src="docs/public/bilder/readme/dokumente.webp" alt="Dokumentablage eines Projekts mit Plänen als PDF und DXF"><br><b>Pläne beim Projekt ablegen.</b> PDF, DXF, DWG und Bilder je Projekt für alle Beteiligten (experimentell).</td>
</tr>
</table>

Bildschirmfotos: siteBits 0.13 mit zwei Beispielprojekten.

## Funktionen

- **Viewer:** Punktwolken im COPC-Format mit Detailstufen, texturierte und gekachelte Meshes,
  Gaussian Splats, ein Planmodell (BIM) als Ebene ohne Messen, Panoramen an den Scan-Standpunkten,
  Messen (Strecke, Höhe, Fläche, Polylinie) mit Fangen und einem Hinweis, worauf jeder Wert beruht,
  Merkpunkte mit Notizen, Sonne und Schatten für jedes Datum, Draufsicht und Minikarte.
- **VR-Vorschau (experimentell):** Mit `?xr=1` zeigen Browser mit WebXR „In VR ansehen“:
  Punktwolke, Mesh und Splats in 1:1 oder als Tischmodell 1:100, Teleport, Scan-Stationen und Messen,
  wobei die Zeigeunsicherheit je Eckpunkt festgehalten wird. Bisher nur im Immersive Web Emulator
  geprüft, noch nicht an einer echten Brille ([docs/public/vr.md](docs/public/vr.md)).
- **2D und Dokumente (experimentell):** Orthofotos und Planblätter mit Maßstabsleiste; eine
  Dokumentablage je Projekt für PDF, DXF, DWG, PNG und JPEG.
- **Plattform:** Konten nur per Einladung, Passkey-Anmeldung (Passwort als Rückfallweg), Rollen
  Betrachter, Rückmelder und Bearbeiter je Projekt, Nur-Lese-Links für Gäste, Verwaltung im Portal,
  Bearbeitungsverlauf, Export als CSV und JSON.
- **API und Werkzeuge:** REST-API unter `/api/v1/…` mit OpenAPI-Beschreibung, persönliche
  API-Tokens und ein MCP-Server, über den KI-Assistenten mit den Rechten des eigenen Kontos
  arbeiten können.
- **Import:** ein Kommandozeilenwerkzeug macht aus Punktwolken (E57, LAS/LAZ, PLY, PTS, XYZ),
  Kugelpanoramen, Meshes (OBJ, PLY, STL, glTF) und Gaussian Splats Projektpakete.

Bezeichner im Code (Pakete, Befehle, Umgebungsvariablen, Pfade) tragen weiter den Arbeitsnamen
`scanview`.

## Aufbau

```
Browser ──HTTPS──> Caddy ──┬─ /api, /auth ──────> scanview-server (Python, SQLite, nur Loopback)
                           ├─ /data/<projekt> ──> Zugriffsprüfung je Datei, dann Auslieferung
                           └─ Portal, Viewer ───> statisches Web-Bundle
MCP-Server (beim Nutzer) ──HTTPS + API-Token──> /api/v1
```

| Verzeichnis | Inhalt |
|---|---|
| `web/` | Viewer und Portal (TypeScript, Vite, Three.js/Giro3D) |
| `server/` | Plattform-Server (Python, FastAPI, SQLite) |
| `mcp-server/` | MCP-Server für KI-Assistenten (Python) |
| `deploy/platform/` | Einrichtung und Betrieb: systemd-Units, Caddy-Konfiguration, Skripte |
| `nachweise/` | Release-Kette: SBOM, Schwachstellen-Scan, Signatur, öffentlicher Export |
| `docs/` | [Architektur](docs/architektur.md) und [Entscheidungen](docs/entscheidungen/README.md) (ADR) |
| `docs/public/` | Produktdokumente (Sicherheit, Betrieb, Support, Release-Prozess) |

Einzelheiten zu Komponenten, Paketformat und Datenflüssen: [Architektur](docs/architektur.md);
Vertrauensgrenzen und Bedrohungen: [Sicherheitsarchitektur](docs/public/sicherheitsarchitektur.md);
Begründungen der tragenden Entscheidungen: [Entscheidungen](docs/entscheidungen/README.md).

## Schnellstart (Entwicklung)

<details>
<summary>Befehle: Viewer, Server, MCP-Server, Release-Kette</summary>

Voraussetzungen: Node.js ≥ 22.12 mit npm, Python 3.11 oder 3.12, [uv](https://docs.astral.sh/uv/).

```bash
# Viewer und Portal (von der Repo-Wurzel aus)
cd web
npm ci
npm run typecheck && npm run lint && npm test
npm run dev                      # http://localhost:5173

# Plattform-Server (zweites Terminal); Pakete unter <datenordner>/<projectId>/
cd server
uv sync --locked
uv run pytest
SCANVIEW_DATA=<datenordner> SCANVIEW_STATE=<zustandsordner> \
SCANVIEW_ORIGIN=http://localhost:5173 SCANVIEW_RP_ID=localhost \
  uv run scanview-server serve    # 127.0.0.1:8803, der Vite-Devserver leitet /api und /auth weiter
SCANVIEW_DATA=… SCANVIEW_STATE=… SCANVIEW_ORIGIN=… SCANVIEW_RP_ID=… \
  uv run scanview-server einladen --name Test --email test@example.org --admin

# MCP-Server und Nachweiskette (von der Repo-Wurzel aus)
(cd mcp-server && uv sync --locked && uv run pytest)
(cd nachweise && uv sync --locked && uv run pytest)
```

</details>

Punktwolken, Kugelpanoramen und Fotos importieren: [Import-Anleitung](import/README.md).

Mesh-Ebenen bedienen: [Ebenen, Rahmung und Grenzen](docs/public/mesh-ebenen.md).

Sonne und Schatten im Viewer und der Sonnenbericht: [Anleitung Sonne](docs/public/sonne.md).

Orthofotos und Pläne (experimentell): [2D-Ansichten](docs/public/ansichten-2d.md).

Einrichtung auf einem Server: [Betriebsanleitung](docs/public/betrieb.md).

## Angaben nach Anhang II des Cyber Resilience Act

| Angabe | |
|---|---|
| **Hersteller** | Stiebitz Souverain Systems UG (haftungsbeschränkt), Potsdam, Amtsgericht Potsdam HRB 42359 P. Die Postanschrift wird mit dem Inverkehrbringen ergänzt; bis dahin über die Kontaktstelle. |
| **Kontaktstelle für Schwachstellen** | security@sitebits.de, Meldeweg und Fristen in [`SECURITY.md`](SECURITY.md) |
| **Produkt** | siteBits, Version 0.14.1 (Viewer/Portal, Plattform-Server, MCP-Server tragen dieselbe Version; die installierte Version zeigt `GET /api/v1/version` angemeldeten Nutzern) |
| **Bestimmungsgemäße Verwendung** | Anzeige, Vermessung und gemeinsame Bearbeitung von Laserscan-Projekten im Browser auf einer selbst betriebenen Plattform, zugänglich nur für eingeladene Nutzer mit Recht auf das jeweilige Projekt |
| **Umgebung** | Linux-Server mit Caddy als Reverse Proxy und HTTPS; aktuelle Browser mit WebGL 2 und WebAssembly |
| **Sicherheitshinweise** | Nur über HTTPS betreiben; Härtung nach [Betriebsanleitung](docs/public/betrieb.md#härtung) umsetzen; Einladungslinks und API-Tokens nur über vertrauliche Kanäle weitergeben; API-Tokens mit dem kleinsten nötigen Umfang anlegen; beim MCP-Server gehen Werkzeugergebnisse an den Anbieter des Sprachmodells (Hinweise in `mcp-server/README.md`); Messwerte hängen von der Genauigkeit der Scandaten ab und ersetzen keine amtliche Vermessung |
| **Sicherheitsupdates** | kostenlos als Patch-Release der neuesten Minor-Version, signiert; Fristen und Upgradepfad in [Support und Patches](docs/public/support-und-patches.md), Hinweise je Version im [CHANGELOG](CHANGELOG.md) |
| **Supportende** | bis zur rechtlichen Einordnung: neueste Version, ohne Enddatum-Zusage; das Enddatum wird mit dem Inverkehrbringen festgelegt und hier genannt ([Support und Patches](docs/public/support-und-patches.md#supportzeitraum)) |
| **Software-Stückliste (SBOM)** | je Release und ausgeliefertem Artefakt im Format CycloneDX 1.6 nach BSI TR-03183-2 (`scanview-web-<version>.cdx.json`, `scanview-server-<version>.cdx.json`, `scanview-mcp-<version>.cdx.json`), veröffentlicht mit den Release-Artefakten |
| **Anleitungen** | Einrichtung, Aktualisierung, Sicherung, Löschen von Daten und Entfernen der Installation: [Betriebsanleitung](docs/public/betrieb.md) |
| **Rechtliche Einordnung** | [Anwendbarkeit](docs/public/anwendbarkeit.md), [Kontrollmatrix](docs/public/kontrollmatrix.md) |

## Sicherheit

Schwachstellen bitte vertraulich nach [`SECURITY.md`](SECURITY.md) melden. Wie Releases geprüft,
signiert und nachvollziehbar gemacht werden, beschreibt der
[Release-Prozess](docs/public/release.md); offene und behobene Befunde stehen im
[Befundregister](docs/public/befunde.md).
Antworten für Sicherheitsfragebögen von Auftraggebern, jeweils mit Beleg und offen benannten
Lücken: [Antwortvorlage](docs/public/sicherheitsfragebogen.md).

## Lizenz

Copyright © 2026 Stiebitz Souverain Systems UG (haftungsbeschränkt). Urheber: Andre Stiebitz.

siteBits steht unter der European Union Public Licence v. 1.2 (`EUPL-1.2`), siehe
[`LICENSE`](LICENSE). Wer siteBits oder eine geänderte Fassung weitergibt oder als Netzdienst
zugänglich macht, muss den Quelltext dieser Fassung bereitstellen (EUPL Art. 1 und 5). Lizenzen der Drittkomponenten:
[`docs/THIRD_PARTY.md`](docs/THIRD_PARTY.md). Hinweise zu Beiträgen:
[`CONTRIBUTING.md`](CONTRIBUTING.md).

**Herkunft und Reichweite der Rechte.** Der Code ist überwiegend mit KI-Werkzeugen unter menschlicher
Leitung entstanden. Andre Stiebitz hat die Ziele gesetzt, die Lösungen ausgewählt und angeordnet, die
Arbeit gesteuert und jede Änderung geprüft ([`AI-USAGE.md`](AI-USAGE.md)). Die Lizenz gilt, soweit am
Code Urheber- oder sonstige Schutzrechte bestehen.

**Unterstützung:** Abgesehen von den Sicherheitsupdates oben (Tabelle zum Cyber Resilience Act) sind
Hilfe, Fehlerbehebungen und neue Funktionen freiwillig; ein Anspruch darauf besteht nur, wenn er vertraglich
vereinbart ist.

```text
⣿⣿⣻⢽⢯⣯⢯⡷⣯⣻⡺⣝⡷⡽⣮⣳⣝⣮⣳⣝⢮⡳⣝⢮⡳⡵⣝⣽⢽⢽⢽⢽⡽⣽⣻⣻⣟⣟⣿⢿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣽⣽⢾⣽⣺⡵⣫⣞⢽⣽⢽⣝⡮⣗⡽⣪⣟⣿
⣿⣺⣯⣯⢷⣻⣽⢯⡷⣷⣻⣯⣿⣻⣗⣯⢾⣺⣞⡾⣽⣽⣺⣳⡽⣽⡺⡽⣯⣿⣽⣳⢿⣽⣯⣿⢿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣟⣷⣯⣿⣿⣽⣾⣽⡾⣾⣻⣽⣻
⣿⣿⣻⣾⡿⣯⣿⢿⣻⣿⣽⣾⣯⣷⣯⣿⣯⣿⣺⣯⣷⡿⣽⢷⣟⣷⣟⣿⣗⣯⣿⣿⣿⣷⣿⣽⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣻⣿⣯⣿⣳⣷⣿⣾
⣟⡷⡿⡿⡿⡿⡿⣿⢿⡷⡿⡿⢿⠿⠿⡟⡿⢟⢿⠿⠷⢿⠿⡿⢿⡻⡿⡻⠿⠿⠿⢿⠿⢿⠿⡿⡿⡿⡿⣿⢿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⣿⡿⡿⣿⡻⡿⡽⡿⡽⡯⣟⢿⢽⢯⢿⢽⡻⣞⢿
⡲⡪⡺⡲⡕⡗⡟⡞⡼⡨⣊⢊⡂⢅⠑⠤⡁⡅⠕⡈⢌⠂⠅⢂⠂⠂⡌⡘⠸⠌⠮⡤⢬⢔⡴⣔⢴⢴⣼⣤⣑⣈⡂⡣⢓⠭⢣⢣⢑⢨⠐⡁⢒⢐⠨⠨⠀⢂⡁⣖⠼⡔⡎⡖⡕⡕⡖⢆⢇⢎⢖⢕
⠂⠕⠐⡐⢈⠂⡑⢈⠢⠑⡀⠂⠌⡂⠅⡁⠀⠠⠑⠄⠅⡂⢑⠠⠑⠁⠂⠄⠡⠈⠌⡘⠌⡊⠜⢘⠨⠪⠪⠪⢙⠕⠠⠂⠢⠡⠁⠊⠄⠡⠁⠂⠂⠀⡈⢀⢎⠣⡱⢘⠘⠌⡊⠔⠨⢂⠅⡑⠐⡐⠡⠁
⠀⠀⠁⠀⠀⠀⠀⠀⠀⠀⠀⠁⠀⠄⠀⠀⠁⠀⠀⠈⠀⠀⠀⠀⠈⠀⠀⠐⠀⠠⠀⠀⠀⡀⠈⠀⠈⠈⠈⠀⡀⠁⡁⠄⡢⠀⡂⡈⠀⡁⠀⠂⠆⠅⠊⡐⠠⠁⡐⠀⢈⠐⠀⠌⠐⠀⠠⠀⠀⠀⢀
⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠀⠐⠀⠐⠀⠁⠀⠀⠀⠄⠀⢁⠐⠀⠠⠀⠐⠈⢀
```

Bild: © 2026 André Stiebitz · [CC BY 4.0](LICENSES/CC-BY-4.0.txt) · [spleen/bilder/glienicker-see.txt](spleen/bilder/glienicker-see.txt)

> A map is not the territory it represents, but, if correct, it has a similar structure to the territory, which accounts for its usefulness.
>
> — Alfred Korzybski, Science and Sanity, 1933
