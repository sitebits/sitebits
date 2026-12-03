// Karte der 2D-Ansicht: OpenLayers mit Pixel-Projektion je Blatt (extent [0, -H, W, 0], y nach oben negativ,
// damit Bildzeilen nach unten laufen) und ol/source/XYZ mit eigenem TileGrid aus den geprüften `resolutions`
// des Deskriptors. Bewusst nur Quellen ohne Worker (XYZ → ImageTile, ein <img> je Kachel); die CSP von /plan
// verbietet Worker ohnehin (worker-src 'none'). Keine OL-Steuerelemente (Attribution, ScaleLine schreiben
// innerHTML mit Inline-Styles, die style-src 'self' verbietet) — Zoomknöpfe und Maßstab baut main.ts selbst.
// ol/ol.css bindet plan.css ein, nicht dieses Modul: sonst hinge das Stylesheet am gemeinsamen Chunk 'ol' und
// käme auch in den 3D-Viewer (der ol über Giro3D mitnutzt).
import OlMap from 'ol/Map';
import View from 'ol/View';
import TileLayer from 'ol/layer/Tile';
import XYZ from 'ol/source/XYZ';
import TileGrid from 'ol/tilegrid/TileGrid';
import Projection from 'ol/proj/Projection';
import DragPan from 'ol/interaction/DragPan';
import MouseWheelZoom from 'ol/interaction/MouseWheelZoom';
import PinchZoom from 'ol/interaction/PinchZoom';
import DoubleClickZoom from 'ol/interaction/DoubleClickZoom';
import KeyboardPan from 'ol/interaction/KeyboardPan';
import KeyboardZoom from 'ol/interaction/KeyboardZoom';
import type { Blatt } from './deskriptor';
import { KACHEL } from './deskriptor';

export interface Ansicht {
  /** Mitte in Bildpixeln (y nach unten) und Zoomstufe. */
  mitte: [number, number];
  zoom: number;
  /** Bildpixel je CSS-Pixel. */
  aufloesung: number;
}

export interface Karte {
  zeige(b: Blatt, vorlage: string, start?: { mitte?: [number, number]; zoom?: number }): void;
  zoomen(schritte: number): void;
  ganzesBlatt(): void;
  beiAenderung(f: (a: Ansicht) => void): void;
  beiBewegungsende(f: (a: Ansicht) => void): void;
  beiKachelfehler(f: () => void): void;
}

/** Zoomstufen: z = 0 zeigt das Bild doppelt so grob wie die gröbste Kachelstufe, bis 8-fach über Originalgröße. */
const MIN_AUFLOESUNG = 1 / 8;

export function erzeugeKarte(ziel: HTMLElement, wenigBewegung: () => boolean): Karte {
  const dauer = (): number => (wenigBewegung() ? 0 : 200);
  const map = new OlMap({
    target: ziel,
    controls: [],
    interactions: [
      new DragPan(),
      new PinchZoom(),
      new MouseWheelZoom({ duration: wenigBewegung() ? 0 : 250 }),
      new DoubleClickZoom({ duration: dauer() }),
      // Tastatur: Pfeiltasten verschieben, + und - zoomen; wirkt, wenn die Karte den Fokus hat
      // (keyboardEventTarget = Zielelement, tabindex setzt main.ts).
      new KeyboardPan({ duration: dauer(), pixelDelta: 96 }),
      new KeyboardZoom({ duration: dauer() }),
    ],
  });
  let schicht: TileLayer<XYZ> | null = null;
  let blattAusdehnung: [number, number, number, number] = [0, -1, 1, 0];
  const aenderung: ((a: Ansicht) => void)[] = [];
  const ende: ((a: Ansicht) => void)[] = [];
  const kachelfehler: (() => void)[] = [];

  const stand = (): Ansicht | null => {
    const v = map.getView();
    const c = v.getCenter();
    const z = v.getZoom();
    const r = v.getResolution();
    if (!c || z === undefined || r === undefined) return null;
    return { mitte: [c[0]!, -c[1]!], zoom: z, aufloesung: r };
  };

  map.on('moveend', () => { const a = stand(); if (a) for (const f of ende) f(a); });

  function zeige(b: Blatt, vorlage: string, start?: { mitte?: [number, number]; zoom?: number }): void {
    blattAusdehnung = [0, -b.hoehePx, b.breitePx, 0];
    const projektion = new Projection({ code: `sv-pixel-${b.id}`, units: 'pixels', extent: blattAusdehnung });
    const raster = new TileGrid({ extent: blattAusdehnung, origin: [0, 0], resolutions: b.aufloesungen, tileSize: KACHEL });
    const quelle = new XYZ({ url: vorlage, projection: projektion, tileGrid: raster, wrapX: false, interpolate: true, transition: wenigBewegung() ? 0 : 250 });
    quelle.on('tileloaderror', () => { for (const f of kachelfehler) f(); });
    // extent der Ebene = Bild: die auf 256 px aufgefüllten Randkacheln bleiben unsichtbar.
    const neu = new TileLayer({ source: quelle, extent: blattAusdehnung });
    if (schicht) map.removeLayer(schicht);
    schicht = neu;
    map.addLayer(neu);
    const view = new View({
      projection: projektion,
      extent: blattAusdehnung,
      constrainOnlyCenter: true,
      showFullExtent: true,
      maxResolution: b.aufloesungen[0]! * 2,
      minResolution: MIN_AUFLOESUNG,
      center: [b.breitePx / 2, -b.hoehePx / 2],
    });
    view.on('change:resolution', () => { const a = stand(); if (a) for (const f of aenderung) f(a); });
    map.setView(view);
    if (start?.mitte && start.zoom !== undefined) {
      view.setCenter([start.mitte[0], -start.mitte[1]]);
      view.setZoom(start.zoom);
    } else {
      ganzesBlatt();
    }
    const a = stand();
    if (a) for (const f of aenderung) f(a);
  }

  function ganzesBlatt(): void {
    map.updateSize();
    map.getView().fit(blattAusdehnung, { padding: [16, 16, 16, 16], duration: 0 });
  }

  function zoomen(schritte: number): void {
    const v = map.getView();
    const z = v.getZoom();
    if (z === undefined) return;
    v.animate({ zoom: v.getConstrainedZoom(z + schritte) ?? z + schritte, duration: dauer() });
  }

  return {
    zeige, zoomen, ganzesBlatt,
    beiAenderung: (f) => { aenderung.push(f); },
    beiBewegungsende: (f) => { ende.push(f); },
    beiKachelfehler: (f) => { kachelfehler.push(f); },
  };
}
