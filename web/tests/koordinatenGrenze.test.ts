import { afterEach, expect, it, vi } from 'vitest';
import { decodeHash } from '../src/hash';
import { evaluate } from '../src/measureStore';
import { parsePoiFile, PoiStore } from '../src/poiStore';
import type { Vec3 } from '../src/manifest';

afterEach(() => vi.restoreAllMocks());
it.each([1e8, -1e8, 4500000, 5800000, 33500000])('gültige Koordinate %s (UTM/Gauß-Krüger/Grenze)', v => {
  const p: Vec3 = [v, 0, 0];
  expect(evaluate('M', 'distance', [[0,0,0], p]).points[1]).toEqual(p);
  expect(new PoiStore('p').add({ title: 'Grenze', category: '', note: '', position: p, station: null }).position).toEqual(p);
  expect(decodeHash(`#m=0,0,0;${v},0,0`, [0,0,0]).m?.[0]?.[1]).toEqual(p);
});
it.each([1e8 + 0.01, -1e8 - 0.01, 1e308, -1e308, Infinity, NaN])('verwirft extreme Koordinate %s überall', v => {
  const p: Vec3 = [v, 0, 0];
  for (const kind of ['distance', 'angle'] as const) {
    expect(() => evaluate('M', kind, kind === 'distance' ? [p,[0,0,0]] : [p,[0,0,0],[0,1,0]])).toThrow('100.000.000');
  }
  const poi = { id: 'P', title: 'Grenze', category: '', note: '', station: null, position: p };
  expect(() => new PoiStore('p').add(poi)).toThrow('100.000.000');
  expect(() => parsePoiFile({ schemaVersion: 1, projectId: 'p', pois: [poi] }, 'p', 'package')).toThrow('100.000.000');
  expect(decodeHash(`#m=0,0,0;${v},0,0`, [0,0,0])).toEqual({});
  expect(decodeHash(`#g=w:${v},0,0;0,0,0;0,1,0`, [0,0,0])).toEqual({});
});
it('prüft Weltkoordinaten nach Addition des Link-Ursprungs und exakte VR-Punkte', () => {
  expect(decodeHash('#m=0,0,0;1,0,0', [1e8,0,0])).toEqual({});
  const vr = [{ points: [[1e8+0.0001,0,0],[1e8-1,0,0]], pointSources: [null,null], erfassung: { art: 'vr', massstab: 1, zeigeunsicherheitM: [0,0] } }];
  const d = decodeHash(`#m=0,0,0;-1,0,0&vr=${encodeURIComponent(JSON.stringify(vr))}`, [1e8,0,0]);
  expect(d.m).toHaveLength(1);
  expect(d.vr).toBeUndefined();
});
it('verwirft auch ein nichtendliches abgeleitetes Ergebnis', () => {
  vi.spyOn(Math, 'hypot').mockReturnValue(Infinity);
  expect(() => evaluate('M', 'distance', [[0,0,0],[1,0,0]])).toThrow('Messwerte müssen endlich sein');
});
