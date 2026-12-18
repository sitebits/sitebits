import { Vector3 } from 'three';
import type { Erfassung } from './erfassung';
import { MAX_ZEIGEUNSICHERHEIT_M } from './erfassung';
import { evaluate, MEASURE_LABEL, POINT_RANGE } from './measureStore';
import type { Measurement, MeasureKind, MeasureStore } from './measureStore';
import { measurementValues } from './measureList';
import type { Poi, PoiDraft } from './poiStore';
import type { XrMessTreffer } from './xrMessPick';

/** Ungemessene Startwerte: 400 ms halten, mindestens fünf unabhängig berechnete Treffer. */
export const HALTEN_MS = 400;
/** Obergrenze auch bei langsamen oder ausbleibenden Treffern. */
export const MAX_HALTE_MS = 2000;
export const MIN_TREFFER = 5;
export const PROBE_ABSTAND_MS = 40;
export const MAX_PROBEN = 16;
export const MAX_ECKPUNKTE = 1000;
export interface XrMessenAnbindung {
  store: MeasureStore;
  geaendert(): void;
  poi(d: PoiDraft): Poi | null;
  kategorien: readonly string[];
  vorbereiten?(): void;
}

/** Strikte Mehrheitsquelle; Minderheitsproben beeinflussen weder Punkt noch RMS. */
function mehrheit(proben: readonly XrMessTreffer[]): XrMessTreffer[] {
  const gruppen = new Map<string, XrMessTreffer[]>();
  for (const p of proben) {
    const key = `${p.quelle.source}:${p.quelle.layerId}`;
    const gruppe = gruppen.get(key) ?? []; gruppe.push(p); gruppen.set(key, gruppe);
  }
  return [...gruppen.values()].find(g => g.length > proben.length / 2) ?? [];
}

/** Weltpunkte und RMS enthalten die Rig-Skala; die Grenze gilt physisch. */
export function halteErgebnis(alle: readonly XrMessTreffer[], massstab: 1 | 100 = 1): { treffer: XrMessTreffer; rms: number } {
  if (alle.length < MIN_TREFFER) throw new Error('Zu wenige Treffer – erneut ruhig halten');
  const proben = mehrheit(alle);
  if (proben.length < MIN_TREFFER || alle.some(p => !p.punkt.toArray().every(Number.isFinite)))
    throw new Error('Quelle gewechselt – erneut zielen');
  const quelle = proben[0]!.quelle;
  // Lokale Differenzen erhalten bei UTM-Koordinaten die Double-Präzision.
  const ursprung = proben[0]!.punkt;
  const mittel = proben.reduce((s, p) => s.add(p.punkt.clone().sub(ursprung)), new Vector3()).divideScalar(proben.length).add(ursprung);
  const rms = Math.sqrt(proben.reduce((s, p) => s + p.punkt.distanceToSquared(mittel), 0) / proben.length);
  if (rms > MAX_ZEIGEUNSICHERHEIT_M * massstab) throw new Error('Zu große Zeigeunsicherheit – erneut ruhig halten');
  return { treffer: { punkt: mittel, quelle: { ...quelle } }, rms };
}

export function erstelleXrMessung(o: XrMessenAnbindung) {
  let modus: MeasureKind | 'poi' | null = null, kategorie = o.kategorien[0] ?? '';
  let punkte: XrMessTreffer[] = [], unsicherheiten: number[] = [], massstab: 1 | 100 = 1;
  let halten: { start: number; proben: XrMessTreffer[]; letzte: number; gueltig: boolean; massstab: 1 | 100 } | null = null;
  let hinweis = '', nummer = 0, textCache: string | null = null;
  let punktCache: Vector3[] | null = null;
  const abbrechen = (): void => { halten = null; punkte = []; punktCache = null; textCache = null; unsicherheiten = []; hinweis = ''; };
  const auswerten = (): Measurement => evaluate('VR', modus as MeasureKind, punkte.map(p => p.punkt.toArray()), punkte.map(p => p.quelle),
    { art: 'vr', zeigeunsicherheitM: unsicherheiten, massstab });
  return {
    get modus() { return modus; },
    get haelt() { return halten !== null; },
    get punkte() { return punktCache ??= punkte.map(p => p.punkt.clone()); },
    get text(): string {
      if (hinweis) return hinweis;
      if (textCache !== null) return textCache;
      if (!modus) return '';
      if (modus === 'poi') return `Befund: ${kategorie} · ruhig halten`;
      try { return textCache = `${MEASURE_LABEL[modus]}: ${measurementValues(auswerten())[0]}`; }
      catch { return textCache = `${MEASURE_LABEL[modus]}: ${punkte.length} Punkte · halten`; }
    },
    waehlen(art: MeasureKind | 'poi', kat?: string): void {
      abbrechen(); modus = art; kategorie = kat ?? kategorie; o.vorbereiten?.();
    },
    abbrechen(): void { abbrechen(); modus = null; },
    unterbrechen(): void { if (halten) hinweis = 'Halten abgebrochen – erneut zielen'; halten = null; },
    zurueck(): void { halten = null; punkte.pop(); punktCache = null; textCache = null; unsicherheiten.pop(); hinweis = ''; },
    starten(zeit: number, skala: 1 | 100): void {
      if (!modus || halten) return;
      if (punkte.length && skala !== massstab) { hinweis = 'Maßstab geändert – Messung neu beginnen'; return; }
      if (modus !== 'poi' && punkte.length >= Math.min(MAX_ECKPUNKTE, POINT_RANGE[modus][1])) { hinweis = 'Fertig wählen oder Punkt zurück'; return; }
      halten = { start: zeit, letzte: -Infinity, proben: [], gueltig: false, massstab: skala }; hinweis = 'Ruhig halten …';
    },
    probe(zeit: number, treffer: XrMessTreffer | null): void {
      if (!halten) return;
      halten.letzte = zeit; halten.gueltig = treffer !== null;
      if (halten.proben.length >= MAX_PROBEN) halten.proben.shift();
      if (treffer) halten.proben.push({ punkt: treffer.punkt.clone(), quelle: { ...treffer.quelle } });
    },
    weiter(zeit: number, skala: 1 | 100): void {
      if (!halten) return;
      if (skala !== halten.massstab) { halten = null; hinweis = 'Maßstab geändert – erneut zielen'; return; }
      if (zeit - halten.start < HALTEN_MS) return;
      if (zeit - halten.start < MAX_HALTE_MS && (mehrheit(halten.proben).length < MIN_TREFFER
        || (halten.gueltig && zeit - halten.letzte > 2 * PROBE_ABSTAND_MS))) return;
      const h = halten; halten = null;
      try {
        if (!h.gueltig || zeit - h.letzte > 2 * PROBE_ABSTAND_MS) throw new Error('Ziel verloren – erneut zielen');
        const { treffer, rms } = halteErgebnis(h.proben, h.massstab); massstab = h.massstab;
        if (modus === 'poi') {
          const erfassung: Erfassung = { art: 'vr', zeigeunsicherheitM: [rms], massstab };
          const p = o.poi({ title: `VR-Befund ${++nummer}`, category: kategorie, note: '', position: treffer.punkt.toArray(), positionSource: treffer.quelle, station: null, erfassung });
          hinweis = p ? `${p.title} gespeichert` : 'Befund nicht gespeichert';
        } else { punkte.push(treffer); punktCache = null; textCache = null; unsicherheiten.push(rms); hinweis = ''; }
      } catch (e) { hinweis = e instanceof Error ? e.message : String(e); }
    },
    fertig(): void {
      halten = null;
      if (!modus || modus === 'poi') return;
      try {
        const m = auswerten();
        o.store.addGeometry(m.kind, m.points, m.pointSources, m.erfassung);
        o.geaendert(); abbrechen(); hinweis = `${measurementValues(m)[0]} gespeichert`;
      } catch (e) { hinweis = e instanceof Error ? e.message : String(e); }
    },
  };
}
