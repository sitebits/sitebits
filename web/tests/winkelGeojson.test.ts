import { artText } from '../src/portal/lesezugriffe';
import { measurementNotes } from '../src/pointSources';
import { messungDaten } from '../src/serverMessungen';
import type { Erfassung } from '../src/erfassung';
import { describe, expect, it } from 'vitest';
import { readFileSync } from 'node:fs';
import { evaluate, MeasureError, MeasureStore } from '../src/measureStore';
import { MIN_EDGE_M } from '../src/areaMath';
import { MESSART_LISTE } from '../src/messarten';
import { decodeHash, encodeHash } from '../src/hash';
import type { GeoCollection } from '../src/geojson';
import { epsgCode, lokalesGeojson } from '../src/geojson';
import { measurementsCsv } from '../src/measureCsv';
import { measurementValues } from '../src/measureList';
import { messMenue } from '../src/xrMenue';
import type { Frame, Vec3 } from '../src/manifest';
import type { Poi } from '../src/poiStore';
import faelle from './fixtures/winkel-geojson.json';

describe('Winkel und GeoJSON', () => {
  it.each(faelle.winkel)('$name: 3D-Winkel und signierte Neigungen', ({ punkte, grad, neigungen }) => {
    const m = evaluate('M1', 'angle', punkte as Vec3[]);
    expect(m.kind).toBe('angle');
    if (m.kind !== 'angle') throw new Error('Messart');
    expect(m.angleDeg).toBeCloseTo(grad, 10);
    m.inclinationsDeg.forEach((v, i) => expect(v).toBeCloseTo(neigungen[i]!, 10));
  });
  it.each([[[1,0,0],[0,0,0],[1,0,0]], [[NaN,0,0],[0,0,0],[0,1,0]], [], [[1,0,0],[0,0,0]], [[1,0,0],[0,0,0],[0,1,0],[1,1,0]],
    [[0,0,0],[0,0,0],[1,0,0]], [[1,0,0],[0,0,0],[0,MIN_EDGE_M/2,0]]].map(punkte => ({ punkte })))('verwirft ungültige Geometrie $punkte', ({ punkte }) => {
    expect(() => evaluate('M1', 'angle', punkte as Vec3[])).toThrow(MeasureError);
  });
  it('Grenze, Rückgängig, Änderung und Grad-Ausgabe', () => {
    const s = new MeasureStore();
    const m = s.addGeometry('angle', [[MIN_EDGE_M,0,0],[0,0,0],[0,1,0]]);
    expect(measurementValues(m)).toEqual(['90,0°', 'Neigung 0,0° / 0,0°']);
    s.moveVertex(m.id, 0, [1,1,0]);
    expect(measurementValues(s.get(m.id)!)[0]).toBe('45,0°');
    s.undo(); expect(s.get(m.id)).toEqual(m);
    expect(() => s.removeVertex(m.id, 1)).toThrow(MeasureError);
    expect(s.get(m.id)).toEqual(m);
    const zeilen = measurementsCsv(s.list()).trim().split('\r\n').map(z => z.split(';'));
    expect(zeilen[1]![zeilen[0]!.indexOf('Winkel [°]')]).toBe('90,000');
    expect(s.toJSON({ projectId: 'probe', revision: 1 })).toMatchObject({ measurements: [{ angleDeg: 90 }] });
  });
  it('Katalogparität mit Server, VR-Menü aus demselben Katalog', () => {
    const text = readFileSync('../server/src/scanview_server/messarten.py', 'utf8');
    const katalog = /MESSARTEN = \{([\s\S]*?)\n\}/.exec(text)![1]!;
    const arten = [...katalog.matchAll(/^    "([a-z]+)": \("/gm)].map(m => m[1]);
    expect(arten).toEqual(MESSART_LISTE);
    const mcp = readFileSync('../mcp-server/src/scanview_mcp/werkzeuge.py', 'utf8');
    const literal = /Messart = Literal\[([^\]]+)\]/.exec(mcp)![1]!;
    expect([...literal.matchAll(/"([a-z]+)"/g)].map(m => m[1])).toEqual(MESSART_LISTE);
    expect(messMenue().filter(e => e.aktion.startsWith('messen:')).map(e => e.aktion)).toEqual(MESSART_LISTE.map(k => `messen:${k}`));
  });
  it('alte m-Links und Winkel samt Reihenfolge und VR-Beleg laufen rund', () => {
    const points: Vec3[] = [[370001,5800000,40],[370000,5800000,40],[370000,5800001,40]];
    const origin: Vec3 = [370000,5800000,40];
    const erfassung = { art: 'vr' as const, zeigeunsicherheitM: [0.001,0.002,0.003], massstab: 1 as const };
    const state = { m: [[points[0]!,points[1]!] as [Vec3,Vec3]], g: [{ kind: 'angle' as const, points }], order: ['angle' as const, 'distance' as const],
      vr: [{ points, pointSources: points.map(() => ({ source: 'mesh' as const, layerId: 'mesh' })), erfassung }, null] };
    expect(decodeHash(encodeHash(state, origin), origin)).toEqual(state);
    expect(decodeHash('#m=1,0,0;0,0,0', origin).m).toEqual(state.m);
    expect(decodeHash('#g=w:1,0,0;0,0,0', origin)).toEqual({});
  });
  it.each(faelle.crs)('KBS: $wkt', ({ wkt, epsg }) => expect(epsgCode(wkt)).toBe(epsg));
  it('GeoJSON: 3D, geschlossene Fläche, große Zahlen, Sonderzeichen und Vorschläge', () => {
    const frame: Frame = { unit: 'm', originWorld: [370000,5800000,40], crs: { wkt: 'EPSG:25833', verticalDatum: 'dhhn2016', declaredBy: 'test' } };
    const punkte: Vec3[] = [[370000.123456789,5800000.987654321,40.123456789],[370001.123456789,5800000.987654321,40.123456789],[370001.123456789,5800001.987654321,40.123456789]];
    const poi: Poi = { id: 'P1', title: 'Tür „Süd“\nA;B', category: 'Befund', note: '', position: punkte[0]!, station: null, source: 'browser' };
    const ms = MESSART_LISTE.map(k => evaluate(k,k,k === 'distance' || k === 'height' ? punkte.slice(0,2) : punkte));
    const vorschlag = { ...ms[0]!, id: 'offen', vorschlag: { herkunft: 'ki', loeschen: false } };
    const out = JSON.parse(JSON.stringify(lokalesGeojson([...ms, vorschlag], [poi], frame))) as GeoCollection;
    expect(out.type).toBe('FeatureCollection'); expect(out.features).toHaveLength(6);
    expect(out.features[0]).toMatchObject({ geometry: { type: 'Point', coordinates: punkte[0] }, properties: { title: poi.title, herkunft: 'mensch', pruefstand: 'gueltig' } });
    expect(out.features.find((f: { id: string }) => f.id === 'area')!.geometry).toEqual({ type: 'Polygon', coordinates: [[...punkte, punkte[0]]] });
    expect(out.features.find((f: { id: string }) => f.id === 'angle')!.properties.messwerte).toMatchObject({ winkel: { wert: 90, einheit: '°' } });
    expect(out.crs!.properties.name).toBe('urn:ogc:def:crs:EPSG::25833'); expect(out.properties.hoehensystem).toBe('dhhn2016');
    const leer = lokalesGeojson([], []); expect(leer.features).toEqual([]); expect(leer.crs).toBeUndefined(); expect(leer.properties.crs_wkt).toBeNull();
  });
});


it('Winkel: Quellen-/VR-Hinweise wie Server und Speichern mit drei Punktbelegen', () => {
  const erfassung = faelle.hinweise.erfassung as Erfassung;
  const layers = [{ id: 'mesh', title: 'Modell', provenance: { scaleVerified: false, interpolated: true, scaleSource: 'Längenmaß' } }];
  const points: Vec3[] = [[1,0,0],[0,0,0],[0,1,0]];
  const sources = points.map(() => ({ source: 'mesh' as const, layerId: 'mesh' }));
  const m = evaluate('M1', 'angle', points, sources, erfassung);
  expect(measurementNotes(m, layers)).toEqual(faelle.hinweise.erwartet);
  expect(messungDaten(m)).toEqual({ kind: 'angle', points, pointSources: sources, erfassung });
  const feature = lokalesGeojson([m], [], undefined, layers).features[0]!;
  expect(feature.properties.hinweise).toEqual(faelle.hinweise.erwartet);
  expect(feature.properties.grundlage).toBe('ungeprueft');
  expect(() => evaluate('M1', 'angle', points, sources.slice(0,2))).toThrow(MeasureError);
  expect(() => evaluate('M1', 'angle', points, sources, { ...erfassung, zeigeunsicherheitM: [0,0] })).toThrow(MeasureError);
});

it('GeoJSON-Grundlage unterscheidet Quellen, geprüften Maßstab und Planmodelle', () => {
  const points: Vec3[] = [[1,0,0],[0,0,0],[0,1,0]];
  const sources = points.map(() => ({ source: 'mesh' as const, layerId: 'mesh' }));
  const m = evaluate('M1', 'angle', points, sources);
  const g = (layers: Parameters<typeof lokalesGeojson>[3], messung = m) => lokalesGeojson([messung], [], undefined, layers).features[0]!.properties.grundlage;
  expect(g([], evaluate('M2', 'angle', points))).toBe('angegeben');
  expect(g([])).toBe('unbekannt');
  expect(g([{ id: 'mesh', title: 'Modell', provenance: { kind: 'design', scaleVerified: true, interpolated: false } }])).toBe('angegeben');
  expect(g([{ id: 'mesh', title: 'Modell', provenance: { scaleVerified: true, interpolated: false } }])).toBe('gemessen');
  expect(g([{ id: 'mesh', title: 'Modell' }])).toBe('ungeprueft');
});

it('vollständige GeoJSON-Properties wie Server (gemeinsame Fixture)', () => {
  const faelle = JSON.parse(readFileSync('tests/fixtures/geojson-paritaet.json', 'utf8')) as {
    daten: import('../src/plattformApi').MessungDaten & Poi; feature: GeoCollection['features'][number];
  }[];
  for (const { daten, feature } of faelle) {
    const aus = daten.kind
      ? lokalesGeojson([evaluate(daten.id, daten.kind, daten.points, daten.pointSources, daten.erfassung)], [])
      : lokalesGeojson([], [{ ...daten, source: 'browser' }]);
    if (daten.kind === 'area') {
      feature.properties.areaM2 = expect.closeTo(daten.areaM2!, 10);
      (feature.properties.messwerte as Record<string, { wert: unknown }>).flaeche!.wert = expect.closeTo(daten.areaM2!, 10);
    }
    expect(aus.features).toEqual([feature]);
  }
});

it('GeoJSON-Lesezugriff ist lesbar beschriftet', () => {
  expect(artText({ art: 'export', objekt: 'geojson' })).toBe('Export als GeoJSON');
});
