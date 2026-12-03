-- Dokumentablage je Projekt (experimentell): Pläne und Zeichnungen (PDF, DXF, DWG, PNG, JPEG), die
-- Projektleitung oder Admin ablegen und alle Projektbeteiligten herunterladen. Ohne Jobläufer: der
-- Webdienst prüft nur die Signatur der Kopfbytes und legt die Datei unverändert unter
-- <state>/dokumente/<projekt>/<sha256>.<endung> ab (nie unter der Paketwurzel, nie von Caddy
-- ausgeliefert). Entfernen ist weich: `entfernt_am` gesetzt, die Zeile bleibt als Nachweis, die
-- Datei verschwindet, sobald keine andere nicht entfernte Zeile des Projekts sie nutzt.
-- `titel`/`name`: Angaben aus dem Upload (bereinigt, nie als Pfad verwendet). `erstellt_von` ist
-- NULL bei Ablage über die Kommandozeile des Betreibers.
-- Rücksprung auf 0.12.x: die alte Version kennt die Tabelle nicht und liest sie nie (sicherer Rest).
CREATE TABLE dokumente (
  id TEXT PRIMARY KEY CHECK (length(id) = 32),
  project_id TEXT NOT NULL,
  titel TEXT NOT NULL CHECK (length(titel) BETWEEN 1 AND 200),
  name TEXT CHECK (name IS NULL OR length(name) BETWEEN 1 AND 120),
  typ TEXT NOT NULL CHECK (typ IN ('pdf', 'dxf', 'dwg', 'png', 'jpg')),
  groesse INTEGER NOT NULL CHECK (groesse > 0),
  sha256 TEXT NOT NULL CHECK (length(sha256) = 64),
  erstellt_von INTEGER REFERENCES users(id),
  erstellt_am INTEGER NOT NULL,
  entfernt_am INTEGER
);
CREATE INDEX dokumente_projekt ON dokumente(project_id, entfernt_am);
