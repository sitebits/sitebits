import { describe, expect, it } from 'vitest';
import { datenSparen, drahtBytes, drahtIndex, materialWahl, gltfToWorld, leseBegrenzt, MeshDateiZuGross, meshRootTransform, shouldLoadFull, stageBytes } from '../src/meshMath';
import type { Vec3 } from '../src/manifest';
it('Mesh-Testfall: glTF-Bounds landen auf Weltbounds (±0,2 mm)', () => {
  const o: Vec3 = [3, 3, 1];
  const a = gltfToWorld(o, [-4.3119, -3.3137, -4.1114]);
  const b = gltfToWorld(o, [4.6884, 2.9629, 4.8889]);
  const soll = [[-1.311872, -1.88887, -2.313722], [7.688344, 7.111371, 3.96288]];
  for (let k = 0; k < 3; k++) {
    expect(Math.abs(Math.min(a[k]!, b[k]!) - soll[0]![k]!)).toBeLessThan(2e-4);
    expect(Math.abs(Math.max(a[k]!, b[k]!) - soll[1]![k]!)).toBeLessThan(2e-4);
  }
});
it('Wurzel dreht +π/2 um X und erhält den Ursprung', () => {
  expect(meshRootTransform([1, 2, 3])).toEqual({ position: [1, 2, 3], rotationX: Math.PI / 2 });
});
it('lädt ausschließlich innerhalb der Raumdiagonale', () => {
  const b: [Vec3, Vec3] = [[0, 0, 0], [3, 4, 0]];
  expect(shouldLoadFull([1.5, 2, 6], b)).toBe(false);
  expect(shouldLoadFull([1.5, 2, 5], b)).toBe(false);
  expect(shouldLoadFull([1.5, 2, 4.9], b)).toBe(true);
});
it('Budget: komprimierte 4096²-Mipmaps und RGBA-Rückfall', () => {
  const t = { width: 4096, height: 4096, mipmaps: true };
  expect(stageBytes({ attributeBytes: 0, indexBytes: 0, textures: [{ ...t, compressed: true }] })).toBe(Math.round(4096 ** 2 * 4 / 3));
  expect(stageBytes({ attributeBytes: 0, indexBytes: 0, textures: [{ ...t, compressed: false }] })).toBe(Math.round(4096 ** 2 * 4 * 4 / 3));
  expect(stageBytes({ attributeBytes: 10, indexBytes: 20, textures: [] })).toBe(30);
});
it('Vollstufe nach Bildgröße: ab einem Viertel der Bildhöhe, nicht bei Datensparen', () => {
  // Würfel 2 m Kante, Diagonale √12 ≈ 3,46 m; Mitte im Ursprung.
  const b: [Vec3, Vec3] = [[-1, -1, -1], [1, 1, 1]];
  const sicht = { fovGrad: 50, sparsam: false };
  // 2·asin(1,732/a) / 50° ≥ 0,25 ⇔ a ≤ 1,732 / sin(6,25°) ≈ 15,9 m
  expect(shouldLoadFull([0, 0, 15.5], b, sicht)).toBe(true);
  expect(shouldLoadFull([0, 0, 16.5], b, sicht)).toBe(false);
  expect(shouldLoadFull([0, 0, 15.5], b, { ...sicht, sparsam: true })).toBe(false);
  expect(shouldLoadFull([0, 0, 3], b, { ...sicht, sparsam: true })).toBe(true);
  expect(shouldLoadFull([0, 0, 15.5], b, { fovGrad: 0, sparsam: false })).toBe(false);
  expect(shouldLoadFull([0, 0, 15.5], b)).toBe(false);
});
it('Datensparen: saveData oder langsame Verbindung; ohne API kein Sparen', () => {
  expect(datenSparen({})).toBe(false);
  expect(datenSparen({ connection: { saveData: true } })).toBe(true);
  expect(datenSparen({ connection: { effectiveType: '3g' } })).toBe(true);
  expect(datenSparen({ connection: { effectiveType: '4g', saveData: false } })).toBe(false);
});

describe('leseBegrenzt', () => {
  const strom = (teile: number[]) => new ReadableStream<Uint8Array>({
    start(c) { teile.forEach((n, i) => c.enqueue(new Uint8Array(n).fill(i + 1))); c.close(); },
  });
  it('liest unter der Grenze vollständig und in Reihenfolge', async () => {
    let abgebrochen = false;
    const b = new Uint8Array(await leseBegrenzt(strom([3, 2]), 5, 10, () => { abgebrochen = true; }));
    expect([...b]).toEqual([1, 1, 1, 2, 2]);
    expect(abgebrochen).toBe(false);
  });
  it('bricht ohne Lesen ab, wenn die gemeldete Länge zu groß ist', async () => {
    let abgebrochen = false;
    await expect(leseBegrenzt(strom([1]), 409_000_000, 128 * 2 ** 20, () => { abgebrochen = true; }))
      .rejects.toMatchObject({ bytes: 409_000_000 });
    expect(abgebrochen).toBe(true);
  });
  it('bricht beim Überschreiten ab, wenn keine Länge gemeldet ist', async () => {
    let abgebrochen = false;
    const fehler = await leseBegrenzt(strom([4, 4, 4]), null, 6, () => { abgebrochen = true; }).catch((e: unknown) => e);
    expect(fehler).toBeInstanceOf(MeshDateiZuGross);
    expect((fehler as MeshDateiZuGross).bytes).toBe(8);
    expect(abgebrochen).toBe(true);
  });
});

describe('drahtIndex', () => {
  it('indiziert: drei Kanten je Dreieck in Umlaufrichtung', () => {
    expect([...drahtIndex([0, 1, 2, 2, 1, 3], 4)]).toEqual([0, 1, 1, 2, 2, 0, 2, 1, 1, 3, 3, 2]);
  });
  it('ohne Index: Ecken der Reihe nach', () => {
    expect([...drahtIndex(null, 6)]).toEqual([0, 1, 1, 2, 2, 0, 3, 4, 4, 5, 5, 3]);
  });
  it('Budget: 24 Byte je Dreieck', () => { expect(drahtBytes(4_000_000)).toBe(96_000_000); });
});

describe('materialWahl: Variante je Darstellung (Mesh- und Kachel-Ebenen)', () => {
  const w = (flaeche: 'textur' | 'grau' | 'normalen' | 'aus', schattiert = false, sonne = false, flach = false) =>
    materialWahl({ flaeche, schattiert, sonne, flach });
  it('Textur ohne Licht bleibt das Original, unabhängig von flach', () => {
    expect(w('textur')).toEqual({ art: 'basis', sonne: false, schluessel: 'basis' });
    expect(w('textur', false, false, true).schluessel).toBe('basis');
  });
  it('Schattierung oder Sonne beleuchten die Textur; Sonne bekommt eine eigene Variante', () => {
    expect(w('textur', true)).toEqual({ art: 'licht', sonne: false, schluessel: 'licht' });
    expect(w('textur', false, true, true)).toEqual({ art: 'licht', sonne: true, schluessel: 'licht-flach-sonne' });
  });
  it('Grau ist immer beleuchtet (auch unter der Sonne), Normalen nie', () => {
    expect(w('grau')).toEqual({ art: 'grau', sonne: false, schluessel: 'grau' });
    expect(w('grau', false, true)).toMatchObject({ art: 'grau', sonne: true, schluessel: 'grau-sonne' });
    expect(w('normalen', true, true, true)).toEqual({ art: 'normalen', sonne: false, schluessel: 'normalen-flach' });
  });
  it('Aus behält das Original (wird nur ausgeblendet), auch mit Schattierung und Sonne', () => {
    expect(w('aus', true, true, true)).toEqual({ art: 'basis', sonne: false, schluessel: 'basis' });
  });
  it('verschiedene Darstellungen ergeben verschiedene Schlüssel (kein Zwischenspeicher-Treffer über Arten hinweg)', () => {
    const schluessel = new Set<string>();
    for (const f of ['textur', 'grau', 'normalen'] as const) for (const sch of [false, true]) for (const so of [false, true]) for (const fl of [false, true]) {
      const r = w(f, sch, so, fl); schluessel.add(`${r.art}|${r.sonne}|${fl}`);
      expect(r.schluessel.startsWith(r.art)).toBe(true);
      expect(r.schluessel.includes('-flach')).toBe(r.art !== 'basis' && fl);
      expect(r.schluessel.endsWith('-sonne')).toBe(r.sonne);
    }
    expect(schluessel.size).toBeGreaterThan(6);
  });
});
