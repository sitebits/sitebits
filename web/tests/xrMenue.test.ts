import { afterEach, expect, it, vi } from 'vitest';
import { Matrix4, Ray, Vector3 } from 'three';
import { erstelleXrMenue, menueTreffer, stationsMenue } from '../src/xrMenue';

afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks(); });

it.each(['🏛', '👩🏽‍🚀', 'e\u0301'])('kürzt Canvas-Stationsnamen nach Graphemen: %s an der Grenze (Fund 6)', (zeichen) => {
  const fillText = vi.fn();
  vi.stubGlobal('document', { createElement: () => ({ getContext: () => ({ fillRect: vi.fn(), strokeRect: vi.fn(), fillText }) }) });
  const menue = erstelleXrMenue();
  const prefix = '1234567890123456';
  menue.aktualisieren(stationsMenue([{ id: 's1', name: `${prefix}${zeichen} Ost` }], 0));
  expect(fillText).toHaveBeenCalledWith(`${prefix}${zeichen}…`, 512, 112, 960);
  // 18 Grapheme passen vollständig, unabhängig von der Anzahl ihrer Codeeinheiten.
  menue.aktualisieren(stationsMenue([{ id: 's1', name: `${prefix}${zeichen}X` }], 0));
  expect(fillText).toHaveBeenCalledWith(`${prefix}${zeichen}X`, 512, 112, 960);
  menue.ende();
});

it('kürzt ohne Intl.Segmenter wenigstens nach Codepoints (Fund 6)', () => {
  vi.stubGlobal('Intl', { ...Intl, Segmenter: undefined });
  const fillText = vi.fn();
  vi.stubGlobal('document', { createElement: () => ({ getContext: () => ({ fillRect: vi.fn(), strokeRect: vi.fn(), fillText }) }) });
  const menue = erstelleXrMenue();
  menue.aktualisieren(stationsMenue([{ id: 's1', name: '1234567890123456🏛 Ost' }], 0));
  expect(fillText).toHaveBeenCalledWith('1234567890123456🏛…', 512, 112, 960);
  menue.ende();
});

it('trifft nur die zwei Knöpfe, weder Zwischenraum, Außenraum noch Rückseite', () => {
  const matrix = new Matrix4().makeRotationX(Math.PI / 2).setPosition(370000.123456, 5800000.654321, 40);
  const strahl = (x: number, y: number, z = 1) => new Ray(new Vector3(x, y, z), new Vector3(0, 0, -Math.sign(z))).applyMatrix4(matrix);
  expect(menueTreffer(strahl(0, 0.045), matrix)).toBe('verlassen');
  expect(menueTreffer(strahl(0, -0.045), matrix)).toBe('start');
  expect(menueTreffer(strahl(0, 0), matrix)).toBeNull();
  expect(menueTreffer(strahl(0.2, 0.045), matrix)).toBeNull();
  expect(menueTreffer(strahl(0, 0.045, -1), matrix)).toBeNull();
});

it('blättert Stationen in Seiten zu höchstens sechs und trifft jede sichtbare Fläche bei Skala 100', async () => {
  const { stationsMenue } = await import('../src/xrMenue');
  const stationen = Array.from({ length: 14 }, (_, i) => ({ id: `S${i}`, name: `Station ${i}` }));
  const matrix = new Matrix4().makeScale(100, 100, 100).setPosition(370000, 5800000, 42);
  const gesehen: string[] = [];
  for (let seite = 0; seite < 3; seite++) {
    const liste = stationsMenue(stationen, seite), auswahl = liste.filter((e) => e.aktion.startsWith('station:'));
    expect(auswahl.length).toBeLessThanOrEqual(6);
    for (const e of auswahl) {
      gesehen.push(e.aktion);
      const strahl = new Ray(new Vector3(e.x, e.y, 1), new Vector3(0, 0, -1)).applyMatrix4(matrix);
      expect(menueTreffer(strahl, matrix, liste)).toBe(e.aktion);
    }
    expect(menueTreffer(new Ray(new Vector3(0, 0.135, 1), new Vector3(0, 0, -1)).applyMatrix4(matrix), matrix, liste)).toBeNull();
  }
  expect(gesehen).toEqual(stationen.map((s) => `station:${s.id}`));
  expect(stationsMenue(stationen, 0).some((e) => e.aktion === 'vorige')).toBe(false);
  expect(stationsMenue(stationen, 2).some((e) => e.aktion === 'naechste')).toBe(false);
});
