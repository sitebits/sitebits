// Maßstabsleiste der 2D-Ansicht: runde Länge (1, 2, 5 · 10^k m), die höchstens `maxPx` Bildschirmpixel breit
// ist. Reines Modul (Vitest). Ohne Georeferenz ist jedes Maß nur so gut wie der beim Import angegebene Wert
// (px/m oder Planmaßstab mit Scanauflösung) — die Leiste trägt dann die Kennzeichnung „Modellmaß, vorläufig“.
import type { Blatt } from './deskriptor';

export interface Leiste {
  laengeM: number;
  breitePx: number;
  text: string;
}

const zahl = new Intl.NumberFormat('de-DE', { maximumFractionDigits: 3 });

export function laengeText(m: number): string {
  if (m >= 1000) return `${zahl.format(m / 1000)} km`;
  if (m >= 1) return `${zahl.format(m)} m`;
  if (m >= 0.01) return `${zahl.format(Math.round(m * 1000) / 10)} cm`;
  return `${zahl.format(Math.round(m * 1e4) / 10)} mm`;
}

/**
 * @param bildPxJeSchirmPx Auflösung der Kartenansicht (Bildpixel je CSS-Pixel)
 * @param pxProM Bildpixel je Meter aus dem Deskriptor
 */
export function leiste(bildPxJeSchirmPx: number, pxProM: number, maxPx = 150): Leiste | null {
  if (!(bildPxJeSchirmPx > 0) || !(pxProM > 0) || !Number.isFinite(bildPxJeSchirmPx) || !Number.isFinite(pxProM)) return null;
  const mJePx = bildPxJeSchirmPx / pxProM;
  const roh = mJePx * maxPx;
  const k = Math.floor(Math.log10(roh));
  let laenge = 0;
  for (const f of [5, 2, 1]) {
    const l = f * 10 ** k;
    if (l <= roh * (1 + 1e-9)) { laenge = l; break; }
  }
  if (laenge === 0) laenge = 10 ** k;
  // Gleitkomma-Reste (0.30000000000000004) vor der Anzeige glätten.
  laenge = Number(laenge.toPrecision(12));
  return { laengeM: laenge, breitePx: Math.round(laenge / mJePx), text: laengeText(laenge) };
}

/** Kennzeichnung unter der Leiste; null, wenn das Maß belegt ist (Georeferenz, vorgesehen für 1.1). */
export function kennzeichnung(b: Blatt): string | null {
  if (b.pxProM === null) return null;
  if (b.georeferenziert) return null;
  const herkunft = b.massstab
    ? `aus Planmaßstab 1:${zahl.format(b.massstab.n)} bei ${zahl.format(b.massstab.dpi)} dpi`
    : 'aus dem beim Import angegebenen Wert';
  return `Modellmaß, vorläufig (${herkunft})`;
}
