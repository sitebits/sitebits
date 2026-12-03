# 2D-Ansichten: Orthofotos und Pläne

> **Experimentell.** Format, Seite und API-Felder können sich bis 1.1 ändern.

Neben dem 3D-Modell kann ein Projekt flache Bilder enthalten: **Orthofotos** (senkrechte Luftbilder) und
**Pläne** (gescannte oder gerenderte Zeichnungen). Sie öffnen sich auf einer eigenen Seite, nicht im 3D-Viewer.

## Öffnen

- **Projektkarte im Portal:** Link „2D-Ansichten“. Er erscheint nur, wenn das Paket welche enthält.
- **3D-Viewer:** Menü „Fenster“, Eintrag „2D-Ansichten (Anzahl)“.
- **Direkt:** `/plan?p=<projekt>`. Die Adresse merkt sich Blatt, Bildmitte und Zoom im Hash, zum Beispiel
  `/plan?p=beispiel#b=eg&x=1500&y=1000&z=3` (x/y in Bildpixeln von links oben, z = Zoomstufe). So lässt sich
  eine Stelle als Link weitergeben.

Sehen darf die Seite jede Rolle im Projekt. Gäste eines Nur-Lese-Links bekommen 2D-Ansichten nie.

## Bedienen

| Was | Maus/Touch | Tastatur |
|---|---|---|
| Blatt wählen | Eintrag in der Liste „Blätter“ | Tab zur Liste, Enter |
| Verschieben | ziehen | Karte mit Tab fokussieren, Pfeiltasten |
| Zoomen | Mausrad, Doppelklick, zwei Finger | `+` und `-` auf der Karte, oder Knöpfe „Vergrößern“/„Verkleinern“ |
| Ganzes Blatt | Knopf „Ganzes Blatt“ | Knopf „Ganzes Blatt“ |

Die Bewegung ist abgeschaltet, wenn das System „Bewegung reduzieren“ meldet.

## Maßstab

Unter der Karte steht eine Maßstabsleiste. Sie rechnet mit dem Wert, den der Datenaufbereiter beim Import angegeben
hat: Bildpixel je Meter oder Planmaßstab mit Scanauflösung (zum Beispiel 1:100 bei 300 dpi). Die Blätter haben in dieser
Stufe **keine Georeferenz**. Deshalb steht unter der Leiste **„Modellmaß, vorläufig“** und woher der Wert kommt. Für
Nachweise taugt das nicht; dafür bleibt die Messung im 3D-Modell. Ohne hinterlegten Wert zeigt die Seite keine Leiste.

## Für Agenten

`paket_lesen` (API `GET /projekte/{pid}/paket`, Feld `ansichten2d`) listet die Blätter mit Titel, Art, Größe und
Maßstab. `projekte_auflisten`/`projekt_lesen` melden mit `ansichten2d: true`, dass es welche gibt. Die Bilder selbst
gibt es nur im Browser (Paketdateien sind für API-Tokens gesperrt). Einen Deep-Link wie oben kann ein Agent bauen und
einem Menschen geben. Einzelheiten: [KI-Parität](../ki-paritaet.md).

## Für Betreiber

- Erzeugen: `scanview-import ansicht2d-hinzufuegen` beim Datenaufbereiter (siehe `import/README.md`). Die Blätter kommen
  mit dem Paket auf den Host. Auf dem Host läuft dafür nichts.
- Die Seite `/plan` braucht den Zweig `handle /plan` aus `deploy/platform/scanview.caddy` (eigene, strenge
  Content-Security-Policy: keine Worker, kein WASM, kein Inline-Style). Das Caddy-Snippet erneuert der Betreiber nach
  dem Update von Hand: Standardinstanz `/etc/caddy/scanview.caddy`, benannte Instanz neu gerendert mit
  `instanz_rendern.py` nach `/etc/caddy/scanview-<name>.caddy` ([Betriebsanleitung](betrieb.md)). Fehlt der Zweig,
  zeigt `/plan` einen Betreiberhinweis statt der Karte.
- Orthofotos liegen hinter der Freigabe wie Fotos (F20): Betrachter und Rückmelder sehen sie erst nach der Freigabe in
  den Projekt-Einstellungen (heute nur als „personenfrei“ durch einen Admin), bis dahin steht das Blatt in der Liste
  als „noch nicht freigegeben“. Pläne sieht jede Rolle im Projekt. Die Freigabe gilt für die Kacheln, die beim
  Freigeben da waren: ein später hinzugefügtes Orthofoto erst nach Zurücknehmen und neuem Freigeben.

## Grenzen

- Keine Georeferenz, keine Messwerkzeuge, kein Overlay mit dem 3D-Modell (vorgesehen für 1.1).
- Kein Zusammenspiel mit der Einzelplatz-Auslieferung ohne Plattform (`deploy/nginx.conf`): Die Seite braucht eine
  Anmeldung.
