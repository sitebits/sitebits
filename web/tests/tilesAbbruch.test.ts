// Ausgeblendete Kachelebene: wartende, laufende und dekodierende Kacheln werden abgebrochen, geladene bleiben.
import { expect, it } from 'vitest';
import { KachelLadestand, kachelAbrufeAbbrechen } from '../src/kachelAbruf';
import type { KachelAbruf } from '../src/kachelAbruf';

type K = { name: string; internal: { loadingState: number }; children: K[] };
const k = (name: string, loadingState: number, children: K[] = []): K => ({ name, internal: { loadingState }, children });

it('entfernt nur angeforderte, laufende und dekodierende Kacheln aus dem LRU-Speicher', () => {
  // Zustände wie 3d-tiles-renderer: -1 fehlgeschlagen, 0 nicht geladen, 1 wartet, 2 lädt, 3 dekodiert, 4 geladen.
  const wurzel = k('wurzel', 4, [k('a', 1, [k('a1', 2), k('a2', 0)]), k('b', 3, [k('b1', 4), k('b2', -1)])]);
  const entfernt: string[] = [];
  const remove = (t: unknown): boolean => { entfernt.push((t as K).name); return true; };
  const tiles: KachelAbruf = {
    traverse(vorher) {
      const stapel: K[] = [wurzel];
      while (stapel.length) { const t = stapel.pop()!; if (!vorher(t)) stapel.push(...t.children); }
    },
    lruCache: { remove },
  };
  expect(kachelAbrufeAbbrechen(tiles)).toBe(3);
  expect(entfernt.sort()).toEqual(['a', 'a1', 'b']);
});

it('Ladestand: nach dem Einblenden ladend bis zum nächsten update(), dann zählt der Renderer; ausgeblendet nie', () => {
  const l = new KachelLadestand();
  expect(l.laedt(true, false)).toBe(false);
  expect(l.laedt(false, true)).toBe(false);
  // Zeigt schon Kacheln, nichts abgebrochen: gleich nach dem Einblenden nicht ladend.
  l.eingeblendet(false);
  expect(l.laedt(true, false)).toBe(false);
  // Abgebrochene Abrufe bzw. noch nichts gezeigt: der Renderer meldet „fertig“, bis sein update() neu anfordert.
  l.eingeblendet(true);
  expect(l.laedt(true, false)).toBe(true);
  l.aktualisiert();
  expect(l.laedt(true, false)).toBe(false); expect(l.laedt(true, true)).toBe(true);
  // Anmeldung bei Giro3D (Wurzel): zählt der Renderer nicht mit.
  l.anmeldungLaeuft(true); l.aktualisiert();
  expect(l.laedt(true, false)).toBe(true); expect(l.laedt(false, false)).toBe(false);
  l.anmeldungLaeuft(false);
  expect(l.laedt(true, false)).toBe(false);
});
