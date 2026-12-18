import { afterEach, expect, it, vi } from 'vitest';
import { Group, Plane } from 'three';
import type Instance from '@giro3d/giro3d/core/Instance.js';
import type { TilesLayer } from '../src/manifest';
import { createTilesLayer, WURZEL_TIMEOUT_MS } from '../src/tilesLayer';
import { MITTE, synthetischesTileset } from './tilesFixture';

vi.mock('@giro3d/giro3d/entities/Tiles3D.js', () => ({ default: class {
  visible = true; opacity = 1; clippingPlanes: Plane[] = []; loading = true;
  object3d = new Group();
  tiles = { group: new Group(), lruCache: { itemSet: new Set(), cachedBytes: 0 },
    visibleTiles: new Set(), manager: { getHandler: () => null }, addEventListener: vi.fn(), traverse: vi.fn() };
  dispose = vi.fn();
} }));
vi.mock('../src/meshLayer', () => ({ lichtAnmelden: () => ({ schattiert: vi.fn(), sonne: vi.fn(), abmelden: vi.fn() }) }));

function aufbau() {
  vi.stubGlobal('location', { href: 'https://example.test/ansicht' });
  vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify(synthetischesTileset().json))));
  let fertig!: () => void;
  const wurzel = new Promise<void>((ja) => { fertig = ja; });
  const instance = { add: vi.fn(() => wurzel), remove: vi.fn(), notifyChange: vi.fn() };
  const layer: TilesLayer = { id: 'kacheln', kind: 'mesh-tiles', format: '3dtiles', title: 'Testmodell', url: 'tileset.json',
    crs: 'EPSG:25833', heightSystem: 'DHHN2016', triangleCount: 6, positionStepM: .001,
    boundsWorld: [[MITTE[0] - 1, MITTE[1] - 1, MITTE[2] - .2], [MITTE[0] + 1, MITTE[1] + 1, MITTE[2] + .2]],
    provenance: { kind: 'other', interpolated: true, scaleVerified: false, scaleSource: 'cli' } };
  const notify = vi.fn();
  return { instance, fertig, notify, optionen: { instance: instance as unknown as Instance, layer,
    frameWkt: 'EPSG:25833', pkgBase: 'https://example.test/data/probe/', wasmBase: '/wasm/', notify } };
}
afterEach(() => { vi.unstubAllGlobals(); vi.useRealTimers(); });

it('Bediengriff und geprüfte Grenzen vor der Wurzel, frühe Setter bleiben erhalten', async () => {
  const s = aufbau(); const h = await createTilesLayer(s.optionen);
  expect(s.instance.add).toHaveBeenCalledOnce(); expect(h.statistik().laedt).toBe(true);
  expect(h.worldBox).toEqual(s.optionen.layer.boundsWorld);
  h.setVisible(false); h.setOpacity(.4); h.setClippingPlanes([new Plane()]); h.setFlaeche('grau');
  const change = vi.fn(); h.onChange(change); s.fertig();
  await vi.waitFor(() => expect(change).toHaveBeenCalled());
  expect(h.visible).toBe(false); expect(h.opacity).toBe(.4); expect(h.flaeche).toBe('grau');
  expect(h.statistik().laedt).toBe(false); expect(s.notify).not.toHaveBeenCalled(); h.dispose();
});

it('Zeitgrenze sperrt nur die Kachelebene nach bereits geliefertem Bediengriff', async () => {
  vi.useFakeTimers(); const s = aufbau(); const h = await createTilesLayer(s.optionen);
  const change = vi.fn(); h.onChange(change);
  expect(h.disabled).toBe(false);
  await vi.advanceTimersByTimeAsync(WURZEL_TIMEOUT_MS);
  expect(h.disabled).toBe(true); expect(h.visible).toBe(false);
  expect(change).toHaveBeenCalled(); expect(s.notify).toHaveBeenCalledWith(expect.stringContaining('nicht ladbar'));
  h.dispose(); s.fertig();
});

it('falsches CRS bleibt vor jeder Anmeldung gesperrt', async () => {
  const s = aufbau();
  await expect(createTilesLayer({ ...s.optionen, layer: { ...s.optionen.layer, crs: 'EPSG:4326' } })).rejects.toThrow(/coordinateReferenceSystem/);
  expect(s.instance.add).not.toHaveBeenCalled(); s.fertig();
});


it('Abbau einer wartenden Kachelebene meldet sofort, dass kein Bild mehr kommen kann', async () => {
  const s = aufbau(); const h = await createTilesLayer(s.optionen);
  const change = vi.fn(); h.onChange(change);
  expect(h.disabled).toBe(false);
  h.dispose();
  expect(h.disabled).toBe(true); expect(change).toHaveBeenCalledOnce();
  s.fertig(); await Promise.resolve();
  expect(change).toHaveBeenCalledOnce();
});
