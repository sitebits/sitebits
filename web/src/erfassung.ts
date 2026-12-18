/** Erfassungsart, keine Aussage über Aufnahme-/Maßstabsgenauigkeit. Weltmeter, je Eckpunkt. */
export interface Erfassung { art: 'vr'; zeigeunsicherheitM: number[]; massstab: 1 | 100 }
/** Ungemessene Startgrenze für die RMS-Streuung einer gehaltenen Zielposition in physischen Metern. */
export const MAX_ZEIGEUNSICHERHEIT_M = 0.05;
export function parseErfassung(value: unknown, anzahl: number): Erfassung {
  const r = value as Partial<Erfassung> | null;
  if (!r || typeof r !== 'object' || Array.isArray(r) || Object.keys(r).length !== 3 || r.art !== 'vr' ||
    (r.massstab !== 1 && r.massstab !== 100) || !Array.isArray(r.zeigeunsicherheitM) || r.zeigeunsicherheitM.length !== anzahl ||
    !r.zeigeunsicherheitM.every(x => typeof x === 'number' && Number.isFinite(x) && x >= 0 && x <= MAX_ZEIGEUNSICHERHEIT_M * r.massstab!))
    throw new Error('Ungültige VR-Erfassung');
  return { art: 'vr', massstab: r.massstab, zeigeunsicherheitM: [...r.zeigeunsicherheitM] };
}
export function erfassungHinweis(e: Erfassung, sprache: 'de' | 'en' = 'de'): string {
  const mm = (Math.max(...e.zeigeunsicherheitM) * 1000).toFixed(1);
  return sprache === 'en'
    ? `measured in VR ± ${mm} mm (pointing uncertainty) · 1:${e.massstab}`
    : `in VR gemessen ± ${mm.replace('.', ',')} mm (Zeigeunsicherheit) · 1:${e.massstab}`;
}
