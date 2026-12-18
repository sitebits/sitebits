import { afterEach, expect, it, vi } from 'vitest';
import type Instance from '@giro3d/giro3d/core/Instance.js';
import type { SplatsLayer } from '../src/manifest';
import { createSplatLayer as starteSplatLayer } from '../src/splatLayer';
const createSplatLayer = async (o: Parameters<typeof starteSplatLayer>[0]) => {
  const h = starteSplatLayer(o); await h.bereit; return h;
};
const fake = vi.hoisted(() => ({
  rendererOptions: {} as Record<string, unknown>, meshOptions: {} as Record<string, unknown>,
  numSplats: 0, disposed: vi.fn(), rendererDisposed: vi.fn(),
  metadata: { lodTree: true, chunks: [{}, {}], count: 12_000_000, maxSh: 3 },
  pager: undefined as undefined | { maxPages: number; fetchPriority: { splats: unknown; chunk: number }[];
    getSplatsChunk: (s: unknown, c: number) => unknown; isPending: () => boolean },
}));
vi.mock('@sparkjsdev/spark', () => ({
  SplatFileType: { SPZ: 'spz', PLY: 'ply' },
  SparkRenderer: class {
    constructor(options: Record<string, unknown>) { fake.rendererOptions = options; }
    dispose = fake.rendererDisposed;
  },
  SplatMesh: class {
    constructor(options: Record<string, unknown>) { fake.meshOptions = options; }
    initialized = Promise.resolve();
    paged = { getRadMeta: () => Promise.resolve({ meta: fake.metadata }),
      setMaxSh: vi.fn(), getNumSplats: () => fake.numSplats, get pager() { return fake.pager; } };
    position = { set: vi.fn() };
    opacity = 1;
    visible = true;
    dispose = fake.disposed;
  },
}));
const layer: SplatsLayer = { id: 'sicht', kind: 'splats', title: 'Sichtschicht', format: 'rad',
  url: 'layers/sicht/model.rad', splatCount: 10_000_000, sizeBytes: 800_000_000,
  shDegree: 3, chunkCount: 2, lodMethod: 'bhatt-lod', boundsWorld: [[0, 0, 0], [1, 1, 1]],
  frameCheck: { ok: true, samples: 1000, p50M: 0, p95M: 0 } };
function setup(weak: boolean) {
  vi.stubGlobal('matchMedia', () => ({ matches: weak }));
  vi.stubGlobal('navigator', { deviceMemory: 8 });
  const fetch = vi.fn(() => { throw new Error('No full-file fetch for RAD'); });
  vi.stubGlobal('fetch', fetch);
  const renderHoerer = new Set<() => void>();
  const instance = { renderer: { capabilities: { isWebGL2: true },
    domElement: { addEventListener: vi.fn(), removeEventListener: vi.fn() } },
    scene: { add: vi.fn(), remove: vi.fn() }, notifyChange: vi.fn(),
    addEventListener: (_name: string, callback: () => void) => { renderHoerer.add(callback); },
    removeEventListener: (_name: string, callback: () => void) => { renderHoerer.delete(callback); } };
  const notify = vi.fn();
  const loading = vi.fn();
  fake.numSplats = 0;
  fake.pager = undefined;
  fake.metadata.chunks = [{}, {}];
  return { instance, notify, loading, fetch, render: () => [...renderHoerer].forEach((f) => f()), renderHoerer, options: {
    instance: instance as unknown as Instance, notify, loading, layer, originWorld: [10, 20, 30] as [number, number, number],
    pkgBase: 'https://example.test/data/fixture/' } };
}
afterEach(() => { vi.unstubAllGlobals(); vi.clearAllMocks(); vi.restoreAllMocks(); vi.useRealTimers(); });
it('Splat-Bediengriff steht vor Initialisierung bereit und übernimmt frühe Schalter', async () => {
  const s = setup(false);
  let release!: (m: WebAssembly.Module) => void;
  vi.spyOn(WebAssembly, 'compile').mockImplementationOnce(() => new Promise((ja) => { release = ja; }));
  const h = starteSplatLayer(s.options); const change = vi.fn(); h.onChange?.(change);
  h.setVisible(false); h.setOpacity(.4);
  expect(s.instance.scene.add).not.toHaveBeenCalled(); expect(h.disabled).toBe(false);
  release(new WebAssembly.Module(new Uint8Array([0, 97, 115, 109, 1, 0, 0, 0])));
  await h.bereit;
  const mesh = (s.instance.scene.add.mock.calls[0] as unknown[])[1];
  expect(mesh).toMatchObject({ visible: false, opacity: .4 });
  expect(change).toHaveBeenCalledOnce(); h.dispose();
});

it('Abbau vor Splat-Initialisierung räumt verspätete Ressourcen auf, ohne späte Meldung', async () => {
  const s = setup(false);
  let release!: (m: WebAssembly.Module) => void;
  vi.spyOn(WebAssembly, 'compile').mockImplementationOnce(() => new Promise((ja) => { release = ja; }));
  const h = starteSplatLayer(s.options); const change = vi.fn(); h.onChange?.(change);
  h.dispose();
  expect(h.disabled).toBe(true); expect(change).toHaveBeenCalledOnce();
  release(new WebAssembly.Module(new Uint8Array([0, 97, 115, 109, 1, 0, 0, 0])));
  await h.bereit;
  expect(fake.disposed).toHaveBeenCalledOnce(); expect(fake.rendererDisposed).toHaveBeenCalledOnce();
  expect(change).toHaveBeenCalledOnce(); expect(s.notify).not.toHaveBeenCalled();
});
it('streams RAD with bounded weak-device pages and loading until a rendered page', async () => {
  const s = setup(true);
  const handle = await createSplatLayer(s.options);
  expect(s.fetch).not.toHaveBeenCalled();
  expect(fake.meshOptions).toMatchObject({ paged: true, raycastable: false,
    url: 'https://example.test/data/fixture/layers/sicht/model.rad' });
  expect(fake.meshOptions.fileBytes).toBeUndefined();
  expect(fake.rendererOptions).toMatchObject({ maxPagedSplats: 131_072, lodSplatCount: 100_000, numLodFetchers: 3 });
  s.render();
  expect(s.notify).toHaveBeenLastCalledWith('Lade Gaussian Splat …');
  expect(s.loading).toHaveBeenLastCalledWith(true);
  fake.numSplats = 100;
  s.render();
  expect(s.notify).toHaveBeenLastCalledWith(expect.stringContaining('Details werden nachgeladen'));
  expect(s.loading).toHaveBeenLastCalledWith(false);
  handle.dispose();
  expect(fake.disposed).toHaveBeenCalledOnce();
  expect(fake.rendererDisposed).toHaveBeenCalledOnce();
});
it('sperrt widersprüchliche Metadaten und gibt Renderer und Mesh frei', async () => {
  const s = setup(false);
  fake.metadata.chunks = [{}];
  const h = await createSplatLayer(s.options);
  expect(h.disabled).toBe(true);
  expect(s.notify).toHaveBeenLastCalledWith(expect.stringContaining('nicht ladbar'));
  expect(s.instance.scene.add).not.toHaveBeenCalled();
  expect(fake.rendererOptions).toMatchObject({ maxPagedSplats: 1_048_576, numLodFetchers: 6 });
  expect(fake.rendererDisposed).toHaveBeenCalledOnce();
  expect(fake.disposed).toHaveBeenCalled();
});

it('restarts the first-image deadline when an initially hidden layer is enabled', async () => {
  vi.useFakeTimers();
  const s = setup(true);
  const handle = await createSplatLayer(s.options);
  handle.setVisible(false);
  await vi.advanceTimersByTimeAsync(60_000);
  expect(s.notify).not.toHaveBeenCalledWith(expect.stringContaining('kein erstes Bild'));
  expect(s.loading).toHaveBeenLastCalledWith(false);
  handle.setVisible(true);
  expect(s.loading).toHaveBeenLastCalledWith(true);
  await vi.advanceTimersByTimeAsync(60_000);
  expect(s.notify).toHaveBeenLastCalledWith(expect.stringContaining('kein erstes Bild'));
  expect(s.loading).toHaveBeenLastCalledWith(false);
  handle.dispose();
});

it('shows honest detail progress for the current view and announces completion once', async () => {
  vi.useFakeTimers();
  const s = setup(false);
  const fortschritt = vi.fn();
  const handle = await createSplatLayer({ ...s.options, fortschritt });
  const mesh = (s.instance.scene.add.mock.calls[0] as unknown[])[1] as { paged: unknown; visible: boolean };
  const drin = new Set<number>([0]);
  let pending = true;
  let gelesen = 0;
  fake.pager = { maxPages: 16, fetchPriority: [0, 3, 1, 2].map((chunk) => ({ splats: mesh.paged, chunk })),
    getSplatsChunk: (_s, c) => { gelesen++; return drin.has(c) ? {} : undefined; }, isPending: () => pending };
  await vi.advanceTimersByTimeAsync(500);
  // Vor dem ersten Bild zählt die Ladeanzeige, kein Detailstand; der Takt läuft noch gar nicht.
  expect(fortschritt).not.toHaveBeenCalled();
  expect(gelesen).toBe(0);
  fake.numSplats = 100;
  s.render();
  await vi.advanceTimersByTimeAsync(500);
  expect(fortschritt).toHaveBeenLastCalledWith('Details des Gaussian Splat 25 % (1 von 4 Abschnitten)');
  drin.add(1).add(2).add(3);
  await vi.advanceTimersByTimeAsync(500);
  expect(fortschritt).toHaveBeenLastCalledWith('Details des Gaussian Splat 99 % (4 von 4 Abschnitten)');
  expect(s.notify).not.toHaveBeenCalledWith(expect.stringContaining('vollständig'));
  pending = false;
  await vi.advanceTimersByTimeAsync(500);
  expect(fortschritt).toHaveBeenLastCalledWith(null);
  expect(s.notify).toHaveBeenLastCalledWith('Gaussian Splat für diese Ansicht vollständig geladen.');
  // Vollständig: der Takt hält an, ohne neues Bild wird nichts mehr gelesen.
  gelesen = 0;
  await vi.advanceTimersByTimeAsync(5000);
  expect(gelesen).toBe(0);
  // Neue Blickrichtung (nächstes Bild): still nachladen, „vollständig“ nicht noch einmal ansagen.
  fake.pager.fetchPriority.push({ splats: mesh.paged, chunk: 7 });
  pending = true;
  s.render();
  await vi.advanceTimersByTimeAsync(500);
  expect(fortschritt).toHaveBeenLastCalledWith('Details des Gaussian Splat 80 % (4 von 5 Abschnitten)');
  drin.add(7); pending = false;
  await vi.advanceTimersByTimeAsync(500);
  expect(fortschritt).toHaveBeenLastCalledWith(null);
  expect(s.notify.mock.calls.filter(([t]) => String(t).includes('vollständig'))).toHaveLength(1);
  // Ausgeblendet: Detailzeile sofort weg, kein Takt, auch nicht bei weiteren Bildern.
  fake.pager.fetchPriority.push({ splats: mesh.paged, chunk: 9 }); pending = true;
  s.render();
  await vi.advanceTimersByTimeAsync(500);
  expect(fortschritt).toHaveBeenLastCalledWith('Details des Gaussian Splat 83 % (5 von 6 Abschnitten)');
  handle.setVisible(false);
  expect(fortschritt).toHaveBeenLastCalledWith(null);
  gelesen = 0;
  s.render();
  await vi.advanceTimersByTimeAsync(2000);
  expect(gelesen).toBe(0);
  handle.setVisible(true);
  s.render();
  await vi.advanceTimersByTimeAsync(500);
  expect(fortschritt).toHaveBeenLastCalledWith('Details des Gaussian Splat 83 % (5 von 6 Abschnitten)');
  handle.dispose();
  expect(fortschritt).toHaveBeenLastCalledWith(null);
  const anzahl = fortschritt.mock.calls.length;
  await vi.advanceTimersByTimeAsync(2000);
  expect(fortschritt.mock.calls.length).toBe(anzahl);
});

it('hält den Detailtakt auch an, wenn die Ansicht keine Chunks anfordert, ohne „vollständig“ zu melden', async () => {
  vi.useFakeTimers();
  const s = setup(false);
  const fortschritt = vi.fn();
  const handle = await createSplatLayer({ ...s.options, fortschritt });
  let gefragt = 0;
  fake.pager = { maxPages: 16, fetchPriority: [], getSplatsChunk: () => undefined, isPending: () => { gefragt++; return false; } };
  fake.numSplats = 100;
  s.render();
  await vi.advanceTimersByTimeAsync(500);
  expect(gefragt).toBe(1);
  await vi.advanceTimersByTimeAsync(5000);
  expect(gefragt).toBe(1);
  expect(s.notify).not.toHaveBeenCalledWith(expect.stringContaining('vollständig'));
  handle.dispose();
});
