// Ehrliche Ladeanzeige des RAD-Splat: wie viele der Chunks, die Spark für die aktuelle Ansicht und Stufe
// angefordert hat, schon im Pager liegen. Das ist nicht „die ganze Datei“: Standard lädt bewusst nur einen Teil
// (qualitaet.ts seitenPlaetze/lodAnzahl), und jede neue Blickrichtung kann weitere Chunks verlangen.
//
// Nur öffentliche Spark-Schnittstellen (SplatPager.fetchPriority, getSplatsChunk, maxPages, isPending): Spark füllt
// fetchPriority nach jeder LoD-Traversierung neu, in Prioritätsreihenfolge; mehr als maxPages Einträge lädt der Pager
// nie gleichzeitig (driveFetchers), also zählen nur die ersten maxPages.

/** Ausschnitt des Spark-SplatPagers, den die Anzeige liest (Typ-Duck, damit Tests ohne Spark laufen). */
export interface PagerSicht<S> {
  readonly maxPages: number;
  fetchPriority: readonly { splats: S; chunk: number }[];
  getSplatsChunk(splats: S, chunk: number): unknown;
  isPending(): boolean;
}

export interface SplatStand {
  /** Für diese Ansicht angeforderte Chunks (höchstens maxPages). */
  benoetigt: number;
  /** Davon schon im Pager. */
  geladen: number;
  /** Abrufe laufen oder warten auf Spark (Dekodieren, Hochladen, LoD-Baum). */
  laedt: boolean;
}

/** Stand für einen Gaussian Splat; doppelte Einträge zählen einmal. */
export function splatStand<S>(pager: PagerSicht<S>, splats: S): SplatStand {
  const gesehen = new Set<number>();
  let geladen = 0;
  for (const { splats: s, chunk } of pager.fetchPriority) {
    if (gesehen.size >= pager.maxPages) break;
    if (s !== splats || gesehen.has(chunk)) continue;
    gesehen.add(chunk);
    if (pager.getSplatsChunk(s, chunk) !== undefined) geladen++;
  }
  return { benoetigt: gesehen.size, geladen, laedt: pager.isPending() };
}

/** Fertig für diese Ansicht: nichts mehr unterwegs und alles Angeforderte im Pager. */
export function splatFertig(s: SplatStand): boolean {
  return !s.laedt && s.geladen >= s.benoetigt;
}

/** Anzeigetext, solange Details fehlen; null, wenn die Ansicht vollständig ist. */
export function splatFortschrittText(s: SplatStand): string | null {
  if (splatFertig(s)) return null;
  if (s.benoetigt === 0) return 'Details des Gaussian Splat werden angefordert …';
  const prozent = Math.min(99, Math.floor((100 * s.geladen) / s.benoetigt));
  return `Details des Gaussian Splat ${prozent} % (${s.geladen} von ${s.benoetigt} Abschnitten)`;
}

export const SPLAT_VOLLSTAENDIG = 'Gaussian Splat für diese Ansicht vollständig geladen.';
