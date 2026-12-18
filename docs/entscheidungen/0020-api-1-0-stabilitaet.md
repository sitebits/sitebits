# 0020 API 1.0: Stabilität, erweiterbare Wertelisten und Abkündigung

- **Status:** angenommen, gilt ab Release 0.14.0
- **Datum:** 2026-12-16
- **Ergänzt:** [0008](0008-api-first-token-mcp.md), [0018](0018-agenten-schnittstelle-eine-quelle.md), [0001](0001-paketformat-v2-mit-ebenen.md)

## Kontext

Andere Anwendungen sollen dauerhaft auf API, MCP und Paketen aufbauen können. Bisher waren nur
Dokumentrouten ausdrücklich experimentell; das freie Antwortobjekt `Messung.daten` verbarg die
Messarten. Eine aktualisierte OpenAPI-Datei allein verhindert keine unbemerkten Vertragsbrüche.

## Entscheidung

1. Jede Operation trägt `x-stabilitaet: stabil` oder `experimentell`. Experimentelle Operationen
   beginnen in der Zusammenfassung mit `Experimentell:`. Die Kennzeichnung steht unmittelbar an
   den Routen; eine neue Route ohne Kennzeichnung bricht den Test. Kernzugriffe (Projekte lesen,
   POIs/Messungen, Befund-Fäden, Exporte, Paket lesen sowie Token-/Sitzungs-Authentifizierung)
   sind stabil. Dokumente, 2D/Orthofotos, Auswertungen und Upload/Import bleiben experimentell.
   Nicht ausdrücklich zugesagte Verwaltung bleibt ebenfalls experimentell. Eine stabile Route
   kann optionale experimentelle Felder besitzen: diese tragen ebenfalls `x-stabilitaet`, etwa
   `erfassung`, `ansichten2d` und `orthofotos_sichtbar`. Sie sind keine stabilen Garantien.
2. **Stabil heißt additiv innerhalb v1.** Pfade, Methoden, Parameter, Medientypen, Antwortcodes,
   beschriebene Felder/Typen und Wertelisten bleiben erhalten. Neue optionale Felder und neue
   Routen sind erlaubt. Neue Pflichtangaben, entfernte Felder, Typwechsel, entfernte Enum-Werte
   und neue Einschränkungen sind verboten. Antworten verlieren keine zugesagten Pflichtfelder.
   Der Vergleicher ist bewusst konservativ: nicht sicher als additiv erkannte Änderungen werden
   abgelehnt, auch bei logisch gleichwertigen Schema-Umschreibungen.
3. `docs/public/api/v1-stabil.json` friert nur stabile Operationen der **vollständigen** App-OpenAPI
   ein, einschließlich `/auth/*` und Tokenverwaltung. Die öffentliche `openapi.json` bleibt die
   Token-Sicht nach ADR 0018, ohne Browserverwaltung. Verglichen wird gegen eine frisch offline
   gebaute App. Die Datei wird nur ausdrücklich übernommen (aus `server/`):

   ```sh
   uv run --locked python -m scanview_server.api_vertrag ../docs/public/api/v1-stabil.json --additiv-uebernehmen
   ```

   Ohne Schalter wird nichts geschrieben; bei brechenden Änderungen bricht das Skript ab und
   lässt die Datei unangetastet. Beschreibungen/Titel sind redaktionell; gleichnamige Datenfelder
   bleiben Vertrag. Der Wächter prüft den **beschriebenen** Vertrag: bisher freie Objekte bleiben
   freie Objekte, er kann deren fachlichen Inhalt nicht aus OpenAPI erraten. Bestehende Tests
   für Rechte, Fehler, Authentifizierung und Exporte bleiben deshalb erforderlich.
4. **Abkündigung:** Eine stabile Funktion wird mindestens eine veröffentlichte Minor-Version
   lang mit `deprecated: true` in OpenAPI und einem Changelog-Eintrag unter **Abgekündigt**
   angeboten; der Eintrag nennt Ersatz und frühesten Entfernungstermin/-version. Entfernen
   frühestens in der nächsten Major-Version, niemals durch Umschreiben des v1-Schnappschusses.
   `/api/v1` bleibt die Versionsgrenze; ein brechender Nachfolger bekommt `/api/v2`.
   Ein `Sunset`-Header ist erst sinnvoll, wenn ein konkreter Abschalttermin feststeht; aktuell
   gibt es weder Abschaltung noch Header. Ein Datum ersetzt nicht die Minor-/Major-Regel.
5. Experimentelles hat keine Kompatibilitätszusage, auch nach 1.0. Änderungen stehen im Changelog.
   Die Umstellung auf stabil ist eine bewusste Erweiterung des Schnappschusses.
6. MCP übernimmt die Kennzeichnung aus `endpunkte.json`, deren Werte gegen die aktuelle
   OpenAPI geprüft werden. `tools/list` liefert `_meta["x-stabilitaet"]` und den Präfix
   `Stabil:`/`Experimentell:` in der Beschreibung. Namen bleiben erhalten. Das ergänzt die von
   Hand geschriebenen Beschreibungen nach ADR 0018, ohne Werkzeuge neu zu erzeugen.
7. `Messung.daten` wird als diskriminierte Union (`kind`: distance/polyline/area/height/angle)
   beschrieben. Modelle dienen nur der **Antwortbeschreibung**, nicht FastAPI-Validierung oder
   Filterung. `inhalte.messung_pruefen` bleibt die Schreibprüfung. Optionale Metadaten fehlen
   rechtmäßig in Altdaten; historische Koordinaten werden nicht nach heutigen Schreibgrenzen
   gefiltert. Flächen können ohne `areaM2`/`planarityM` gelesen werden.
8. Messart und Exportformat tragen `x-erweiterbar: true`. Die einzelnen kind-Varianten tragen
   die bekannten Enum-Werte; die Union ist ebenfalls erweiterbar. Exportformate stehen als
   Enum im Operationsfeld `x-exportformat` (csv/json/geojson/xlsx), **kein neuer Queryparameter**.
   Zusätzliche Werte/Varianten sind hier additiv, Entfernen nicht. Clients müssen unbekannte
   Werte erhalten; der TypeScript-Client öffnet seine Messungs-Antworttypen entsprechend.
   Diese Lesetoleranz erlaubt nicht, unbekannte Messarten an einen älteren Server zu schreiben.
9. Das Paketformat wird [eigenständig dokumentiert](../public/paketformat.md). Formatversionen
   und Inhaltsrevisionen sind getrennt. Syntaxbasierte Feldwächter auf Python- und Viewer-Seite
   sowie gemeinsame synthetische Fixtures verhindern stille Dokumentationsdrift.

## Konsequenzen

- Eine Route ohne Kennzeichnung, ein unbemerkter Bruch oder ein falscher MCP-Status scheitert im
  Qualitätstor. Negativkontrollen belegen die Prüfungen; der Schnappschuss ist kein Selbstvergleich
  mit einer gleichzeitig neu erzeugten Erwartung.
- Neue optionale Felder brauchen keine neue API-Version. Neue Enum-Werte sind nur an ausdrücklich
  erweiterbaren Stellen erlaubt. Externe Clients brauchen dafür einen Fall „unbekannt“.
- API-Typisierung verändert weder gespeicherte Messungen noch Zugriff, Authentifizierung oder
  Routenausführung. Die Beschreibungsmodelle ersetzen keine fachlichen Tests.
- Dokumentierte experimentelle Zusatzfelder werden beim stabilen Vergleich ausgeblendet;
  stabile Pflichtfelder werden dabei nicht versehentlich als redaktionelle Titel entfernt.
