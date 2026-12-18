import { expect, it, vi } from 'vitest';
import { wurzelZuerst } from '../src/punktStart';

function aufbau() {
  const wolke = { subdivisionThreshold: 0.75, displayedPointCount: 0, loading: true, visible: true, frozen: false, pointBudget: 500_000 };
  const zeichnen = vi.fn();
  return { wolke, zeichnen, start: wurzelZuerst(wolke, zeichnen) };
}

it('sperrt nur die Verfeinerung und stellt nach dem ersten Punktframe exakt die Endqualität wieder her', () => {
  const s = aufbau();
  expect(s.wolke.subdivisionThreshold).toBe(Infinity);
  s.start.nachBild();
  expect(s.start.fertig).toBe(false);
  s.wolke.displayedPointCount = 128;
  s.start.nachBild();
  expect(s.wolke.subdivisionThreshold).toBe(0.75);
  expect(s.wolke.pointBudget).toBe(500_000);
  expect(s.zeichnen).toHaveBeenCalledOnce();
  s.start.nachBild(); s.start.freigeben();
  expect(s.zeichnen).toHaveBeenCalledOnce();
});

it.each(['visible', 'frozen'] as const)('unsichtbare/angehaltene Wolke zählt nicht als Punktbild: %s', (feld) => {
  const s = aufbau(); s.wolke[feld] = feld === 'frozen'; s.wolke.displayedPointCount = 128;
  s.start.nachBild(); expect(s.start.fertig).toBe(false);
  s.wolke[feld] = feld !== 'frozen'; s.start.nachBild(); expect(s.start.fertig).toBe(true);
});

it('leere/gefilterte Wurzel gibt nach abgeschlossenem Laden die tieferen Ebenen frei', () => {
  const s = aufbau(); s.start.nachBild(); s.wolke.loading = false; s.start.nachBild();
  expect(s.wolke.displayedPointCount).toBe(0);
  expect(s.wolke.subdivisionThreshold).toBe(0.75);
});

it('Rückfall löst auch eine abgewandte Kamera, ohne eine spätere Qualitätswahl zu überschreiben', () => {
  const s = aufbau(); s.wolke.subdivisionThreshold = 3; s.start.freigeben();
  expect(s.wolke.subdivisionThreshold).toBe(3);
  expect(s.start.fertig).toBe(true);
});
