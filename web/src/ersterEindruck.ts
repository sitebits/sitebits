import type { LayerRegistry } from './layers';

/** Zeitpunkte ab Navigationsstart, unabhängig vom später aufgebauten Debug-/E2E-Haken. */
export interface EindruckMarken { vorschauMs: number | null; erstesBildMs: number | null }

export interface EindruckUmgebung {
  jetzt(): number;
  frame(cb: FrameRequestCallback): number;
  reduziert(): boolean;
  spaeter(cb: () => void, ms: number): void;
}

const browser: EindruckUmgebung = {
  jetzt: () => performance.now(), frame: (cb) => requestAnimationFrame(cb),
  reduziert: () => matchMedia('(prefers-reduced-motion: reduce)').matches,
  spaeter: (cb, ms) => { setTimeout(cb, ms); },
};

/** Bildabruf sofort, Anzeige nach decode(). Die Bildantwort selbst durchläuft die serverseitige
 *  Paketfreigabe; Sitzung/Manifest dürfen die Anzeige nicht verzögern. Ein optionales Bild darf nie
 *  den Viewerstart blockieren. Zwei Frames trennen Einhängen und Messung (dazwischen liegt ein Paint). */
export function sofortbild(o: {
  url?: string; view: HTMLElement; meldung: HTMLElement; bild: HTMLImageElement;
}, zeit: EindruckUmgebung = browser) {
  const marken: EindruckMarken = { vorschauMs: null, erstesBildMs: null };
  const { bild, view, meldung } = o;
  let beendet = false;
  let ausgeblendet = false;
  let titel: string | undefined;
  let decodiert = false;
  let geplant = false;
  let startFertig = false;
  view.setAttribute('aria-busy', 'true');
  bild.className = 'sv-sofortbild';
  bild.hidden = true;
  const entfernen = (): void => {
    bild.remove();
    meldung.classList.remove('sv-laedt-mit-bild');
  };
  const ausblenden = (): void => {
    ausgeblendet = true;
    view.setAttribute('aria-busy', 'false');
    entfernen();
  };
  const anzeigen = (): void => {
    if (beendet || ausgeblendet || !decodiert || geplant) return;
    geplant = true;
    bild.alt = titel === undefined ? 'Projektvorschau' : `Ansicht: ${titel}`;
    zeit.frame(() => {
      if (beendet || ausgeblendet) return;
      view.append(bild);
      bild.hidden = false;
      meldung.classList.add('sv-laedt-mit-bild');
      zeit.frame(() => {
        if (!beendet && !ausgeblendet && bild.isConnected && !bild.hidden) marken.vorschauMs = zeit.jetzt();
      });
    });
  };
  const laden = (url: string): void => {
    if (beendet || ausgeblendet || bild.src) return;
    bild.fetchPriority = 'high';
    bild.src = url;
    void bild.decode().then(() => { decodiert = true; anzeigen(); }).catch(() => {
      // Fehlendes/kaputtes optionales Bild: normale Ladefläche, keine zusätzliche Fehlermeldung.
      entfernen();
    });
  };
  if (o.url) laden(o.url);
  return {
    marken,
    laden,
    projekt(t: string): void { titel = t; bild.alt = `Ansicht: ${t}`; anzeigen(); },
    erstesBild(): void {
      if (beendet) return;
      beendet = true;
      marken.erstesBildMs = zeit.jetzt();
      // Nur die Startmeldung entfernen, niemals einen inzwischen gesetzten Fehler/Messhinweis.
      if (meldung.textContent === 'Lade Projekt …') meldung.textContent = '';
      view.setAttribute('aria-busy', 'false');
      if (ausgeblendet || marken.vorschauMs === null || zeit.reduziert()) entfernen();
      else {
        bild.classList.add('sv-sofortbild-fertig');
        zeit.spaeter(entfernen, 240);
      }
    },
    // start() wartet nur auf Bediengriffe/Metadaten. Das Objekt darf danach weiter laden.
    startAbgeschlossen(): void {
      if (startFertig || beendet || ausgeblendet) return;
      startFertig = true;
      zeit.spaeter(() => { if (!beendet && !ausgeblendet) ausblenden(); }, 30_000);
    },
    // Kein Objekt mehr möglich oder Zeitgrenze: kein Erfolgsmesswert. Ein späteres echtes Bild zählt weiterhin.
    ausblenden,
    abbrechen(): void { beendet = true; ausblenden(); },
  };
}

export type ErsterEindruck = ReturnType<typeof sofortbild>;

/** Fehler einer Ebene dürfen die Vorschau anderer noch ladender Ebenen nicht entfernen. */
export function beobachteStartEbenen(reg: Pick<LayerRegistry, 'entries' | 'onChange'>, eindruck: ErsterEindruck): void {
  const pruefen = (): void => {
    if (eindruck.marken.erstesBildMs !== null) return;
    if (!reg.entries().some(e => e.supported && e.visible && e.opacity > 0 &&
      ['pointcloud', 'mesh', 'mesh-tiles', 'splats'].includes(e.kind))) eindruck.ausblenden();
  };
  reg.onChange(pruefen);
  pruefen();
}

/** Ergänzen statt Ersetzen: Messwerte bleiben beim späteren Aufbau der E2E-Schnittstelle erhalten. */
export function messhaken(ziel: { __scanview?: object }, werte: object): void {
  ziel.__scanview = Object.defineProperties(ziel.__scanview ?? {}, Object.getOwnPropertyDescriptors(werte));
}
