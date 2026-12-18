# Pakete selbst erstellen

Ein Paket ist ein Verzeichnis mit UTF-8-JSON und den referenzierten Binärdateien, kein besonderes
Archivformat. Einstieg ist `project.json`. Alle Dateiverweise sollten relative Pfade innerhalb
dieses Verzeichnisses sein, ohne `..`, absolute Pfade oder fremde Hosts. HTTP muss für COPC und
Streaming-Dateien Byte-Range-Anfragen unterstützen. Die Plattform liefert Pakete nur lesend aus.

Diese Beschreibung folgt den Lesern `web/src/manifest.ts`, `stations.ts`, `images.ts`,
`genauigkeit.ts`, `plan/deskriptor.ts`, `server/src/scanview_server/{katalog,paket,ansichten2d}.py`
und `import/src/scanview_import/manifest_io.py`. Sie beschreibt das Dateiformat, keine Freigabe
von Personenbildern. Dafür gelten weiterhin die [Betriebsregeln](betrieb.md).
Die API-Zusage steht in [ADR 0020](../entscheidungen/0020-api-1-0-stabilitaet.md).

## Versionen und Kompatibilität

`project.json.schemaVersion` ist heute **2**; der Viewer liest auch **1**. Eine neue Hauptstruktur,
entfernte/umgedeutete Felder, andere Einheiten oder Koordinatenkonventionen benötigen eine neue
`schemaVersion`. Neue optionale Angaben, die ältere Leser ignorieren dürfen, bleiben in derselben
Version. Eine neue Ebenenart kann additiv sein: ältere Viewer zeigen sie als nicht unterstützt
und laden die übrigen Ebenen. Sie darf dann nicht als zwingende Startebene eingetragen sein.
Neue Pflichtangaben oder sicherheitsrelevante Bedeutungsänderungen sind nicht additiv. Neue
Versionen müssen eigene Leser erhalten; die Leser für ältere veröffentlichte Versionen bleiben.

**Neue Werte in geschlossenen Wertelisten sind Formatänderungen und benötigen eine neue
`schemaVersion`.** Ein unbekannter Wert in den folgenden Angaben führt im bisherigen Viewer zu
`ManifestError`: Das ganze Paket lädt nicht. Ein optionales Feld ist also nicht automatisch frei
erweiterbar. Quelle: `web/src/manifest.ts` und `web/src/genauigkeit.ts`.

<!-- geschlossene-wertelisten -->
| Angabe | Unterstützte Werte |
|---|---|
| `splats.format` | `ply`, `spz`, `rad` |
| `splats.shDegree` | `0`, `1`, `2`, `3` |
| `splats.lodMethod` (bei RAD) | `bhatt-lod` |
| `mesh-tiles.format` | `3dtiles` |
| `mesh.previewColor` (bei glTF) | `texture`, `vertex` |
| `provenance.kind` | `scan`, `photogrammetry`, `other`; nur glTF-Mesh auch `design` |
| `conversion.mode` | `direct`, `staged` |
| `accuracy.absolute.status` | `checked`, `adjustedOnly`, `none` |
| `accuracy.scale.status` | `checked`, `deviates`, `set`, `none` |
| `frame.unit` | `m` |
| `topview.pixelAnchor` | `edge` |
<!-- /geschlossene-wertelisten -->

Davon unterscheidet der Leser unbekannte Ebenenarten und `mesh.format` außerhalb `gltf`:
Diese Ebene bleibt nicht unterstützt; die übrigen Ebenen können laden. Fehlendes `format` bei
Splats oder Mesh-Kacheln bleibt ebenfalls ein nicht unterstützter Platzhalter. Unbekannte
`accuracy.distances[].role` verwirft der Leser zeilenweise. Diese Ausnahmen erlauben keine
neuen Werte in den oben aufgeführten geschlossenen Wertelisten.

`revision` bezeichnet dagegen den **Inhaltsstand desselben Pakets**, nicht die Formatversion.
Bei einem neuen Datenstand erhöhen. Eine reine Migration 1 → 2 verändert `revision` nicht.
`stations.json` hat separat Schema 1/2, `images.json` Schema 1 und `ansichten2d.json`
`formatVersion: 1`. Unbekannte Formatversionen werden abgelehnt, nicht als neueste geraten.
2D-Ansichten bleiben experimentell; ihre Erweiterungen gehören nicht zum stabilen API-Vertrag.

## Kleinstes Schema-2-Paket mit Punktwolke

```json
{
  "schemaVersion": 2,
  "projectId": "beispiel",
  "revision": 1,
  "title": "Beispiel",
  "frame": {
    "crs": {"wkt": null, "verticalDatum": null, "declaredBy": "extern"},
    "unit": "m", "unitDeclaredBy": "extern", "originWorld": [0, 0, 0]
  },
  "layers": [{
    "id": "punkte", "kind": "pointcloud", "title": "Punktwolke",
    "url": "cloud.copc.laz", "pointCount": 3,
    "boundsWorld": [[0, 0, 0], [1, 1, 1]], "attributes": ["rgb"], "scale": 0.001,
    "provenance": {"kind": "scan", "interpolated": false,
                   "scaleVerified": false, "scaleSource": "unbekannt"}
  }],
  "initialView": {"target": [0.5, 0.5, 0.5], "distance": 3}
}
```

Dazu eine echte COPC-Datei mit passenden Koordinaten, Anzahlen und Grenzen ablegen; die JSON
allein ersetzt keine Geometrie. Synthetische Rundlaufbeispiele liegen in
`web/tests/fixtures/manifest-v1.json`, `manifest-v2-migrated.json` und `manifest-v2-planmodell.json`.

```text
paket/
  project.json
  cloud.copc.laz
  stations.json                        optional, Panorama-Ebene verweist darauf
  panos/<station>/<seite>/<stufe>.jpg
  layers/<mesh>/model.glb               glTF-Mesh, lokale Koordinaten
  layers/<mesh>/preview.glb
  layers/<mesh>/mobile.glb              optional
  layers/<kacheln>/tileset.json         3D Tiles 1.1 + referenzierte GLBs
  layers/<splat>/…                      PLY, SPZ oder RAD samt referenzierten Teilen
  images.json                          orientierte Fotos
  fotos/<id>/<rev>/<stufe>.jpg           rev bei Altpaketen weglassen
  fotos/<id>/<rev>/tiles/<z>/<x>_<y>.jpg
  topview.png                          optional
  vorschau.webp                        optional, Portalvorschau und Sofortbild im Viewer
  ansichten2d.json                      optional, experimentell
  ansichten2d/<id>/<z>/<x>/<y>.webp      Pläne (auch jpg/png möglich)
  orthofotos/<id>/<z>/<x>/<y>.webp       Orthofotos (eigene Freigabe)
```

`vorschau.webp` ist eine optionale, vom Betreiber abgelegte Ansicht, die auch Gästen eines
Nur-Lese-Links als Sofortbild gezeigt wird. Nur diese reguläre Datei gehört zur Gast-Positivliste,
keine Symlinks oder ähnlich benannten Sicherungen. Der Betreiber ist verantwortlich, dass das
Bild keine sonst für Gäste verborgenen Panorama-, Foto- oder Ortho-Inhalte zeigt. Der Bildinhalt
wird nicht automatisch geprüft; das Ablegen des Bilds ist eine inhaltliche Freigabe für Gäste.
Anlegen, Austauschen und Löschen der Vorschau werden unabhängig von `project.json` erkannt.

## `project.json`: gemeinsame Angaben

**P** = für einen vollständigen extern erzeugten Datensatz erforderlich; **O** = optional.
Wo ein Leser weniger prüft oder Standardwerte einsetzt, ist das ausdrücklich genannt. Zahlen
endlich als JSON-Zahlen schreiben, kein NaN/Infinity. Vektoren sind `[x,y,z]`, Grenzen
`[[minX,minY,minZ],[maxX,maxY,maxZ]]`. Längen und Weltkoordinaten sind Meter, Z zeigt nach oben.

| Feld | P/O | Inhalt und Verhalten |
|---|---|---|
| `schemaVersion` | P | 2; 1 nur für die unten beschriebene Altstruktur |
| `projectId` | P | nicht leer; für die Plattform `[a-z0-9][a-z0-9-]{0,63}` |
| `scanDate` | O | Scan-Datum als Text für den Serverkatalog; Viewer übernimmt es nicht |
| `revision` | P | Inhaltsstand; positive ganze Zahl verwenden (Viewer prüft nur endliche Zahl) |
| `title` | O | Anzeigename; Viewer nimmt sonst `projectId` |
| `frame` | P | gemeinsamer Bezugsrahmen aller Ebenen |
| `frame.crs.wkt` | P | WKT des horizontalen KBS oder `null` für unbekannt/lokal |
| `frame.crs.verticalDatum` | P | Höhensystem, z. B. `DHHN2016`, oder `null`; keine stillschweigende Gleichsetzung mit ellipsoidischer Höhe |
| `frame.crs.declaredBy` | P | Herkunft der Erklärung, Text; Viewer kopiert ohne eigene Typprüfung |
| `frame.unit` | P | exakt `m` |
| `frame.unitDeclaredBy` | O | Import-Nachweis zur Einheit; vom Viewer nicht ins Innenmodell übernommen |
| `frame.originWorld` | P | Weltursprung `[x,y,z]`; GPU-Geometrie wird zur Genauigkeit relativ dazu dargestellt |
| `frame.undulation` | O | `{atOriginM,maxDeviationM,grid}`: ellipsoidisch minus NHN am Ursprung, maximale Abweichung ≥ 0 m, Gittername. Unvollständig → keine Zweithöhe |
| `layers` | P | nicht leere Liste; gemeinsame und artspezifische Felder unten |
| `initialView` | O | `{target:[x,y,z],distance}` in Weltmetern, Abstand > 0; ohne Block Ziel `[0,0,0]`, Abstand 1 |
| `initialView.position` | O | Kameraposition im Welt-KBS, verschieden vom Ziel |
| `initialView.layers` | O | eindeutige IDs unterstützter Startebenen; `[]` blendet alles aus; hat Vorrang vor `startVisible` |
| `conversion` | O | `{seconds,peakRssMb,mode?}`: Laufzeit, Spitzenspeicher in MB, `direct` oder `staged` |
| `topview` | O | siehe unten |
| `views2d` | O | experimentell: `{url:"ansichten2d.json",count}` mit positiver ganzer Anzahl; ungültig → kein Link |

`topview` benötigt `url`, positive ganze `widthPx`/`heightPx`, `pixelSizeM > 0`,
`upperLeftWorld:[x,y]`, `pixelAnchor:"edge"`; `zMaxWorld` ist optional (sonst null).
Pixelspalte c, Zeile r deckt x von x0+c·s bis x0+(c+1)·s und y von y0−(r+1)·s bis y0−r·s.

## Ebenen

Gemeinsam: **`id`** erforderlich, eindeutig, `[a-z0-9][a-z0-9-]{0,31}`;
**`kind`** benennt die Art; **`title`** optional (sonst ID); **`startVisible`** optionaler Boolean
(ohne Angabe sichtbar). Unbekannte Arten bleiben als nicht unterstützt sichtbar.

| Art / Feld | P/O | Format |
|---|---|---|
| pointcloud: `url` | P | COPC-LAZ, z. B. `cloud.copc.laz` |
| `pointCount`, `boundsWorld`, `attributes`, `scale` | P | Punktzahl ≥ 0, Grenzen, Liste von Attributnamen (z. B. `rgb`), LAS-Schrittweite in m. `scale` wird vom Viewer übernommen, nicht eigens validiert |
| `offset` | O | tatsächlicher LAS-Offset `[x,y,z]`, wenn abweichend von `originWorld` |
| `pointSourceIsScan` | O | Boolean: PointSourceId = Scanindex + 1; nur mit entsprechender tatsächlicher Belegung und bestandenem Nachweis true |
| `classes` | O | Histogramm ausgelieferter LAS-Klassen: Schlüssel `"0"`…`"255"`, Werte nichtnegative ganze Anzahlen |
| `provenance` | P | Herkunft und Genauigkeit, siehe unten |
| mesh: `format` | P | `gltf`; andere/fehlende Formate gelten als nicht unterstützt |
| `url`, `previewUrl` | P | GLB/glTF und Vorschau; glTF mit Y oben, relativ zu `frame.originWorld`; Welt = `[originX+x,originY−z,originZ+y]`. Keine weitere frei wählbare Ebenentransformation |
| `triangleCount`, `boundsWorld`, `positionStepM` | P | Dreieckzahl ≥ 0, Weltgrenzen, kleinste Positionsschrittweite > 0 m |
| `previewColor` | O | `texture` (Standard) oder `vertex` |
| `mobileUrl`, `mobileSizeBytes`, `mobileTriangleCount` | O | kleinere Vollstufe; wenn URL gesetzt, Größe > 0 und Dreieckzahl ≥ 0 erforderlich |
| `provenance` | P | einschließlich `design` für Planmodelle |
| `frameCheck` | O | bei design nur `{declared:true,reason:"nicht leer"}` oder null; kein Deckungsbeleg als Ersatz für die Erklärung |
| mesh-tiles: `format`, `url` | P | `3dtiles`, relativer JSON-Pfad zum Tileset |
| `triangleCount`, `boundsWorld`, `positionStepM` | P | Anzahl der feinsten Stufe, Weltgrenzen, Schrittweite > 0 m |
| `crs`, `heightSystem`, `provenance` | P | nicht leere KBS-/Höhensystem-Texte, passend zu `tileset.json.extras`; kein design |
| splats: `format`, `url` | P | `ply`, `spz` oder `rad`; ohne format nicht unterstützt |
| `splatCount`, `sizeBytes`, `boundsWorld`, `shDegree` | P | positive ganze Anzahlen/Bytes, Weltgrenzen, SH-Grad 0/1/2/3 |
| `chunkCount`, `lodMethod` | bedingt | RAD: positive ganze Anzahl und `bhatt-lod`; PLY/SPZ: chunkCount fehlt oder 1 |
| `frameCheck` | P | `{ok:true,samples:≥1000,p50M:≥0,p95M:≥p50M}`; ohne Punktwolke alternativ exakt `"keine Wolke"` |
| panoramas: `url`, `count`, `pointcloudLayer` | P | Stationsdatei, Anzahl ≥ 0, ID einer vorhandenen Punktwolken-Ebene |
| images: `url`, `count` | P | Fotodatei, z. B. `images.json`, ganze Anzahl ≥ 0 |

Höchstens eine unterstützte Splat-Ebene je Paket. Splat-Mittelpunkte liegen lokal relativ zu
`originWorld`; Splats sind nie messbar. 3D-Tiles-Meshes verwenden ihre Kacheltransformationen im
Paket-KBS: 3D Tiles 1.1, `REPLACE`, nur Verschiebungen, geometrischer Fehler streng fallend,
Blätter mit Fehler 0. Gemessen wird nur auf Blättern. Details:
[Meshes](mesh-ebenen.md), [Kachelvertrag](../mesh-kacheln.md), [Splats](splats.md).
Bei RAD liegen alle RADC-Dateien neben der Hauptdatei; `sizeBytes` summiert beide, `chunkCount`
zählt nur RADC, `splatCount` nur Blätter. PLY/RAD verwenden Paketachsen, SPZ RUB-Achsen
(der Viewer dreht zurück). `ifc` ist keine implementierte Ebenenart:
IFC muss extern in glTF umgewandelt und als `mesh` mit `provenance.kind:"design"` erklärt werden.
Planmodelle sind sichtbar, aber nie Messgrundlage.

## Provenienz und Genauigkeit (F15)

`provenance` braucht `kind` (`scan`, `photogrammetry`, `other`; nur Mesh auch `design`),
`interpolated` (Boolean), `scaleVerified` (Boolean), `scaleSource` (Text). `accuracy` ist optional;
fehlend bedeutet **kein Genauigkeitsnachweis**, nicht fehlerfrei.

| Feld innerhalb `accuracy` | P/O | Bedeutung |
|---|---|---|
| `absolute.status` | P | `checked`, `adjustedOnly`, `none` |
| `absolute.n`, `absolute.rmse.{x,y,z}`, `absolute.max.{xy,z}` | bei checked P | unabhängige Kontrollpunkte: Anzahl, RMSE und Maximalfehler in m |
| `absolute.controlResiduals` | O | dieselbe Statistikstruktur für Passpunkte, nur Information, keine unabhängige Prüfung |
| `absolute.cameraGroups` | O | Liste, der Viewer zählt Gruppen; GNSS/Ausgleich ersetzt keine Kontrollpunkte |
| `scale.status` | P | `checked`, `deviates`, `set`, `none` |
| `scale.n`, `scale.maxErrorPct`, `scale.setFrom` | O / bedingt | Zahl der Kontrollstrecken, maximaler Fehler in Prozent (bei checked/deviates P), Liste der zum Setzen verwendeten Streckennamen |
| `distances` | O | Liste `{name,role:"control"|"check",errorPct:number|null}`; ungültige Zeilen werden übersprungen |
| `source` | O | `software`, `version`, `created`, `projectSha256`, `crs` als Texte |
| `report` | O | `{filename,sha256}` oder null; nachvollziehbarer Bericht |

Weitere Import-Nachweise dürfen mitreisen: `source` (Quelldatei `filename`, `sha256`, `sizeBytes`,
`producer`), `sourceOptions`, `readerPointCount`, `invalidDropped`, pro Ebene `conversion` und
`verify`, Splat-`alignment`. Der Viewer übernimmt diese nicht in sein Manifest-Innenmodell;
die API-Paketübersicht gibt bei Splats `alignment` weiter. Diese Angaben ersetzen weder F15
noch den tatsächlichen Geometrie-/Rahmencheck. Der Import kann `inventory.json` und
`conversion-report.json` als Nachweise erzeugen; sie sind keine Pflichtdateien des Viewers.

## Standpunkte und Bildposen

`stations.json`: `{schemaVersion:2,stations:[…]}`. Jede Station braucht eindeutige `id`
(`[A-Za-z0-9_-]{1,32}`) und `pose`. Optional: `name` (sonst leer), `groundZ` (Welt-Z in m oder
null), `pointSourceId` (1…65535; sonst unbekannt), `panorama`, `images`.

Eine Pose ist `{translation:[x,y,z],rotationQuat:[w,x,y,z]}` im Welt-KBS; Quaternion endlich
und nicht null. Die Lochkamera schaut entlang −Z, +Y ist oben; Pixelzeile 0 ist oben.
Für Panoramen braucht `panorama` die Felder `kind:"cube"`, `faceSize > 0`, streng steigende
positive ganzzahlige `levels`, `levelFile` mit Platzhalter `{level}` (z. B. `{level}.jpg`),
`faces` und `faceImages`. Beide letzten Objekte haben die sechs Schlüssel
`px,nx,py,ny,pz,nz`: Verzeichnis je Seite bzw. nullbasierter Index in `images`.
Jeder referenzierte Bildeintrag braucht `kind:"pinhole"`, `face`, `pose`, `focalLength > 0`,
`pixelWidth > 0`, `pixelHeight > 0`, `principalPoint:[x,y]`, positive ganze
`imageWidth`/`imageHeight`. Brennweite und Pixelabmessungen sind in Metern;
Hauptpunkt in Pixeln. Keine selbst erfundene Euler-Reihenfolge verwenden.
Ungültige Panoramen werden verworfen, die Station bleibt. Bei Stationsschema 1 (auch fehlende
Versionsangabe) bleiben Posen lesbar, Panoramen werden als Altformat ausgeblendet.

### Zusätzliche Bedingungen der Plattform

Quelle: `server/src/scanview_server/freigabe.py`, insbesondere `_pfad_ok`, `_panos`, `_anon`,
`_hashliste` und `_lesen`. Für die Dateiprüfung und spätere Freigabe reicht ein vom Viewer
lesbares Panorama allein nicht aus:

- Das erste Segment jedes `panorama.faces`-Verzeichnisses beginnt mit `pano`
  (Groß-/Kleinschreibung egal), etwa `panos/standpunkt/px`.
- Jedes Pfadsegment entspricht `[A-Za-z0-9._-]{1,200}` und beginnt **nicht mit einem Punkt**.
  Absolute Pfade, leere Segmente, `.` und `..` sind damit unzulässig.
- `panorama.levelFile` entspricht vollständig
  `[A-Za-z0-9_-]*\{level\}[A-Za-z0-9_-]*\.(?:jpg|jpeg|png|webp)`.
  Genau ein `{level}`-Platzhalter, keine Unterverzeichnisse; zum Beispiel `{level}.jpg`.
- Jede Stufe ist eine ganze Zahl mit `0 < level <= 65536`. Zusätzlich gelten die streng
  steigenden Stufen und die sechs Seitenschlüssel des Viewers.

Der optionale Oberblock `stations.json.anonymization` enthält:

| Feld | Inhalt / Vorgabe |
|---|---|
| `required` | Boolean; bei nicht leerem Block standardmäßig true. Ohne Block keine zusätzliche Paketpflicht; das Plattformtor kann trotzdem aktiv sein |
| `status` | Text, standardmäßig `unreviewed`; nur `reviewed` gilt als geprüfte Anonymisierung |
| `tool` | Werkzeugname mit 1 bis 80 Zeichen; sonst kein gültiger Werkzeugnachweis |
| `manifestSha256` | SHA-256 des Anonymisierungsnachweises, exakt 64 kleine Hexzeichen (`[0-9a-f]{64}`) |
| `files` | Objekt aus paketrelativem Bildpfad → SHA-256, ebenfalls 64 kleine Hexzeichen; Pfade müssen den obigen Panorama-Regeln entsprechen |

Für eine Freigabe als anonymisiert müssen alle abgeleiteten Bilddateien in `files` stehen,
vorhanden sein und zu ihren Hashes passen. Der Block allein erteilt keine Freigabe; diese bleibt
eine separate menschliche Entscheidung in der Plattform. Fotos verwenden denselben
Anonymisierungsblock in `images.json`, mit den dortigen Fotopfaden und immer aktivem Tor.

## Orientierte Fotos

`images.json`: `{schemaVersion:1,groups:[…],images:[…],anonymization?:{…}}`.
Gruppen brauchen `id`; `title` optional (sonst ID), `count` optional (sonst 0).
Fotos brauchen eindeutige `id` (`F` + 4 bis 6 Ziffern), `group` (vorhandene Gruppen-ID),
`pose` wie oben, `intrinsics:{focalPx,width,height}` (positiv, Größe ganzzahlig),
streng steigende positive ganzzahlige `levels` (lange Bildkante, letzte höchstens 4096).
`label` optional (sonst ID), `rev` optional/null oder 16 kleine Hexzeichen,
`tiles` optional/null oder `{size,levels}` mit positiven ganzen Werten.
Die Bilder sind entzerrt, Hauptpunkt in der Mitte; `focalPx` gilt für die volle Auflösung.
Stufen liegen unter `fotos/<id>/[<rev>/]<level>.jpg`, Kacheln unter
`fotos/<id>/[<rev>/]tiles/<z>/<x>_<y>.jpg`.
`anonymization.required` ist standardmäßig true, `status` standardmäßig `unreviewed`.
Die Plattform entscheidet zusätzlich anhand ihrer Freigaben, wer Fotos laden darf.

## 2D-Ansichten (experimentell)

`ansichten2d.json`: `{formatVersion:1,views:[…]}`. Höchstens 500 Blätter werden gelesen.
Ein Blatt braucht `id` (`[a-z0-9][a-z0-9_-]{0,63}`), `title` (1…200 Zeichen nach Trimmen),
`kind` (`plan` oder `orthophoto`), positive ganze `widthPx`/`heightPx` und `tiles`:
`{scheme:"xyz-pixel",tileSizePx:256,format:"webp"|"jpg"|"png",levels,resolutions,count}`.
`count` positiv ganzzahlig. Stufenanzahl so wählen, dass die lange Kante auf Stufe 0 erstmals
höchstens 256 Pixel umfasst; `resolutions[z] = 2^(levels−1−z)` (höchstens 32 Stufen im Leser).
`scale` optional/null oder `{denominator,dpi}` (beide > 0), `pxPerM` optional/null oder > 0.
Ohne pxPerM leitet der Viewer dpi/0,0254/denominator ab; die API nennt dann nur den Maßstab.
`georef` optional: der Viewer zeigt bei nicht-null einen Hinweis, wertet noch keine Transformation aus.
Der Import schreibt zusätzlich `source:{format,sizeBytes,sha256}` und in `tiles` die Angaben
`url`, `z0:"coarsest"`, `edgePadded:true`, `sizeBytes`; diese sind keine Voraussetzung der beiden Leser. Kachel-URLs werden aus Art, ID und Format gebaut; frei eingetragene
URL-Vorlagen werden nicht verwendet. Doppelte/ungültige Blätter fallen einzeln weg.

## Altformat und Unterschiede der Leser

Schema 1 hat statt `frame`/`layers` oben `crs` (zusätzlich `unit`), `originWorld`, `source`,
`cloud` (Punktwolkenfelder ohne Ebenen-ID/Provenienz) und `stations:{url,count}`. Der Viewer
verlangt diesen Stationsblock auch bei count 0. `initialView`, `conversion`, `topview` sind wie oben.
Der Import migriert nur die bekannten Oberfelder (`schemaVersion`, `projectId`, `revision`,
`source`, `crs`, `originWorld`, `cloud`, `stations`, `initialView`, `conversion`, `topview`);
unbekannte Oberfelder lehnt die Migration ab. Dabei entstehen die IDs `punkte` und `standpunkte`,
eine Scan-Provenienz und `title = projectId`. Er sichert zuerst `project.v1.json`.

Der Viewer normalisiert Version 1 und 2. Die Server-Paketübersicht `paket_lesen` verlangt
Version 2 und liefert bewusst nur Metadaten ohne URLs/Binärdaten. Der Katalog prüft zusätzlich
Plattformbedingungen. Import-Helfer unterscheiden teilweise strukturell nach `layers`/`frame`,
weil sie auch Zwischenstände verarbeiten; das ist keine Zusage für falsch deklarierte Pakete.
Beim Schreiben berechnet der Import `frame.undulation` neu bzw. entfernt einen nicht belegbaren
Wert. Der Viewer kann ein unvollständiges optionales undulation/views2d ignorieren, lehnt aber
kaputte Pflichtgeometrie ab. Der Feldwächter unten prüft die gelesenen Namen, die bestehenden
Parser-Tests prüfen Werte, Formate und Grenzfälle.

## Maschinenlesbares Leser-Inventar

Der folgende JSON-Block ist Teil der Dokumentation. Er nennt je Leser die Feldzugriffe auf
JSON-Objekte sowie interne Strukturzugriffe (etwa Listenlängen), nach lokalen Variablen geordnet. Die Variablennamen dienen nur der Zuordnung
zum Code, nicht als Paketfelder. Vitest liest die TypeScript-Syntax; pytest liest die
Python-Syntax und die expliziten Feldlisten. Ergänzen/Entfernen eines Zugriffs ohne Anpassung
dieses Blocks schlägt fehl. Die Tests verändern dafür auch Parserquellen im Speicher als
Negativkontrolle; sie vergleichen keine Quelltext-Hashes.
Verschachtelte Funktionen zählen zum umschließenden Leser. Konstante Schlüssel und Wertelisten
(etwa `FACES` für `panorama.faces` und `panorama.faceImages`) werden aufgelöst. Nicht auflösbare
Zugriffe brauchen eine begründete Ausnahme in der jeweiligen Testdatei; fehlende oder veraltete
Ausnahmen schlagen fehl. Numerische Literalindizes sind keine Feldnamen.

<!-- leser-felder -->
```json
{
  "typescript": {
    "web/src/manifest.ts": {
      "parseCloudFields:cc": ["attributes", "boundsWorld", "classes", "offset", "pointCount", "pointSourceIsScan", "scale", "url"],
      "parseCloudFields:fields": ["classes", "offset", "pointSourceIsScan"],
      "parseConversion:c": ["mode", "peakRssMb", "seconds"],
      "parseConversion:result": ["mode"],
      "parseCrs:c": ["declaredBy", "verticalDatum", "wkt"],
      "parseInitialView:iv": ["distance", "layers", "position", "target"],
      "parseInitialView:iv.layers": ["length"],
      "parseInitialView:m": ["initialView"],
      "parseManifest:m": ["schemaVersion"],
      "parseProjectId:m": ["projectId"],
      "parseProvenance:p": ["accuracy", "interpolated", "kind", "scaleSource", "scaleVerified"],
      "parseRahmenErklaert:f": ["declared", "reason"],
      "parseRevision:m": ["revision"],
      "parseTopview:t": ["heightPx", "pixelAnchor", "pixelSizeM", "upperLeftWorld", "url", "widthPx", "zMaxWorld"],
      "parseTopview:t.upperLeftWorld": ["length"],
      "parseUndulation:u": ["atOriginM", "grid", "maxDeviationM"],
      "parseV1:m": ["cloud", "conversion", "crs", "initialView", "originWorld", "stations", "topview"],
      "parseV1:stationsRaw": ["count", "url"],
      "parseV2:c": ["ok", "p50M", "p95M", "samples"],
      "parseV2:cloudIds": ["size"],
      "parseV2:crs": ["wkt"],
      "parseV2:frameRaw": ["crs", "originWorld", "undulation", "unit"],
      "parseV2:l": ["boundsWorld", "chunkCount", "count", "crs", "format", "frameCheck", "heightSystem", "id", "kind", "lodMethod", "mobileSizeBytes", "mobileTriangleCount", "mobileUrl", "pointcloudLayer", "positionStepM", "previewColor", "previewUrl", "provenance", "shDegree", "sizeBytes", "splatCount", "title", "triangleCount", "unsupported", "url"],
      "parseV2:l.boundsWorld": ["length"],
      "parseV2:layer": ["id"],
      "parseV2:layersRaw": ["length"],
      "parseV2:m": ["conversion", "frame", "initialView", "layers", "title", "topview", "views2d"],
      "parseV2:provenance": ["kind"],
      "parseV2:raw": ["startVisible"],
      "parseViews2d:v": ["count", "url"]
    },
    "web/src/stations.ts": {
      "isPose:p": ["rotationQuat", "translation"],
      "parsePanorama:dirs": ["nx", "ny", "nz", "px", "py", "pz"],
      "parsePanorama:idx": ["nx", "ny", "nz", "px", "py", "pz"],
      "parsePanorama:image": ["face"],
      "parsePanorama:images": ["length"],
      "parsePanorama:levels": ["length"],
      "parsePanorama:p": ["faceImages", "faceSize", "faces", "kind", "levelFile", "levels"],
      "parsePinhole:im": ["face", "focalLength", "imageHeight", "imageWidth", "kind", "pixelHeight", "pixelWidth", "pose", "principalPoint"],
      "parsePinhole:pp": ["length"],
      "parseStations:d": ["schemaVersion", "stations"],
      "parseStations:s": ["groundZ", "id", "images", "name", "panorama", "pointSourceId", "pose"]
    },
    "web/src/images.ts": {
      "parseImage:b": ["group", "id", "intrinsics", "label", "levels", "pose", "rev", "tiles"],
      "parseImage:i": ["focalPx", "height", "width"],
      "parseImage:levels": ["length"],
      "parseImage:t": ["levels", "size"],
      "parseImages:a": ["required", "status"],
      "parseImages:d": ["anonymization", "groups", "images", "schemaVersion"],
      "parseImages:g": ["id"],
      "parseImages:img": ["id"],
      "parseImages:x": ["count", "id", "title"]
    },
    "web/src/genauigkeit.ts": {
      "leseGenauigkeit:a": ["absolute", "distances", "report", "scale", "source"],
      "leseGenauigkeit:abs": ["cameraGroups", "controlResiduals", "status"],
      "leseGenauigkeit:abs.cameraGroups": ["length"],
      "leseGenauigkeit:absolut": ["kameragruppen", "passpunkte", "statistik", "status"],
      "leseGenauigkeit:e": ["errorPct", "name", "role"],
      "leseGenauigkeit:pass": ["n"],
      "leseGenauigkeit:q": ["created", "crs", "projectSha256", "software", "version"],
      "leseGenauigkeit:rep": ["filename", "sha256"],
      "leseGenauigkeit:sc": ["maxErrorPct", "n", "setFrom", "status"],
      "leseGenauigkeit:scale": ["maxErrorPct", "n", "setFrom", "status"],
      "statistik:m": ["xy", "z"],
      "statistik:r": ["x", "y", "z"],
      "statistik:s": ["max", "n", "rmse"]
    },
    "web/src/plan/deskriptor.ts": {
      "blatt:massstab": ["dpi", "n"],
      "blatt:res": ["length"],
      "blatt:scale": ["denominator", "dpi"],
      "blatt:tiles": ["count", "format", "levels", "resolutions", "scheme", "tileSizePx"],
      "blatt:title": ["length"],
      "blatt:v": ["georef", "heightPx", "id", "kind", "pxPerM", "scale", "tiles", "title", "widthPx"],
      "leseDeskriptor:b": ["id"],
      "leseDeskriptor:roh": ["formatVersion", "views"],
      "leseDeskriptor:roh.views": ["length"]
    }
  },
  "python": {
    "server/src/scanview_server/paket.py": {
      "_FELDER": ["alignment", "attributes", "boundsWorld", "chunkCount", "classes", "count", "crs", "format", "frameCheck", "heightSystem", "images", "lodMethod", "mesh", "mesh-tiles", "panoramas", "pointCount", "pointcloud", "shDegree", "splatCount", "splats", "triangleCount"],
      "ansichten2d": ["art"],
      "uebersicht": ["crs", "frame", "id", "kind", "layers", "provenance", "revision", "schemaVersion", "title", "undulation", "verticalDatum"]
    },
    "server/src/scanview_server/katalog.py": {
      "_karte": ["boundsWorld", "count", "crs", "frame", "kind", "layers", "pointCount", "projectId", "revision", "scanDate", "schemaVersion", "title", "topview", "verticalDatum", "wkt"]
    },
    "server/src/scanview_server/ansichten2d.py": {
      "blatt": ["count", "denominator", "dpi", "format", "heightPx", "id", "kind", "levels", "pxPerM", "resolutions", "scale", "scheme", "tileSizePx", "tiles", "title", "widthPx"],
      "hinweis_gueltig": ["count", "url", "views2d"],
      "lesen": ["formatVersion", "id", "views"]
    },
    "import/src/scanview_import/manifest_io.py": {
      "_KNOWN_V1_TOP_FIELDS": ["cloud", "conversion", "crs", "initialView", "originWorld", "projectId", "revision", "schemaVersion", "source", "stations", "topview"],
      "_als_startebene_zeigbar": ["format", "kind"],
      "cloud_of": ["cloud", "kind", "layers"],
      "migrate": ["schemaVersion"],
      "origin_of": ["frame", "originWorld"],
      "set_images": ["id", "layers"],
      "set_stations": ["id", "layers"],
      "start_sichtbar": ["id", "initialView", "layers", "schemaVersion", "startVisible"],
      "to_v2": ["cloud", "conversion", "count", "crs", "declaredBy", "initialView", "originWorld", "projectId", "revision", "source", "stations", "topview", "unit", "url", "verticalDatum", "wkt"],
      "write_manifest": ["frame", "layers", "undulation"]
    }
  }
}
```
