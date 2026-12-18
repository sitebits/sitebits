# VR-Ansicht (experimentell)

Seit 0.14.0 lassen sich Projekte im Browser einer VR-Brille ansehen und vermessen. Die Funktion ist
**experimentell**. Geprüft ist sie bisher nur im Immersive Web Emulator, also Browser-Tests mit
nachgebildetem Gerät. An einer echten Brille ist sie noch nicht abgenommen. Bildrate, Lesbarkeit
des Menüs und Komfort sind deshalb nicht gemessen. Alle Komfort- und Leistungswerte unten sind
Startwerte.

## Starten

1. Projekt im Browser der Brille öffnen, an die Adresse `?xr=1` anhängen, z. B.
   `…/ansicht?p=/data/<projekt>/&xr=1`. Der Link aus dem Portal lässt sich dafür einfach ergänzen.
2. Meldet der Browser WebXR (`immersive-vr`), erscheint der Knopf **„In VR ansehen“**.

Ohne `?xr=1` ändert sich nichts, und das VR-Modul wird nicht geladen. Nach dem Ende der Sitzung
kehrt die Desktop-Ansicht unverändert zurück.

## Sehen und bewegen

- **Daten:** Punktwolke, Mesh und Gaussian Splats erscheinen in echter Größe (1:1). Ein eigenes
  Leistungsprofil gilt in der Brille: weniger Punkte und Splats, keine Schatten und keine
  Tiefenschattierung.
- **Teleport:** Mit dem Zeigestrahl auf eine waagerechte Fläche zielen und auslösen. Der Wechsel
  wird kurz abgeblendet.
- **Drehen:** in Schritten von 30°.
- **Bedienung:** Controller, Handgeste (Daumen und Zeigefinger zusammen, „Pinch“) oder Blick plus
  Pinch, je nach Gerät.
- **Menü an der linken Hand:**
  - „VR verlassen“ und „Zurück zum Start“.
  - Tischmodell 1:100 und zurück auf 1:1.
  - Sprung zu den Scan-Stationen, dort mit Panorama um den Kopf.
  - Ebenen ein- und ausschalten.

## Messen mit Beleg

In der Brille lassen sich Strecke, Höhe, Fläche, Polylinie und Winkel auf Punktwolke oder Mesh
messen, und es lassen sich Befunde setzen.

- **Punkt setzen:** auf die Stelle zielen und kurz ruhig halten, rund eine halbe Sekunde.
  Während des Haltens nimmt der Viewer mehrere Treffer und setzt den Punkt auf ihren Mittelwert.
- **Zeigeunsicherheit:** Die Streuung dieser Treffer wird je Eckpunkt gespeichert.
  - Liegt sie über 5 cm (im Tischmodell über 5 m), wird der Punkt nicht gesetzt: „erneut ruhig
    halten“.
  - Wechselt der Strahl während des Haltens die Ebene (etwa von Mesh zu Punktwolke), wird der
    Punkt ebenfalls nicht gesetzt.
- **Vermerk:** Messungen aus der Brille tragen den Vermerk **„in VR gemessen ± x mm“**, und zwar
  in der Messliste, in CSV, JSON und XLSX, im Git-Export, über die API und den MCP-Server.

Der Vermerk beschreibt nur, wie ruhig gezielt wurde. Die Genauigkeit der Daten selbst
(Georeferenz, Prüfstand) bleibt davon getrennt und wird wie am Desktop angegeben. In der API steht
die Erfassung im optionalen Feld `erfassung` (`art: "vr"`, `zeigeunsicherheitM` je Eckpunkt,
`massstab` 1 oder 100). Setzen darf es nur eine Viewer-Sitzung.

## Grenzen

- Experimentell, ohne Abnahme an einer echten Brille. Rückmeldungen von echten Geräten sind
  willkommen.
- Nur WebXR im Browser, keine eigene App.
- 2D-Ansichten und Dokumente gibt es in der Brille nicht, sie bleiben dem Bildschirm vorbehalten.
