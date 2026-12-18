# Dokumentablage je Projekt (experimentell)

An jedem Projekt können Pläne und Zeichnungen liegen: Grundrisse, Schnitte, Lagepläne,
Fotos von Bestandsplänen. Die Ablage ist **neu und noch im Test**. Seite, API und Felder können
sich bis 1.0 ändern.

## Wer darf was

| Rolle | Liste sehen, herunterladen | Ablegen, entfernen |
|---|---|---|
| Betrachter, Rückmelder, Bearbeiter | ja | nein |
| Projektleitung, Admin | ja | ja |
| Gast eines Nur-Lese-Links | nein | nein |

Ein Token für KI-Agenten darf lesen, aber nichts ablegen oder entfernen. Der Server prüft jede
Anfrage selbst, die Seite blendet nur aus, was die eigene Rolle nicht darf.

## Bedienung

- **Öffnen:** auf der Projektkarte im Portal der Link „Dokumente“, in der 3D-Ansicht im Menü
  „Fenster“ der Punkt „Dokumente“ (nur angemeldet, nicht in der Gast-Ansicht).
- **Liste:** je Dokument Titel, Name der Datei, Art, Größe, Datum und wer es abgelegt hat,
  neueste zuerst. „Betreiber (Kommandozeile)“ heißt: abgelegt über die Kommandozeile des Servers.
- **Herunterladen:** Jede Datei gibt es nur als Download. Das Portal zeigt keine Vorschau und
  bettet nichts ein, auch Bilder und PDFs nicht. Der Server liefert jede Datei als Anhang mit
  einer Sicherheitsrichtlinie, die Skripte darin nicht ausführt.
- **Ablegen** (Projektleitung, Admin): Datei wählen, optional einen Titel eingeben (sonst heißt es
  „Dokument“ mit einer kurzen Kennung, nie wie die Datei), „Hochladen“. Erlaubt sind PDF, DXF, DWG, PNG und JPEG bis **200 MB**. Der Server
  bestimmt die Art aus dem Inhalt der Datei, nicht aus Endung oder Dateityp des Browsers.
- **Entfernen** (Projektleitung, Admin): „Entfernen“ und bestätigen. Das Dokument verschwindet
  für alle; der Verlauf des Projekts behält den Eintrag mit Titel, Art, Größe und Prüfsumme.
  Wiederherstellen ist nicht vorgesehen, die Datei lässt sich nur neu ablegen.

## Datenschutz

Der Server speichert jede Datei **unverändert**. Fotos behalten ihre Metadaten, zum Beispiel
GPS-Koordinaten und Kameradaten, PDFs Autor und Inhalt. Wer das nicht weitergeben will, entfernt
die Metadaten vor dem Ablegen. Alle Projektbeteiligten können jede Datei herunterladen.

Ablegen und Entfernen stehen im Verlauf des Projekts (sichtbar für Projektleitung und Admins),
jedes Auflisten und Herunterladen im Lesezugriffsprotokoll.

## Barrierefreiheit

Formular und Liste sind per Tastatur bedienbar. Jedes Feld hat eine sichtbare Beschriftung,
Fehler und Rückmeldungen werden angesagt. Der Download-Link nennt für Hilfstechnik Titel, Art
und Größe, damit gleichlautende Links unterscheidbar bleiben. Die Inhalte der Dateien selbst
(Pläne als Bild oder Zeichnung) prüft siteBits nicht auf Barrierefreiheit.

## Für Agenten und Skripte

Die API liegt unter `/api/v1/projekte/{id}/dokumente` (experimentell, OpenAPI
`x-stabilitaet: experimentell`). Routen und Felder stehen in der [OpenAPI](api/openapi.json),
Client-Funktionen und MCP-Werkzeuge in `docs/ki-paritaet.md`.

## Für Betreiber

Ablage, Grenzen und Sicherung stehen in der
[Betriebsanleitung, Abschnitt „Dokumentablage“](betrieb.md#dokumentablage-je-projekt-experimentell).
Eine geprüfte Skriptkopie ab 0.14.0 übernimmt die Caddy-Grenze automatisch. Updates mit einer
älteren vorhandenen Skriptkopie (etwa 0.13.x) brauchen weiterhin den Handschritt unter
[„Update von Versionen vor 0.14.0“](betrieb.md#update-von-versionen-vor-0140); ebenso Fremd-Caddy.
Meldet das Portal „Caddy-Grenze nicht ausgerollt – Betreiberhinweis“, fehlt die Übernahme.
Kommen gerade zu viele Uploads gleichzeitig (mehr als zwei), meldet das Portal das;
dann kurz warten und erneut hochladen.
