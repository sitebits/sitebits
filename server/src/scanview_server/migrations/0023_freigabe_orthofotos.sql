-- Orthofotos der 2D-Ansichten hinter der Freigabe (F20) wie Fotos: neue Ebene `orthofotos`.
-- Nur der CHECK von freigaben.ebene ändert sich → Neuaufbau beider Tabellen (Muster 0013/0018).
-- freigabe_dateien verweist auf freigaben(id): erst die neue Kindtabelle auf freigaben_neu, dann
-- beide alten weg (Trigger zuerst, sonst sperrte kein_delete das implizite Leeren beim DROP), dann
-- umbenennen — RENAME schreibt den Fremdschlüssel von freigaben_neu auf freigaben um. Die ids
-- bleiben, AUTOINCREMENT übernimmt den Höchststand über sqlite_sequence (Freigaben werden nie
-- gelöscht). Rücksprung auf 0.12.x/0.13.0: Die alte Version liest Zeilen mit ebene='orthofotos'
-- nicht (sie fragt nur panos/fotos ab). Nur vorwärts; Anweisungen einzeilig.
DROP TRIGGER freigabe_dateien_unveraenderlich;
DROP TRIGGER freigabe_dateien_kein_delete;
CREATE TABLE freigaben_neu (id INTEGER PRIMARY KEY AUTOINCREMENT, project_id TEXT NOT NULL, ebene TEXT NOT NULL CHECK (ebene IN ('panos', 'fotos', 'orthofotos')), art TEXT NOT NULL CHECK (art IN ('anonymisiert', 'personenfrei')), werkzeug TEXT, manifest_sha256 TEXT CHECK (manifest_sha256 IS NULL OR length(manifest_sha256) = 64), dateien INTEGER NOT NULL CHECK (dateien >= 0), freigegeben_von INTEGER REFERENCES users(id), freigegeben_am INTEGER NOT NULL, zurueckgenommen_von INTEGER REFERENCES users(id), zurueckgenommen_am INTEGER, zuletzt_geprueft_am INTEGER, zuletzt_abweichend INTEGER CHECK (zuletzt_abweichend IS NULL OR zuletzt_abweichend >= 0));
INSERT INTO freigaben_neu (id, project_id, ebene, art, werkzeug, manifest_sha256, dateien, freigegeben_von, freigegeben_am, zurueckgenommen_von, zurueckgenommen_am, zuletzt_geprueft_am, zuletzt_abweichend) SELECT id, project_id, ebene, art, werkzeug, manifest_sha256, dateien, freigegeben_von, freigegeben_am, zurueckgenommen_von, zurueckgenommen_am, zuletzt_geprueft_am, zuletzt_abweichend FROM freigaben;
CREATE TABLE freigabe_dateien_neu (freigabe_id INTEGER NOT NULL REFERENCES freigaben_neu(id), pfad TEXT NOT NULL, sha256 TEXT NOT NULL CHECK (length(sha256) = 64), PRIMARY KEY (freigabe_id, pfad)) WITHOUT ROWID;
INSERT INTO freigabe_dateien_neu (freigabe_id, pfad, sha256) SELECT freigabe_id, pfad, sha256 FROM freigabe_dateien;
DROP TABLE freigabe_dateien;
DROP TABLE freigaben;
ALTER TABLE freigaben_neu RENAME TO freigaben;
ALTER TABLE freigabe_dateien_neu RENAME TO freigabe_dateien;
CREATE UNIQUE INDEX freigaben_aktiv ON freigaben(project_id, ebene) WHERE zurueckgenommen_am IS NULL;
CREATE TRIGGER freigabe_dateien_unveraenderlich BEFORE UPDATE ON freigabe_dateien BEGIN SELECT RAISE(ABORT, 'freigabe_dateien sind unveränderlich'); END;
CREATE TRIGGER freigabe_dateien_kein_delete BEFORE DELETE ON freigabe_dateien BEGIN SELECT RAISE(ABORT, 'freigabe_dateien sind unveränderlich'); END;
