# Mesh-Ebenen im Viewer

Pakete aus dem Mesh-Import Weg A können eine Punktwolke und eine oder mehrere
Mesh-Oberflächen im gleichen Koordinatenrahmen enthalten. Der Viewer zeigt zuerst
die Vorschau. Beim Heranzoomen lädt er einmalig die Vollstufe nach und ersetzt die
Vorschau, sobald sie bereit ist.

Im Ebenen-Register schalten Sie jede Ebene einzeln ein oder aus und stellen ihre
Deckkraft ein. Die angezeigten Zahlentasten schalten dieselben Ebenen. Bei Meshes
aktiviert „Schattierung“ eine beleuchtete Oberfläche; standardmäßig bleiben die
Farben ohne zusätzliche Beleuchtung erhalten. Die Ebenenwahl bleibt beim Nachladen
und beim Wechsel in ein Standpunkt-Panorama erhalten.

Vertexfarben eines Meshes erscheinen so satt wie dieselben Farben in Punktwolke und Splat:
der Import speichert sie im glTF wie vorgeschrieben linear (16 Bit, damit dunkle Töne nicht
in Stufen zerfallen). Pakete, die vor dieser Korrektur importiert wurden, zeigen
Vertexfarben-Meshes zu hell und ausgewaschen; ein Neuimport des Meshes behebt das.

Scan-Meshes werden immer doppelseitig gezeichnet. Einseitig rekonstruierte Flächen — dünne
Gitter, Laub, nur von einer Seite gescannte Wände — zeigen so auch ihre Rückseite, etwa die
Innenseite einer gegenüberliegenden Fläche durch eine Gitteröffnung; Schattierung,
Normalen-Ansicht und Messen behandeln die Rückseite wie die Vorderseite. Planmodelle werden
so gezeichnet, wie ihre Datei es festlegt.

„Einrahmen“ richtet die Ansicht auf die gewählte Ebene aus. `F` rahmt alle sichtbaren
Geometrie-Ebenen gemeinsam. Ohne vorgegebene Startansicht beginnt der Viewer mit
diesem gemeinsamen Rahmen; eine Startansicht im Paket oder im Link hat Vorrang.
Die Schnittbox beschneidet Punktwolke und Meshes gemeinsam, auch nach dem Nachladen.

## Herkunft und Messen

Die Untertitel der Ebenen erläutern die Herkunft. „Modellmaß – Maßstab nicht belegt“
bedeutet, dass keine belastbare metrische Skalierung belegt ist. „Oberfläche teils
interpoliert“ weist auf ergänzte Oberflächenbereiche hin. Solche Hinweise sind bei
der Beurteilung von Abständen und Oberflächen zu berücksichtigen.

Messungen und POIs treffen sichtbare Mesh-Ebenen auf ihrer **Vollstufe**.
Ein aktives Messwerkzeug lädt diese sofort nach. Vor Ende des Ladens gibt es
keinen Ersatzwert aus der Vorschau: „Feinste Stufe nicht rechtzeitig — erneut
klicken“. Die Schnittbox gilt auch für Messpunkte.

Ohne Fang gilt der Schnittpunkt mit der Fläche unter dem Mauszeiger. Die Taste
`E` schaltet den Fang ein: Liegt ein Vertex des getroffenen Dreiecks höchstens
8 Pixel vom Klick entfernt, rastet der Punkt genau darauf ein, sonst auf
Merkmalskanten (Diederwinkel ab 30°); gewöhnliche Dreieckskanten bleiben
unberücksichtigt. Aus der Ferne sind 8 Pixel auf einem vereinfachten Modell
mehrere Zentimeter — der Fang ist deshalb nur auf Wunsch an. Gleichstände werden über den kleineren Vertex- bzw. Kantenindex
aufgelöst. Bei zwei Flächen lässt sich wie bisher die vordere oder hintere wählen.

In gemischten Szenen zählt die nächste Datenfläche entlang des Klickstrahls.
Liegen Punktwolke und Mesh höchstens 5 mm auseinander, entscheidet „Messen auf“
im Werkzeugbereich: **Automatisch (Punktwolke vor Mesh)**, **Punktwolke** oder
**Mesh**. Die Auswahl bleibt beim Neuladen erhalten. Im Panorama misst stets
nur die Punktwolke der Station; Meshes bleiben eine sichtbare Überlagerung.

Die Messliste zeigt zu jedem Eckpunkt seine Ebene. JSON und CSV (Spalte „Quelle“)
führen die Herkunft mit, ebenso Server, MCP und Git-Export. „unbekannt“ bezeichnet
alte Daten ohne Quellenangabe; ihre Herkunft wird nicht geraten. Die Koordinaten
im Deep-Link bleiben unverändert und enthalten keine Herkunft.

Messwerte aus Ebenen ohne belegten Maßstab tragen „Modellmaß — Maßstab nicht belegt“
mit der deklarierten Quelle. Messwerte aus interpolierten Meshes tragen zusätzlich
„Modelloberfläche (teils interpoliert)“, Messwerte aus einer per `wolke-aus-mesh` abgeleiteten
Punktwolke „Punktwolke aus Mesh abgeleitet (interpoliert)“. Die Hinweise stehen an Messwerten,
in der Liste und im Export. Innere Stimmigkeit zwischen Mesh und Wolke belegt
keine absolute Messgenauigkeit. Ein Paket kann auch ganz ohne Punktwolke nur aus
Meshes bestehen. Lage und Maßstab sind dann nicht belegt, und die Ebenen tragen
den Hinweis „Modellmaß“.

## Planmodell (Soll-Geometrie)

Ein Planmodell ist die Soll-Geometrie aus einem BIM-/IFC-Modell, als Mesh-Ebene
importiert. Es liegt neben dem gemessenen Bestand im selben Rahmen, ist aber
keine Messung. Im Paket ist es eine Mesh-Ebene mit `provenance.kind: "design"`.
Seine Lage ist erklärt, nicht geprüft:
`frameCheck: {"declared": true, "reason": "…"}`. Ein Planmodell deckt per
Definition nicht am Bestand ([ADR 0019](../entscheidungen/0019-planmodell-als-ebene.md)).

- Im Ebenen-Register steht „Planmodell – keine Messung“, darunter der erklärte
  Grund. Genauigkeitszeilen und „Modellmaß“ erscheinen dort nicht.
- Messen, POIs und der Fang (`E`) gehen durch das Planmodell hindurch und treffen
  den Bestand dahinter. Ist nur das Planmodell sichtbar, gibt es keinen Messpunkt.
- Die Deckkraft lässt sich wie bei jeder Mesh-Ebene einstellen. Durchsichtige
  Materialien aus dem GLB (`alphaMode: BLEND`, etwa Glas) bleiben durchsichtig,
  der Regler wirkt zusätzlich. Durchsichtige Flächen werden nach der Punktwolke
  gezeichnet und legen sich über sie, statt sie zu verdecken.
- Planmodell und Scan-Mesh teilen das Grafikbudget der Meshes.
- Messwerte mit einem Eckpunkt auf einem Planmodell, etwa aus alten Links oder
  über die API, tragen „Planmodell – keine Messung“. Server und Exporte führen sie
  mit der Grundlage `angegeben`, nie als gemessen. `paket_lesen` nennt die Herkunft jeder Ebene (`herkunft`),
  beim Planmodell zusätzlich `messbar: false`.
- Die Abweichung zwischen Soll und Ist ist eine eigene, spätere Auswertung.

Ältere Viewer kennen `design` nicht und lehnen ein Paket mit Planmodell ganz ab
(„provenance.kind "design" wird nicht unterstützt“). Ein Planmodell erscheint dort
also nie als Bestand, das Paket öffnet sich dort aber gar nicht.

## Planmodell importieren

Ein Planmodell kommt mit `scanview-import add --planmodell --rahmen-erklaert "<Begründung>"` ins
Paket (GLB/glTF, OBJ, PLY oder STL). Der Import schreibt `provenance.kind: "design"` und
`frameCheck: {"declared": true, "reason": "…"}`; eine Deckungsprüfung gegen die Punktwolke gibt
es nicht. Er prüft nur grob, ob das Modell im Bereich des Pakets liegt (gegen falsches
Koordinatensystem oder falsche Einheit). Durchsichtige glTF-Materialien bleiben durchsichtig;
Modelle ohne Farbe werden kühl blaugrau `#7FA7C9` (oder `--planfarbe`) und mit der Deckkraft 0,35
(oder `--deckkraft`) ausgeliefert, damit der Bestand durchscheint. Unter der Live-Sonne wirft ein
Planmodell keinen Schatten auf den Bestand. Liegt das Modell in einem anderen
Achsen- oder Maßrahmen (etwa y oben, lokaler Nullpunkt), bringt `--quellrahmen DATEI.json` es
vorher in den Paketrahmen. Details: `import/README.md`, Abschnitte „Planmodell“ und „Quellrahmen“.

## Grenzen und Ladefehler

Unterstützt werden glTF-Meshes aus Import Weg A mit Meshopt-Kompression und
KTX2-Texturen. Andere Mesh-Formate bleiben im Register als nicht unterstützt sichtbar;
die übrigen Ebenen können weiter genutzt werden. PNG-/JPEG-Texturen im Mesh werden
abgelehnt, die betroffene Ebene wird gesperrt.

Kann der Browser komprimierte Texturen nicht darstellen, bleibt die Vorschau sichtbar;
die Vollstufe wird nicht geladen. Der Viewer reserviert für alle Meshes zusammen
in der Qualitätsstufe Standard höchstens 512 MiB Grafikspeicher (Touch-Geräte 256 MiB), zusätzlich
zum getrennten Panorama-Budget; andere Stufen siehe [Qualitätsstufe](qualitaetsstufe.md).
Bei einem Ladefehler oder zu großer Vollstufe bleibt die Vorschau nutzbar. Der Viewer
zeigt einen Hinweis und versucht die Vollstufe in derselben Sitzung nicht erneut.
Nach Behebung der Ursache startet ein Neuladen der Seite eine neue Sitzung.
