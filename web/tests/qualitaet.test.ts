import { describe, expect, it } from 'vitest';
import { DESKTOP, GERAET, geraeteSpeicherGb, GRENZEN, QUALITAET, TOUCH } from '../src/geraet';
import type { Grenzen } from '../src/geraet';
import {
  adresseOhneStufe, angenommenGb, GESAMT_ANTEIL, grenzenFuer, sucheOhneStufe, istSchwach, leseStufe, maximalSumme, maximalWarnung,
  pixelVerhaeltnis, schattenKante, speichereStufe, speicherAnteil, SPLAT_SEITE, SPLAT_SEITEN_MAX, splatGrenzen, STUFE_SCHLUESSEL,
  stufeAus, STUFEN, WARNUNG_SCHWACH, WARNUNG_UNBEKANNT,
} from '../src/qualitaet';
import type { GeraetInfo, Stufe } from '../src/qualitaet';
import { splatBudget } from '../src/splatLayer';
import { befundLink } from '../src/befundLink';

const STANDARD = { desktop: DESKTOP, touch: TOUCH };
const GIB = 2 ** 30;
const desktop = (speicherGb?: number): GeraetInfo => ({ touch: false, speicherGb });
const touch = (speicherGb?: number): GeraetInfo => ({ touch: true, speicherGb });
const GERAETE: GeraetInfo[] = [desktop(), desktop(8), desktop(4), desktop(2), desktop(0.5), touch(), touch(8), touch(4), touch(1)];

const speicher = (werte: Record<string, string> = {}) => ({
  werte,
  getItem: (k: string) => werte[k] ?? null,
  setItem: (k: string, v: string) => { werte[k] = v; },
  removeItem: (k: string) => { delete werte[k]; },
});
const kaputt = {
  getItem: (): string | null => { throw new Error('gesperrt'); },
  setItem: (): void => { throw new Error('gesperrt'); },
  removeItem: (): void => { throw new Error('gesperrt'); },
};

describe('Stufenwahl', () => {
  it('ohne Link und Speicher gilt Standard; in Vitest (ohne Browser) also die bisherigen Desktop-Grenzen', () => {
    expect(leseStufe('', null)).toEqual({ stufe: 'standard', quelle: 'vorgabe' });
    expect(QUALITAET).toEqual({ stufe: 'standard', quelle: 'vorgabe' });
    expect(GERAET).toEqual({ touch: false, speicherGb: undefined });
    expect(GRENZEN).toBe(DESKTOP);
  });
  it('Link vor gespeichertem Wert vor Standard; Kurzformen wie q=max', () => {
    const s = speicher({ [STUFE_SCHLUESSEL]: 'hoch' });
    expect(leseStufe('?p=paket/&q=max', s)).toEqual({ stufe: 'maximal', quelle: 'link' });
    expect(leseStufe('?q=Sparsam', s)).toEqual({ stufe: 'sparsam', quelle: 'link' });
    expect(leseStufe('?p=paket/', s)).toEqual({ stufe: 'hoch', quelle: 'gespeichert' });
    expect(leseStufe('?q=standard', s)).toEqual({ stufe: 'standard', quelle: 'link' });
  });
  it('unbekannte Werte zählen nicht, gesperrter Speicher wirft nicht', () => {
    expect(stufeAus('turbo')).toBeNull();
    expect(stufeAus('')).toBeNull();
    expect(stufeAus(null)).toBeNull();
    expect(leseStufe('?q=turbo', speicher({ [STUFE_SCHLUESSEL]: 'hoch' })).stufe).toBe('hoch');
    expect(leseStufe('?q=turbo', speicher({ [STUFE_SCHLUESSEL]: '<script>' }))).toEqual({ stufe: 'standard', quelle: 'vorgabe' });
    expect(leseStufe('', kaputt)).toEqual({ stufe: 'standard', quelle: 'vorgabe' });
  });
  it('speichern: Standard löscht den Eintrag, gesperrter oder fehlender Speicher meldet false', () => {
    const s = speicher();
    expect(speichereStufe('maximal', s)).toBe(true);
    expect(s.werte).toEqual({ [STUFE_SCHLUESSEL]: 'maximal' });
    expect(leseStufe('', s).stufe).toBe('maximal');
    expect(speichereStufe('standard', s)).toBe(true);
    expect(s.werte).toEqual({});
    expect(speichereStufe('hoch', kaputt)).toBe(false);
    expect(speichereStufe('hoch', null)).toBe(false);
  });
  it('Neuladen: q fällt weg, Paket und Ansicht im Hash bleiben', () => {
    expect(adresseOhneStufe('https://x.test/viewer/?p=a%2Fb%2F&q=max#cam=1,2,3'))
      .toBe('https://x.test/viewer/?p=a%2Fb%2F#cam=1,2,3');
    const ohne = 'https://x.test/viewer/?p=/data/x/#cam=1';
    expect(adresseOhneStufe(ohne)).toBe(ohne);
    expect(adresseOhneStufe('https://x.test/?q=max&p=/data/x/&debug=1#cam=1')).toBe('https://x.test/?p=/data/x/&debug=1#cam=1');
    expect(adresseOhneStufe('https://x.test/?q=max#cam=1')).toBe('https://x.test/#cam=1');
    expect(sucheOhneStufe('?qq=1&q=hoch&p=a%2Fb')).toBe('?qq=1&p=a%2Fb');
    expect(sucheOhneStufe('')).toBe('');
  });
  it('Befundlink trägt die Qualitätsstufe des Absenders nicht weiter', () => {
    expect(befundLink({ origin: 'https://x.test', pathname: '/', search: '?p=/data/x/&q=max', hash: '#b=1' }))
      .toBe('https://x.test/?p=/data/x/#b=1');
  });
  it('Gerätespeicher nur als positive Zahl', () => {
    expect(geraeteSpeicherGb({ deviceMemory: 8 })).toBe(8);
    expect(geraeteSpeicherGb({ deviceMemory: '8' })).toBeUndefined();
    expect(geraeteSpeicherGb({ deviceMemory: 0 })).toBeUndefined();
    expect(geraeteSpeicherGb({})).toBeUndefined();
    expect(geraeteSpeicherGb(undefined)).toBeUndefined();
  });
});

describe('Standard = bisheriges Verhalten (Rückwärtskompatibilität; neu nur die gemessenen RAD-Abrufe)', () => {
  it('Standard liefert dieselben Objekte DESKTOP bzw. TOUCH, unabhängig vom Speicher', () => {
    for (const g of GERAETE) expect(grenzenFuer('standard', g, STANDARD)).toBe(g.touch ? TOUCH : DESKTOP);
  });
  it('Sichtschicht in Standard: die bisherigen festen Spark-Werte, vom Speicheranteil unberührt', () => {
    // Verhalten belegen splat-paged.test.ts (Spark-Optionen) und splat-budget.test.ts unverändert. Neu sind nur die
    // parallelen RAD-Abrufe am starken Gerät (gemessen, docs/public/qualitaetsstufe.md); schwach bleibt Sparks Vorgabe 3.
    expect(splatGrenzen('standard', false, 0.1)).toEqual({ dateiBytes: 256 * 2 ** 20, maxAnzahl: 1_000_000, seitenPlaetze: 1_048_576, lodAnzahl: 500_000, lodPixel: 1, abrufe: 6 });
    expect(splatGrenzen('standard', true, 0.1)).toEqual({ dateiBytes: 64 * 2 ** 20, maxAnzahl: 1_000_000, seitenPlaetze: 131_072, lodAnzahl: 100_000, lodPixel: 2, abrufe: 3 });
  });
  it('schwach = Touch oder ≤ 4 GB, fehlender Speicherwert zählt am Desktop als stark (wie vorher in splatLayer)', () => {
    expect(istSchwach(desktop())).toBe(false);
    expect(istSchwach(desktop(8))).toBe(false);
    expect(istSchwach(desktop(4))).toBe(true);
    expect(istSchwach(touch(8))).toBe(true);
  });
});

describe('Stufen sind geordnet', () => {
  // meshDateiBytes fehlt bewusst: am Desktop haben Sparsam bis Hoch keine Dateigrenze, Maximal die des Grafikbudgets (eigener Test).
  const steigend: (keyof Grenzen)[] = ['punkte', 'punkteMax', 'meshBytes', 'panoBytes', 'schattenKarte', 'kachelBytes', 'kachelObjekte', 'pixelVerhaeltnis'];
  const fallend: (keyof Grenzen)[] = ['punktVerfeinerung', 'meshMipsVerwerfen', 'kachelFehlerPx'];
  it.each(GERAETE.map((g) => [`${g.touch ? 'Touch' : 'Desktop'} ${g.speicherGb ?? '?'} GB`, g] as const))('%s: Sparsam ≤ Standard ≤ Hoch ≤ Maximal', (_, g) => {
    const reihe = STUFEN.map((s) => grenzenFuer(s, g, STANDARD));
    for (let i = 1; i < reihe.length; i++) {
      for (const k of steigend) expect(reihe[i]![k] as number, `${STUFEN[i]}.${k}`).toBeGreaterThanOrEqual(reihe[i - 1]![k] as number);
      for (const k of fallend) expect(reihe[i]![k] as number, `${STUFEN[i]}.${k}`).toBeLessThanOrEqual(reihe[i - 1]![k] as number);
      expect(reihe[i]!.punkte, `${STUFEN[i]} Startwert im Regler`).toBeLessThanOrEqual(reihe[i]!.punkteMax);
    }
  });
  it('Sichtschicht: Budgets steigen mit der Stufe, Pager in ganzen Seiten und höchstens 256 (WebGL2-Garantie)', () => {
    for (const [schwach, anteil] of [[true, 1], [false, 1], [false, 0.625], [false, 0.1]] as const) {
      const reihe = STUFEN.map((s) => splatGrenzen(s, schwach, anteil));
      for (let i = 1; i < reihe.length; i++) {
        for (const k of ['dateiBytes', 'maxAnzahl', 'seitenPlaetze', 'lodAnzahl'] as const) expect(reihe[i]![k]).toBeGreaterThanOrEqual(reihe[i - 1]![k]);
        expect(reihe[i]!.lodPixel).toBeLessThanOrEqual(reihe[i - 1]!.lodPixel);
      }
      for (const g of reihe) {
        expect(g.seitenPlaetze % SPLAT_SEITE).toBe(0);
        expect(g.seitenPlaetze).toBeLessThanOrEqual(SPLAT_SEITEN_MAX * SPLAT_SEITE);
        // Spark zeichnet nie mehr LoD-Gaussians, als der Pager fasst.
        expect(g.lodAnzahl).toBeLessThanOrEqual(g.seitenPlaetze);
        // Schwache Geräte nie über Sparks Vorgabe (je Abruf ein dekodierter Chunk im Speicher).
        expect(g.abrufe).toBeGreaterThanOrEqual(1);
        if (schwach) expect(g.abrufe).toBeLessThanOrEqual(3);
      }
    }
  });
  it('Sichtschicht Maximal: Pager wächst mit dem Speicheranteil, zwischen Hoch und 128 Seiten', () => {
    const seiten = (a: number): number => splatGrenzen('maximal', false, a).seitenPlaetze / SPLAT_SEITE;
    expect(seiten(1)).toBe(128);
    expect(seiten(0.75)).toBe(96);
    expect(seiten(0.1)).toBe(splatGrenzen('hoch', false).seitenPlaetze / SPLAT_SEITE);
  });
  it('Maximal auf schwachen Geräten bleibt über Hoch, aber unter Maximal am starken Desktop', () => {
    const stark = grenzenFuer('maximal', desktop(8), STANDARD);
    for (const g of [desktop(4), touch(), touch(8)]) {
      const m = grenzenFuer('maximal', g, STANDARD);
      expect(m.punkte).toBeLessThan(stark.punkte);
      expect(m.meshBytes).toBeLessThan(stark.meshBytes);
      expect(m.punkte).toBeGreaterThanOrEqual(grenzenFuer('hoch', g, STANDARD).punkte);
    }
    // Ohne Speicherangabe (Firefox, Safari) gilt der Desktop als 8 GB, Touch als 4 GB.
    expect(grenzenFuer('maximal', desktop(), STANDARD)).toEqual(stark);
    expect(grenzenFuer('maximal', touch(), STANDARD)).toEqual(grenzenFuer('maximal', touch(4), STANDARD));
    expect(speicherAnteil(desktop(64))).toBe(1);
  });
  it('Maximal am starken Desktop hebt die Budgets deutlich über Standard', () => {
    const m = grenzenFuer('maximal', desktop(8), STANDARD);
    expect(m.punkte).toBeGreaterThanOrEqual(4 * DESKTOP.punkte);
    expect(m.kachelBytes).toBeGreaterThanOrEqual(2 * DESKTOP.kachelBytes);
    expect(m.kachelFehlerPx).toBeLessThanOrEqual(DESKTOP.kachelFehlerPx / 4);
    // Die Objektgrenze des Kachel-LRU wächst mit dem Bytebudget, sonst greift sie vorher.
    expect(m.kachelObjekte * DESKTOP.kachelBytes).toBe(DESKTOP.kachelObjekte * m.kachelBytes);
    expect(splatGrenzen('maximal', false).seitenPlaetze).toBeGreaterThan(splatGrenzen('standard', false).seitenPlaetze);
  });
  it('Maximal: GLB-Vollstufe nur bis zum Grafikbudget (keine Mipmaps verworfen), auf jedem Gerät endlich', () => {
    for (const g of GERAETE) {
      const m = grenzenFuer('maximal', g, STANDARD);
      expect(m.meshMipsVerwerfen).toBe(0);
      expect(m.meshDateiBytes).toBe(m.meshBytes);
      // Touch: nie kleiner als in Hoch.
      if (g.touch) expect(m.meshDateiBytes).toBeGreaterThanOrEqual(grenzenFuer('hoch', g, STANDARD).meshDateiBytes);
    }
  });
});

describe('Maximal: Gesamtbudget und Warnung', () => {
  it('am Desktop mit 8 GB bleiben alle Budgets zusammen unter drei Vierteln des Speichers', () => {
    const summe = maximalSumme(desktop(8));
    expect(summe).toBeLessThanOrEqual(GESAMT_ANTEIL * 8 * GIB);
    // Mesh und Kacheln teilen sich das Volumen, statt jeweils voll zu bekommen.
    const m = grenzenFuer('maximal', desktop(8), STANDARD);
    expect(m.meshBytes + m.kachelBytes).toBeLessThanOrEqual(GESAMT_ANTEIL * 8 * GIB / 2);
  });
  it.each(GERAETE.map((g) => [`${g.touch ? 'Touch' : 'Desktop'} ${g.speicherGb ?? '?'} GB`, g] as const))('%s: Summe passt, sonst warnt Maximal vor Speichermangel', (_, g) => {
    const passt = maximalSumme(g) <= GESAMT_ANTEIL * angenommenGb(g) * GIB;
    if (!passt) expect(maximalWarnung(g)).toBe(WARNUNG_SCHWACH);
    if (istSchwach(g)) expect(maximalWarnung(g)).toBe(WARNUNG_SCHWACH);
  });
  it('Warnung: schwach → Speichermangel, Speicher unbekannt → Annahme 8 GB, starker Desktop mit Meldung → keine', () => {
    expect(maximalWarnung(desktop(8))).toBeNull();
    expect(maximalWarnung(desktop(64))).toBeNull();
    expect(maximalWarnung(desktop())).toBe(WARNUNG_UNBEKANNT);
    expect(maximalWarnung(desktop(4))).toBe(WARNUNG_SCHWACH);
    expect(maximalWarnung(touch())).toBe(WARNUNG_SCHWACH);
    expect(maximalWarnung(touch(8))).toBe(WARNUNG_SCHWACH);
  });
});

describe('WebGL-Grenzen', () => {
  it('Pixelverhältnis: höchstens Bildschirm und Stufe, Zeichenfläche unter der GL-Grenze, nie unter 1', () => {
    expect(pixelVerhaeltnis(2, 3, 1920, 16384)).toBe(2);
    expect(pixelVerhaeltnis(2, 1.25, 1920, 16384)).toBe(1.25);
    expect(pixelVerhaeltnis(2, 2, 5120, 8192)).toBeCloseTo(1.6);
    expect(pixelVerhaeltnis(2, 2, 10_000, 8192)).toBe(1);
    expect(pixelVerhaeltnis(2, Number.NaN, 1920, undefined)).toBe(1);
    expect(pixelVerhaeltnis(1.5, 2, 0, undefined)).toBe(1.5);
  });
  it('Schattenkarte: höchstens MAX_TEXTURE_SIZE', () => {
    expect(schattenKante(8192, 16384)).toBe(8192);
    expect(schattenKante(8192, 4096)).toBe(4096);
    expect(schattenKante(4096, undefined)).toBe(4096);
  });
});

describe('Sichtschicht-Budget je Stufe', () => {
  it('Standard ohne dritte Angabe = vorher; Maximal lässt größere nicht gepagte Dateien zu', () => {
    const groß = { splatCount: 3_000_000, sizeBytes: 200_000_000, shDegree: 0 };
    const stufen: Stufe[] = ['standard', 'maximal'];
    expect(stufen.map((s) => splatBudget(groß, false, splatGrenzen(s, false)))).toEqual([false, true]);
    expect(splatBudget(groß, false)).toBe(splatBudget(groß, false, splatGrenzen('standard', false)));
    // Auch Maximal hat eine Grenze: nicht gepagt über 8 Mio. nie, dafür ist RAD da.
    expect(splatBudget({ splatCount: 10_000_000, sizeBytes: 1 }, false, splatGrenzen('maximal', false))).toBe(false);
  });
});
