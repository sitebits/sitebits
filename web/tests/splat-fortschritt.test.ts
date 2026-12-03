import { describe, expect, it } from 'vitest';
import { splatFertig, splatFortschrittText, splatStand } from '../src/splatFortschritt';
import type { PagerSicht } from '../src/splatFortschritt';

/** Pager-Attrappe: Priorität wie Spark (Chunk 0 zuerst), geladen = Menge der Chunks im Pager. */
function pager(o: { maxPages: number; prio: [string, number][]; geladen: [string, number][]; pending?: boolean }): PagerSicht<string> {
  const drin = new Set(o.geladen.map(([s, c]) => `${s}:${c}`));
  return { maxPages: o.maxPages, fetchPriority: o.prio.map(([splats, chunk]) => ({ splats, chunk })),
    getSplatsChunk: (s, c) => (drin.has(`${s}:${c}`) ? { page: 0, lru: 0 } : undefined), isPending: () => o.pending ?? false };
}

describe('splatStand', () => {
  it('zählt nur die angeforderten Chunks der eigenen Schicht, die im Pager liegen', () => {
    const p = pager({ maxPages: 8, prio: [['a', 0], ['b', 0], ['a', 3], ['a', 1], ['b', 2]], geladen: [['a', 0], ['a', 1], ['b', 2], ['a', 9]] });
    expect(splatStand(p, 'a')).toEqual({ benoetigt: 3, geladen: 2, laedt: false });
    expect(splatStand(p, 'b')).toEqual({ benoetigt: 2, geladen: 1, laedt: false });
  });

  it('begrenzt auf maxPages wie Sparks driveFetchers (was darüber liegt, lädt der Pager nie)', () => {
    const prio: [string, number][] = Array.from({ length: 10 }, (_, i) => ['a', i]);
    const p = pager({ maxPages: 4, prio, geladen: prio.slice(0, 4) });
    const stand = splatStand(p, 'a');
    expect(stand).toEqual({ benoetigt: 4, geladen: 4, laedt: false });
    expect(splatFertig(stand)).toBe(true);
  });

  it('zählt doppelte Prioritätseinträge einmal', () => {
    const p = pager({ maxPages: 8, prio: [['a', 0], ['a', 0], ['a', 1]], geladen: [['a', 0]] });
    expect(splatStand(p, 'a')).toMatchObject({ benoetigt: 2, geladen: 1 });
  });
});

describe('splatFortschrittText', () => {
  it('zeigt Anteil und Abschnitte, solange etwas fehlt', () => {
    expect(splatFortschrittText({ benoetigt: 64, geladen: 16, laedt: true })).toBe('Details des Gaussian Splat 25 % (16 von 64 Abschnitten)');
  });

  it('meldet nie 100 %, solange Spark noch arbeitet, und null erst, wenn alles da ist und nichts mehr läuft', () => {
    expect(splatFortschrittText({ benoetigt: 10, geladen: 10, laedt: true })).toBe('Details des Gaussian Splat 99 % (10 von 10 Abschnitten)');
    expect(splatFortschrittText({ benoetigt: 10, geladen: 10, laedt: false })).toBeNull();
  });

  it('ohne Anforderung und ohne laufende Abrufe ist nichts anzuzeigen', () => {
    expect(splatFortschrittText({ benoetigt: 0, geladen: 0, laedt: false })).toBeNull();
    expect(splatFortschrittText({ benoetigt: 0, geladen: 0, laedt: true })).toBe('Details des Gaussian Splat werden angefordert …');
  });
});
