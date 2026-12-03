# Qualitätsstufe im Viewer

Mit der Qualitätsstufe stellen Sie ein, wie viel Speicher und Rechenleistung der Viewer nutzt.
Zur Wahl stehen **Sparsam**, **Standard**, **Hoch** und **Maximal**. Standard ist die bisherige
Einstellung je Gerät: Desktop-Rechner bekommen die Desktop-Budgets, Touch-Geräte (Handy, Tablet)
kleinere. Solange Sie nichts wählen, ändert sich nichts.

## Wählen

- **Im Viewer:** Panel „Ansicht“, Auswahl „Qualität“. Darunter steht, welche Stufe aktiv ist.
  Wirksam wird eine neue Stufe erst mit „Qualität anwenden (lädt neu)“. Die Seite lädt dann neu,
  die Ansicht bleibt erhalten. Beim Durchblättern der Auswahl mit den Pfeiltasten lädt nichts neu.
- **Gemerkt** wird die Wahl im Browser (`localStorage`, Schlüssel `sv-qualitaet`), je Browser und
  Gerät. „Standard“ löscht den Eintrag wieder.
- **Per Link** für Vorführungen: `?q=max` (auch `q=maximal`, `q=hoch`/`high`, `q=sparsam`/`min`,
  `q=standard`). Die Stufe aus dem Link gilt nur für diesen Aufruf und wird nicht gespeichert.
  Erst „Qualität anwenden“ übernimmt sie dauerhaft. Ein unbekannter Wert wird ignoriert.

Auf schwachen Geräten (Touch oder höchstens 4 GB gemeldeter Arbeitsspeicher) wird Maximal trotzdem
angewendet, aber mit Warnung: unter der Auswahl und einmal beim Laden als Ansage. Der Browser kann
den Tab dann wegen Speichermangels schließen. Meldet der Browser keinen Arbeitsspeicher (Firefox,
Safari), weist der Viewer an denselben Stellen darauf hin, dass Maximal mit 8 GB rechnet.

## Was die Stufen ändern

| Budget | Sparsam | Standard Desktop / Touch | Hoch Desktop | Maximal Desktop (8 GB) |
|---|---|---|---|---|
| Punktbudget (Start / Reglergrenze) | 0,5 Mio. / 5 Mio. | 1 / 0,5 Mio. / 5 Mio. | 3 Mio. / 10 Mio. | 20 Mio. / 40 Mio. |
| Verfeinerung der Punktwolke (Giro3D) | 1,5 | 1 | 0,75 | 0,5 |
| 3D Tiles: Bildfehler | 16 px | 8 / 16 px | 4 px | 2 px |
| 3D Tiles: Speicher | 256 MiB | 512 / 256 MiB | 1 GiB | 1,25 GiB |
| Mesh-Grafikspeicher | 256 MiB | 512 / 256 MiB | 1 GiB | 1,25 GiB |
| GLB-Vollstufe: größte Datei | – | – / 128 MiB | – | 1,25 GiB (= Mesh-Grafikspeicher) |
| Panoramen | 64 MiB | 256 / 64 MiB | 512 MiB | 768 MiB |
| Schattenkarte der Sonne | 2048² | 4096² / 2048² | 4096² | 8192² |
| Pixelverhältnis höchstens | 1 | 1 | 1,5 | 2 |
| Tiefenschattierung beim Start | aus | an | an | an |
| Gaussian Splat: LoD-Gaussians / Pager | 250.000 / 0,5 Mio. | 500.000 / 1 Mio. | 1,5 Mio. / 4,2 Mio. | 5 Mio. / 8,4 Mio. |
| Gaussian Splat: parallele RAD-Abrufe | 6 | 6 / 3 | 6 | 6 |

Die Tabelle zeigt Sparsam, Hoch und Maximal für Desktop-Rechner. Touch-Geräte bekommen in jeder
Stufe kleinere Werte. Die genauen Zahlen stehen in `web/src/qualitaet.ts`.

**Maximal** richtet sich nach dem gemeldeten Arbeitsspeicher (`navigator.deviceMemory`):

- Chrome meldet höchstens 8 GB, auch auf einer Workstation mit 64 GB.
- Firefox und Safari melden nichts. Dann gelten am Desktop 8 GB, auf Touch-Geräten 4 GB.
- Bei 4 GB halbieren sich Punktbudget und Speicherbudgets (Mesh, Tiles, Panoramen), auf
  Touch-Geräten gilt ein Viertel davon. Bildfehler und Verfeinerung werden dann etwas gröber
  (4 px, 0,75). Für die Splat-Ebene gelten ab 4 GB die kleineren Werte für schwache Geräte.
- Kein Wert fällt unter die Stufe Hoch.
- Zusammen bleiben die Maximal-Budgets unter drei Vierteln des angenommenen Speichers. Bei 8 GB
  sind es rund 5,8 GiB: Mesh und Tiles je 1,25 GiB, Panoramen 768 MiB, Schattenkarte 512 MiB,
  Pager 1,5 GiB, Punkte bis zur Reglergrenze rund 0,6 GiB (Schätzung: 16 Byte je Punkt). Wo das
  nicht reicht, weil die Werte von Hoch schon mehr brauchen, warnt der Viewer.

Den Grafikspeicher kann eine Webseite nicht abfragen. Der Viewer fragt deshalb die festen
WebGL-Grenzen des Geräts ab, sobald ein Renderer existiert:

- Die Schattenkarte bleibt unter `MAX_TEXTURE_SIZE`.
- Die Zeichenfläche bleibt unter `MAX_RENDERBUFFER_SIZE` und `MAX_VIEWPORT_DIMS`.

Der Pager der Splat-Ebene braucht keine Abfrage: Er belegt eine Schicht einer Array-Textur je
Seite (65.536 Plätze), und jede Stufe bleibt bei höchstens 256 Seiten. So viele Schichten
garantiert WebGL2.

Alle Werte jenseits von Standard sind Startwerte. Am Gerät gemessen sind sie noch nicht. Ausnahme
sind die parallelen RAD-Abrufe (siehe „Große Gaussian Splats“).

## Grenzen

- **Pixelverhältnis:** Giro3D 2.0.4 rendert mit Tiefenschattierung in ein Bild in CSS-Auflösung
  und skaliert es nur hoch. Ein höheres Pixelverhältnis brächte dort keine Schärfe. Es wirkt daher
  nur ohne Tiefenschattierung: bei Paketen ohne Punktwolke oder wenn Sie sie ausschalten. Mit
  Tiefenschattierung bleibt es bei 1.
- **Große Punktwolken** streamt der Viewer immer seitenweise (COPC). Das Punktbudget begrenzt,
  wie viele Punkte gezeichnet werden. Die Verfeinerung bestimmt, wie tief die Wolke nachlädt.
- **Große Meshes** gehören in 3D Tiles. Der Viewer lädt sie kachelweise, begrenzt durch Bildfehler
  und Kachelspeicher. Eine GLB-Vollstufe lädt er dagegen am Stück. Am Desktop gibt es dafür bis Hoch
  keine Dateigrenze, nur das Grafikbudget. In Maximal ist die größte Datei so groß wie das
  Mesh-Grafikspeicher-Budget: Maximal verwirft keine Mipmaps, eine größere Datei passte entpackt
  ohnehin nicht hinein. Eine ausgeblendete Kachelebene lädt keine Kacheln: beim Start ausgeblendet
  fordert sie erst nach dem Einblenden welche an, beim Ausblenden bricht sie laufende Abrufe ab.
- **Große Gaussian Splats** gehören in RAD. PLY und SPZ werden vollständig in den Speicher geladen,
  auch in Maximal (dann bis 8 Mio. Gaussians und 2 GiB). Nur RAD lädt seitenweise. Die Obergrenze
  des Pagers belegt der Viewer dabei sofort voll, im Arbeitsspeicher und auf der Grafikkarte: je Platz
  bis zu 96 Byte in beiden (zwei Texturen mit 16 Byte, dazu bis zu vier für Kugelflächenfunktionen).
  In Maximal (128 Seiten) sind das bis zu 768 MiB im Arbeitsspeicher und ebenso viel auf der
  Grafikkarte.
- **Parallele RAD-Abrufe:** Spark gibt einen Abrufplatz erst frei, wenn der Chunk geladen und
  dekodiert ist; die Reihenfolge bestimmt Spark selbst aus Blickrichtung und Entfernung (Wurzel-Chunk
  zuerst, also grob vor fein). Gemessen an einem Gaussian Splat mit 6,2 Mio. Gaussians in 127 Chunks
  (407 MB), Chromium mit Grafikkarte gegen einen lokalen Server über HTTP/1.1, nur diese Ebene,
  Median aus drei Läufen, Zeit bis alle für die Ansicht angeforderten Chunks geladen sind: Hoch
  4,8 s mit 3 Plätzen, 3,6 s mit 6, 3,3 s mit 8 und 12; Maximal 9,2 s mit 3, 7,7 s mit 6, 7,9 s mit
  8, 7,7 s mit 12. Mit Sparks Vorgabe von 3 Plätzen war nur in rund 40 % (Hoch) bzw. 33 % (Maximal)
  der Ladezeit überhaupt ein Abruf unterwegs. Warum mehr als 6 Plätze kaum noch etwas bringen, ist
  nicht untersucht; Chromium öffnet über HTTP/1.1 höchstens 6 Verbindungen je Host, über HTTP/2
  ist nicht gemessen. Bei 100 Mbit/s begrenzt die Leitung: Maximal 42 s mit 3 Plätzen, 37 s mit 6 (je ein Lauf;
  Untergrenze bei dieser Bandbreite rund 33 s). Starke Geräte nutzen 6 Plätze, schwache bleiben
  bei 3 (je Platz liegt ein dekodierter Chunk im Speicher).
- **Ladeanzeige des Gaussian Splat:** Nach dem ersten Bild zeigt die Statuszeile, wie viele der für
  die aktuelle Ansicht und Stufe angeforderten Chunks schon geladen sind, und meldet einmal
  „vollständig“. Das ist nicht die ganze Datei: Sparsam, Standard und Hoch laden bewusst nur so viel,
  wie Pager und LoD-Budget fassen, und eine neue Blickrichtung kann weitere Chunks verlangen.
- Der Zwischenspeicher für die Punktwolken-Daten in Giro3D (512 MB) lässt sich von außen nicht
  einstellen. In Maximal lädt der Viewer Daten, die aus diesem Speicher gefallen sind, deshalb
  öfter neu.
