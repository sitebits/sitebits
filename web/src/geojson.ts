import type { Frame } from './manifest';
import type { Measurement } from './measureStore';
import type { Poi } from './poiStore';
import { measurementNotes } from './pointSources';
import type { PointSource, SourceLayer } from './pointSources';
import { exportGueltig } from './vorschlagApi';

/** Optionale Felder nur wenn vorhanden, wie PROPERTY_FELDER in geojson.py.
 *  Geometrie separat; kind, herkunft, pruefstand, grundlage, hinweise, messwerte ergänzt. */
export const PROPERTY_FELDER = [
  'id', 'kind', 'title', 'category', 'note', 'station', 'positionSource',
  'pointSources', 'areaM2', 'planarityM', 'angleDeg', 'inclinationsDeg', 'unit',
  'erfassung', 'status', 'zustaendig', 'frist', 'faden',
] as const;
function properties(daten: object): Record<string, unknown> {
  return Object.fromEntries(Object.entries(daten).filter(([k, v]) => v !== undefined && PROPERTY_FELDER.some(f => f === k)));
}

export const KBS_HINWEIS = 'Koordinaten im Paket-KBS; kein RFC-7946-WGS84.';
export const WKT_HINWEIS = 'Kein EPSG-Code ableitbar; crs_wkt beschreibt das Paket-KBS.';
/** Nur die Wurzel-Autorität ist das KBS, verschachtelte Ellipsoid-/Datum-IDs sind es nicht. */
export function epsgCode(wkt: string): string | null {
  const direkt = /^EPSG:(\d+)$/i.exec(wkt.trim());
  if (direkt) return direkt[1]!;
  let tiefe = 0;
  for (const token of wkt.matchAll(/"(?:[^"]|"")*"|\[|\]|(?:ID|AUTHORITY)\s*\[\s*"EPSG"\s*,\s*"?(\d+)"?\s*\]/g)) {
    if (token[1] && tiefe === 1) return token[1];
    if (token[0] === '[') tiefe++;
    else if (token[0] === ']') tiefe--;
  }
  return null;
}
export interface GeoFeature {
  type: 'Feature'; id: string;
  geometry: { type: 'Point' | 'LineString' | 'Polygon'; coordinates: number[] | readonly number[][] | readonly number[][][] };
  properties: Record<string, unknown>;
}
export interface GeoCollection {
  type: 'FeatureCollection'; features: GeoFeature[];
  properties: { hoehensystem: string | null; hinweise: string[]; crs_wkt?: string | null };
  crs?: { type: 'name'; properties: { name: string } };
}
function grundlage(quellen: readonly (PointSource | null | undefined)[], ebenen: readonly SourceLayer[]): string {
  if (!quellen.length || quellen.some(q => !q)) return 'angegeben';
  const quellenEbenen = quellen.map(q => ebenen.find(e => e.id === q!.layerId));
  if (quellenEbenen.some(e => !e)) return 'unbekannt';
  if (quellenEbenen.some(e => e!.provenance?.kind === 'design')) return 'angegeben';
  return quellenEbenen.every(e => e!.provenance?.accuracy ? e!.provenance.accuracy.scale.status === 'checked' : e!.provenance?.scaleVerified === true) ? 'gemessen' : 'ungeprueft';
}
export function messwerte(m: Measurement): Record<string, { wert: number; einheit: string }> {
  const werte: Record<string, { wert: number; einheit: string }> = {};
  const wert = (k: string, n: number, einheit = 'm'): void => { werte[k] = { wert: n, einheit }; };
  switch (m.kind) {
    case 'distance': wert('laenge', m.distanceM); break;
    case 'polyline': wert('laenge', m.lengthM); break;
    case 'height': wert('dz', m.dzM); wert('horizontal', m.horizontalM); wert('schraeg', m.slantM); break;
    case 'area': wert('flaeche', m.areaM2, 'm²'); wert('umfang', m.perimeterM); wert('ebenheit', m.planarityM); break;
    case 'angle': wert('winkel', m.angleDeg, '°'); wert('neigung1', m.inclinationsDeg[0], '°'); wert('neigung2', m.inclinationsDeg[1], '°'); break;
  }
  return werte;
}
/** Lokale gültige Inhalte im dokumentierten Server-Vertrag, ohne Rundung/Umprojektion.
 *  Lokal gelten Inhalte als menschlich/gültig; ursprüngliche Prüfherkunft und Fadenstände
 *  liefert nur der Server-Export. */
export function lokalesGeojson(messungen: readonly Measurement[], pois: readonly Poi[], frame?: Frame, ebenen: readonly SourceLayer[] = []): GeoCollection {
  const features: GeoFeature[] = [];
  for (const p of pois.filter(exportGueltig)) {
    const { position } = p;
    features.push({ type: 'Feature', id: p.id, geometry: { type: 'Point', coordinates: position }, properties: {
      ...properties(p), kind: 'poi', herkunft: 'mensch', pruefstand: 'gueltig', grundlage: grundlage([p.positionSource], ebenen),
      hinweise: measurementNotes({ pointSources: [p.positionSource ?? null], erfassung: p.erfassung }, ebenen), messwerte: {},
    } });
  }
  for (const m of messungen.filter(exportGueltig)) {
    const punkte = m.points.map(p => [...p]);
    features.push({ type: 'Feature', id: m.id, geometry: { type: m.kind === 'area' ? 'Polygon' : 'LineString',
      coordinates: m.kind === 'area' ? [[...punkte, [...punkte[0]!]]] : punkte }, properties: {
      ...properties(m), kind: m.kind, herkunft: 'mensch', pruefstand: 'gueltig', grundlage: grundlage(m.pointSources ?? [], ebenen),
      hinweise: measurementNotes(m, ebenen), messwerte: messwerte(m), ...(m.erfassung ? { erfassung: m.erfassung } : {}),
    } });
  }
  const wkt = frame?.crs.wkt ?? null, code = epsgCode(wkt ?? '');
  return { type: 'FeatureCollection', features, properties: { hoehensystem: frame?.crs.verticalDatum ?? null,
    hinweise: code ? [KBS_HINWEIS] : [KBS_HINWEIS, WKT_HINWEIS], ...(code ? {} : { crs_wkt: wkt }) },
    ...(code ? { crs: { type: 'name', properties: { name: `urn:ogc:def:crs:EPSG::${code}` } } } : {}) };
}
