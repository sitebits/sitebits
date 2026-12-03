# 0019 Planmodell als Ebene: Rahmen durch Erklärung, nie messbar

- **Status:** angenommen
- **Datum:** 2026-12-01
- **Ergänzt:** [0001](0001-paketformat-v2-mit-ebenen.md) (dort: „Zwei Ebenen teilen einen Rahmen nur mit gleichem
  Koordinatensystem oder ausdrücklicher Erklärung plus bestandener Deckungsprüfung“)

## Kontext

Neben dem gemessenen Bestand (Punktwolke, Scan-Mesh, Sichtschicht) soll ein Planmodell im Viewer liegen: die
Soll-Geometrie aus einem BIM-/IFC-Modell, als GLB/OBJ importiert. Es darf nicht wie Bestand wirken. Wer es sieht,
muss erkennen, dass es nicht gemessen ist, und keine Messung darauf darf als Bestandsmaß erscheinen.

ADR 0001 lässt zwei Ebenen nur dann einen Rahmen teilen, wenn sie dasselbe Koordinatensystem haben oder der Rahmen
erklärt ist und die Deckungsprüfung besteht. Ein Planmodell kann diese Prüfung nicht bestehen. Es zeigt den Soll-Zustand,
der Bestand den Ist-Zustand, und gerade die Abweichung zwischen beiden ist der Befund.

## Entscheidung

1. **Kennzeichnung über die Herkunft.** Eine Mesh-Ebene (`kind: mesh`, `format: gltf`) mit
   `provenance.kind: "design"` ist ein Planmodell. Erlaubt ist das nur bei `kind: mesh`. Auf einer Punktwolke oder
   einer gekachelten Ebene (`mesh-tiles`) würde dort gemessen, deshalb lehnt der Viewer das Paket dann ab.
2. **Rahmen durch Erklärung.** Ein Planmodell deckt per Definition nicht am Bestand. Es teilt den Rahmen durch
   Erklärung: `frameCheck: {"declared": true, "reason": "…"}`. Eine bestandene Deckungsprüfung ist nicht nötig.
   Fehlt `frameCheck` oder ist es `null`, gilt die Ebene trotzdem als Planmodell. Ein Deckungsbeleg (`ok: true`)
   oder eine Erklärung ohne Grund wird abgelehnt.
3. **Nie messbar, immer gekennzeichnet.** Daraus folgt:
   - Im Ebenen-Panel steht „Planmodell – keine Messung“, darunter der erklärte Grund. „Modellmaß“ und
     Genauigkeitszeilen erscheinen dort nicht.
   - Messen, Fang, die Rückfrage vorn/hinten und die Fototiefe gehen durch das Planmodell hindurch auf den
     Bestand dahinter.
   - Der Deckkraft-Regler bleibt.
   - Server und Exporte geben einem Planmodell nie einen belegten Maßstab und keine Kennzahlen. Ein Eckpunkt
     darauf ergibt die Grundlage `angegeben` (eine Angabe aus dem Plan), nie `gemessen` oder `ungeprueft`,
     denn beide meinen eine Messung am Bestand. An der Messung steht der Hinweis „Planmodell – keine Messung“.
   - `paket_lesen` nennt Agenten je Ebene `herkunft`, beim Planmodell zusätzlich `messbar: false`.
4. **Darstellung.** Durchsichtigkeit aus dem GLB-Material (`alphaMode: BLEND`, `baseColorFactor.a`) wird übernommen
   und mit dem Regler multipliziert. Durchsichtige Flächen zeichnet Giro3D im Eimer TRANSPARENT nach der Punktwolke
   mit Tiefenschattierung (Reihenfolge OPAQUE → POINT_CLOUD → TRANSPARENT) und ohne Tiefenschreiben. Sie legen
   sich also über die Wolke, statt sie zu verdecken. Planmodell und Scan-Mesh teilen das Grafikbudget der
   Mesh-Ebenen (je Instanz, `web/src/geraet.ts`). Unter der Live-Sonne empfängt ein Planmodell Schatten, wirft
   aber keinen: geplante Geometrie soll den Bestand nicht verdunkeln.
5. **Soll/Ist-Abweichung ist eine eigene, spätere Auswertung.** Sie misst den Abstand zwischen Planmodell und
   Bestand mit eigenem Nachweis und ist kein Nebenprodukt des Messwerkzeugs.

## Konsequenzen

- **Ältere Viewer:** Viewer vor dieser Ergänzung kennen `design` nicht. Sie lehnen ein Paket mit Planmodell ganz ab:
  „project.json ungültig: Ebene <id>: provenance.kind "design" wird nicht unterstützt.“ Das ist fail-closed, ein
  Planmodell erscheint dort nie als Bestand. Das Paket ist dort aber auch nicht nutzbar. Viewer und Pakete einer
  Instanz kommen aus demselben Release, betroffen sind also nur Pakete, die an eine ältere Instanz gehen. Ein
  Vertrag, den ältere Viewer ohne Ablehnung lesen, bräuchte eine eigene Ebenenart (`ifc` ist reserviert) oder ein
  eigenes `format`. Dann zeigten sie die Ebene als „nicht unterstützt“ und lüden den Rest. Darüber ist noch
  nicht entschieden.
- Pakete ohne Planmodell sind unverändert. Die drei bisherigen Herkunftsarten gelten wie zuvor.
- Den Import (Kennzeichnung beim Hinzufügen, erklärter Rahmen) regelt der Import-Teil. Diese Entscheidung legt
  nur den Vertrag fest, den der Viewer liest.

## 1.1 mitgedacht

Damit Befunde später auf Bauteile zeigen können, behält der Import die Bauteil-IDs aus dem IFC (`GlobalId`, Typ,
Name) als glTF-Knotennamen bzw. `extras` der Knoten. Der Viewer verwirft sie heute nicht. Eine spätere
Soll/Ist-Auswertung kann ihre Abweichungen dann je Bauteil ausweisen, und ein Befund kann ein Bauteil statt einer
Koordinate nennen. Ein Treffer auf dem Planmodell zum Auswählen eines Bauteils wäre dann ein eigener, nicht
messender Pfad. Der Messausschluss bleibt davon unberührt.
