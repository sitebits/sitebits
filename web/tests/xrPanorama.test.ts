import { expect, it, vi } from 'vitest';
import { Group, Matrix4, Mesh, PerspectiveCamera, Scene, Vector3 } from 'three';
import type { BufferGeometry, Material, WebGLRenderer } from 'three';
import { erstelleXrPanorama } from '../src/xrPanorama';
import { panoramaGeometrie, panoramaTexturIo } from '../src/panoramaBausteine';
import { xrTestStation } from './fixtures/xrStation';

it('gemeinsame Geometrie enthält Weltorientierung aus der Bildpose und unveränderte UVs', () => {
  const s = xrTestStation(), bild = s.panorama!.faces[0]!.image;
  const g = panoramaGeometrie(bild), pos = g.getAttribute('position');
  const mitte = new Vector3(); for (let i = 0; i < pos.count; i++) mitte.add(new Vector3().fromBufferAttribute(pos, i));
  expect(mitte.normalize().distanceTo(new Vector3(1, 0, 0))).toBeLessThan(1e-7);
  expect(Array.from(g.getAttribute('uv').array)).toEqual([0, 0, 1, 0, 1, 1, 0, 1]);
  expect(Array.from(g.index!.array)).toEqual([0, 3, 2, 0, 2, 1]); g.dispose();
});

it('Panorama folgt dem Kopf, rendert mono pro Auge und gibt alle sechs Texturen/Geometrien frei', async () => {
  const szene = new Scene(), bilder: { close: ReturnType<typeof vi.fn> }[] = [];
  const dispose = vi.fn(panoramaTexturIo.disposeTexture);
  const io = { ...panoramaTexturIo, disposeTexture: dispose, fetchImage: vi.fn(async () => {
    const bmp = { close: vi.fn() }; bilder.push(bmp); return bmp as unknown as ImageBitmap;
  }) };
  const melden = vi.fn(), pano = erstelleXrPanorama(szene, 'https://example.invalid/synthetisch/', melden, io), s = xrTestStation();
  pano.oeffnen(s);
  await vi.waitFor(() => expect(io.fetchImage).toHaveBeenCalledTimes(6));
  expect(pano.texturBytes).toBe(6 * 64 * 64 * 4);
  const kopf = new Vector3(...s.pose.translation).add(new Vector3(1, 2, 3));
  pano.frame(kopf, 0.1, 1000);
  const gruppe = szene.getObjectByName('scanview-xr-panorama') as Group;
  expect(gruppe.position).toEqual(kopf); expect(gruppe.children).toHaveLength(6);
  const mesh = gruppe.children[0] as Mesh<BufferGeometry, Material>;
  for (const x of [-0.032, 0.032]) {
    const auge = new PerspectiveCamera(); auge.position.copy(kopf).add(new Vector3(x, 0, 0)); auge.updateMatrixWorld(true);
    mesh.onBeforeRender({} as WebGLRenderer, szene, auge, mesh.geometry, mesh.material, null as never);
    const relativ = new Matrix4().multiplyMatrices(auge.matrixWorldInverse, mesh.matrixWorld);
    expect(new Vector3().setFromMatrixPosition(relativ).length()).toBeLessThan(1e-8);
  }
  const geos = gruppe.children.map((o) => vi.spyOn((o as Mesh).geometry, 'dispose'));
  pano.verlassen(); pano.verlassen(); pano.ende();
  expect(pano.station).toBeNull(); expect(pano.texturBytes).toBe(0); expect(szene.children).toEqual([]);
  expect(dispose).toHaveBeenCalledTimes(6); for (const bmp of bilder) expect(bmp.close).toHaveBeenCalledTimes(1);
  for (const spy of geos) expect(spy).toHaveBeenCalledTimes(1);
  expect(melden).not.toHaveBeenCalled();
});

it('verspätete Bitmap-Antworten nach Wechsel/Ende werden geschlossen, nie hochgeladen', async () => {
  const antworten: ((bild: ImageBitmap) => void)[] = [], signale: AbortSignal[] = [];
  const makeTexture = vi.fn(panoramaTexturIo.makeTexture);
  const io = { ...panoramaTexturIo, makeTexture, fetchImage: (_url: string, signal: AbortSignal) => {
    signale.push(signal); return new Promise<ImageBitmap>((resolve) => antworten.push(resolve));
  } };
  const szene = new Scene(), pano = erstelleXrPanorama(szene, 'https://example.invalid/synthetisch/', vi.fn(), io);
  pano.oeffnen(xrTestStation('S01')); pano.oeffnen(xrTestStation('S02')); pano.ende();
  expect(signale.every((s) => s.aborted)).toBe(true);
  const bilder = antworten.map((antwort) => { const bmp = { close: vi.fn() }; antwort(bmp as unknown as ImageBitmap); return bmp; });
  await Promise.resolve();
  for (const b of bilder) expect(b.close).toHaveBeenCalledTimes(1);
  expect(makeTexture).not.toHaveBeenCalled(); expect(pano.texturBytes).toBe(0); expect(szene.children).toEqual([]);
});

it('Station ohne Panorama verlässt das vorhandene Panorama und legt keine Geometrie an', () => {
  const szene = new Scene(), io = { ...panoramaTexturIo, fetchImage: vi.fn(async () => ({ close: vi.fn() }) as unknown as ImageBitmap) };
  const p = erstelleXrPanorama(szene, 'https://example.invalid/synthetisch/', vi.fn(), io);
  p.oeffnen({ ...xrTestStation(), panorama: null });
  expect(io.fetchImage).not.toHaveBeenCalled(); expect(szene.children).toEqual([]); p.ende();
});
