import { readFileSync } from 'node:fs';
import { runInNewContext } from 'node:vm';
import { setImmediate } from 'node:timers/promises';
import { expect, it, vi } from 'vitest';
import { Matrix4, Object3D, PerspectiveCamera, Scene, Vector2, Vector3, Vector4 } from 'three';
import type { SparkRenderer } from '@sparkjsdev/spark';
import type { WebGLRenderer } from 'three';
import { lokaleSplatKamera, lokalerSplatBezug } from '../src/xrSplat';

it('belegt Float32-Verlust bei UTM und erhält lokale Stereo-Abstände vor dem Upload', () => {
  const ursprung = new Vector3(370000.123456, 5800000.654321, 42);
  const punkt = new Vector3(0.019, 0.271, -2);
  const runden = (v: Vector3) => new Vector3(...v.toArray().map(Math.fround));
  const weltGpu = runden(runden(ursprung).add(runden(punkt)));
  const naiv = runden(weltGpu.sub(runden(ursprung)));
  const fehlerMm = naiv.clone().sub(punkt).multiplyScalar(1000);
  console.info('UTM Float32: Raster x=31.25 mm, y=500 mm; Beispiel Shaderfehler [mm]', fehlerMm.toArray());
  expect(Math.abs(fehlerMm.x)).toBeGreaterThan(10);
  expect(Math.abs(fehlerMm.y)).toBeGreaterThan(200);
  const lokalPunkte: Vector3[] = [];
  for (const x of [-0.032, 0.032]) {
    const kamera = new PerspectiveCamera(80, 1, 0.1, 1000);
    kamera.position.copy(ursprung).add(new Vector3(x, 0, 0)); kamera.updateMatrixWorld(true);
    const lokal = lokaleSplatKamera(kamera, ursprung);
    expect(lokal.getWorldPosition(new Vector3()).distanceTo(new Vector3(x, 0, 0))).toBeLessThan(1e-9);
    const gpu = new Matrix4().fromArray(lokal.matrixWorldInverse.elements.map(Math.fround));
    const gesehen = runden(runden(punkt).applyMatrix4(gpu)); lokalPunkte.push(gesehen);
    const erwartet = punkt.clone().sub(new Vector3(x, 0, 0));
    expect(gesehen.distanceTo(erwartet) * 1000).toBeLessThan(0.001);
  }
  expect(lokalPunkte[0]!.x - lokalPunkte[1]!.x).toBeCloseTo(0.064, 8);
});

it('erhält inverse Rig-Skala und Rotation in der lokalen Kovarianzbasis', () => {
  const ursprung = new Vector3(370000, 5800000, 42);
  const kamera = new PerspectiveCamera(); kamera.position.copy(ursprung).add(new Vector3(20, 30, 40));
  kamera.rotation.z = 0.32; kamera.scale.setScalar(100); kamera.updateMatrixWorld(true);
  const lokal = lokaleSplatKamera(kamera, ursprung);
  const punkt = new Vector3(21, 32, 43);
  expect(punkt.clone().applyMatrix4(lokal.matrixWorldInverse).distanceTo(
    punkt.clone().add(ursprung).applyMatrix4(kamera.matrixWorldInverse))).toBeLessThan(1e-10);
  expect(lokal.scale.x).toBeCloseTo(100);
});

it('benutzt einen festen lokalen Raum über Sitzungswechsel, pro Stereo-Bild eine Aktualisierung und gibt ihn frei', async () => {
  const ursprung = new Vector3(370000, 5800000, 42), szene = new Scene(), mesh = new Object3D();
  mesh.position.copy(ursprung); szene.add(mesh);
  const original = vi.fn(), update = vi.fn(async () => undefined);
  const spark = Object.assign(new Object3D(), { autoUpdate: true, onBeforeRender: original,
    update, updateInternal: update, renderSize: new Vector2(), uniforms: { renderSize: { value: new Vector2() } } }) as unknown as SparkRenderer;
  szene.add(spark);
  const ende = lokalerSplatBezug(spark, mesh, ursprung, vi.fn());
  const renderer = { info: { render: { frame: 1 } }, xr: { isPresenting: false, getCamera: () => auge }, getDrawingBufferSize: (v: Vector2) => v.set(800, 600),
    getCurrentViewport: (v: Vector4) => v.set(0, 0, 900, 1100), getPixelRatio: () => 1, setViewport: vi.fn() } as unknown as WebGLRenderer;
  const auge = new PerspectiveCamera(); auge.position.copy(ursprung); auge.viewport = new Vector4(0, 0, 900, 1100); auge.updateMatrixWorld(true);
  spark.onBeforeRender(renderer, szene, auge); spark.onBeforeRender(renderer, szene, auge);
  expect(update).toHaveBeenCalledTimes(1); expect(original).toHaveBeenCalledTimes(2);
  expect(mesh.position).toEqual(new Vector3()); expect(mesh.parent).not.toBe(szene);
  expect(spark.uniforms.renderSize.value.toArray()).toEqual([900, 1100]);
  // XR-Frames laufen in getrennten Tasks; Sortier-Promise einschließlich finally abschließen.
  await setImmediate();
  const lokal = original.mock.calls[0]![2] as PerspectiveCamera;
  expect(lokal.getWorldPosition(new Vector3())).toEqual(new Vector3());
  const eltern = mesh.parent;
  renderer.xr.isPresenting = true; renderer.info.render.frame = 2;
  spark.onBeforeRender(renderer, szene, auge); spark.onBeforeRender(renderer, szene, auge);
  expect(update).toHaveBeenCalledTimes(2); expect(mesh.parent).toBe(eltern);
  await setImmediate();
  renderer.xr.isPresenting = false; renderer.info.render.frame = 3;
  spark.onBeforeRender(renderer, szene, auge);
  expect(update).toHaveBeenCalledTimes(3); expect(mesh.parent).toBe(eltern);
  ende(); ende(); expect(mesh.parent).toBeNull();
  expect(spark.autoUpdate).toBe(true); expect(spark.onBeforeRender).toBe(original);
});

function sparkPruefstand(xr: boolean, pixelRatio = 1) {
  // Originalmethoden ohne Modulimport (WASM/Worker/WebGL): die geprüfte Änderungsentscheidung
  // stammt aus Spark 2.3.0 selbst. Nur Akkumulator-GPU-Arbeit und Worker werden ersetzt.
  const quelle = readFileSync(new URL('../node_modules/@sparkjsdev/spark/dist/spark.module.js', import.meta.url), 'utf8');
  const start = quelle.indexOf('\tasync update({ scene, camera })'), ende = quelle.indexOf('\tasync driveSort()', start);
  const dirtyStart = quelle.indexOf('\tsetDirty() {', quelle.indexOf('class SparkRenderer'));
  const dirtyEnde = quelle.indexOf('\tonBeforeRender(', dirtyStart);
  expect(start).toBeGreaterThan(0); expect(ende).toBeGreaterThan(start); expect(dirtyStart).toBeGreaterThan(0);
  const methoden = runInNewContext(`({${quelle.slice(dirtyStart, dirtyEnde)},${quelle.slice(start, ende).replace('async updateInternal', ',async updateInternal')}})`, {
    THREE: { Vector3 }, SplatMesh: Object3D,
  }) as Pick<SparkRenderer, 'update' | 'setDirty'>;
  const mesh = new Object3D(), szene = new Scene(), kamera = new PerspectiveCamera();
  kamera.viewport = new Vector4(0, 0, 900, 1100); kamera.updateMatrixWorld(true);
  const voll = { name: 'xr', viewport: new Vector4(0, 0, 1800, 1100) };
  const offscreen = { name: 'generate', viewport: new Vector4(0, 0, 256, 256) };
  let ziel = voll;
  const viewport = kamera.viewport.clone();
  const protokoll: { aktion: string; viewport: number[] }[] = [];
  const renderer = {
    info: { render: { frame: 0 } }, xr: { isPresenting: xr, getCamera: () => kamera },
    getDrawingBufferSize: (v: Vector2) => v.set(800, 600), getPixelRatio: () => pixelRatio,
    getCurrentViewport: (v: Vector4) => v.copy(viewport),
    setViewport: (v: Vector4) => { viewport.copy(v).multiplyScalar(pixelRatio); protokoll.push({ aktion: 'viewport', viewport: viewport.toArray() }); },
    setRenderTarget: (neu: typeof voll) => { ziel = neu; viewport.copy(neu.viewport); protokoll.push({ aktion: `target:${neu.name}`, viewport: viewport.toArray() }); },
  };
  let version = 1;
  const notifyChange = vi.fn();
  const generate = vi.fn();
  const akkumulator = () => ({ version: 0, mappingVersion: 0, viewOrigin: new Vector3(), viewDirection: new Vector3(),
    prepareGenerate({ camera }: { camera: PerspectiveCamera }) {
      const stand = version + (mesh.visible ? 0 : 100);
      return { version: stand, mappingVersion: 0, visibleGenerators: [], generate: () => {
        generate(); this.version = stand;
        camera.getWorldPosition(this.viewOrigin); camera.getWorldDirection(this.viewDirection);
        const vorher = ziel; renderer.setRenderTarget(offscreen); renderer.setRenderTarget(vorher);
      } };
    },
  });
  const current = akkumulator();
  const spark = Object.assign(new Object3D(), methoden, {
    renderer, autoUpdate: true, dirty: false, onDirty: notifyChange,
    sortedCenter: new Vector3(), sortedDir: new Vector3(0, 0, -1), current, display: current,
    accumulators: [akkumulator(), akkumulator()], renderSize: new Vector2(),
    uniforms: { renderSize: { value: new Vector2() } },
    onBeforeRender() { this.dirty = false; },
    async driveSort() {
      this.sortedCenter.copy(this.current.viewOrigin); this.sortedDir.copy(this.current.viewDirection);
      await Promise.resolve();
    },
  });
  const beenden = lokalerSplatBezug(spark as unknown as SparkRenderer, mesh, new Vector3(), vi.fn());
  const zeichnen = (auge = kamera) => {
    viewport.copy(auge.viewport!);
    (spark as unknown as SparkRenderer).onBeforeRender(renderer as unknown as WebGLRenderer, szene, auge);
    protokoll.push({ aktion: 'splat', viewport: viewport.toArray() });
    protokoll.push({ aktion: 'menue', viewport: viewport.toArray() });
  };
  const bild = async () => { renderer.info.render.frame++; zeichnen(); await setImmediate(); };
  return { bild, zeichnen, renderer, kamera, mesh, notifyChange, generate, protokoll, beenden,
    nachladen: () => { version++; } };
}

it.each([false, true])('Spark kommt mit eigener Änderungsprüfung zur Ruhe, XR=%s (Fund 1)', async (xr) => {
  const p = sparkPruefstand(xr);
  await p.bild();
  expect(p.generate).toHaveBeenCalledTimes(1);
  expect(p.notifyChange).toHaveBeenCalledTimes(1);
  for (let i = 0; i < 20; i++) await p.bild();
  expect(p.generate).toHaveBeenCalledTimes(1); expect(p.notifyChange).toHaveBeenCalledTimes(1);
  p.kamera.position.x += 0.01; p.kamera.updateMatrixWorld(true); await p.bild();
  expect(p.generate).toHaveBeenCalledTimes(2);
  p.kamera.rotation.y += 0.1; p.kamera.updateMatrixWorld(true); await p.bild();
  expect(p.generate).toHaveBeenCalledTimes(3);
  p.nachladen(); await p.bild(); expect(p.generate).toHaveBeenCalledTimes(4);
  p.mesh.visible = false; await p.bild(); expect(p.generate).toHaveBeenCalledTimes(5);
  for (let i = 0; i < 20; i++) await p.bild();
  expect(p.generate).toHaveBeenCalledTimes(5); expect(p.notifyChange).toHaveBeenCalledTimes(5);
  p.mesh.visible = true; await p.bild(); expect(p.generate).toHaveBeenCalledTimes(6);
  p.beenden();
});

it.each([1, 2])('restauriert nach Generate den Viewport jedes Auges, Pixelverhältnis %s (Fund 2)', async (pixelRatio) => {
  const p = sparkPruefstand(true, pixelRatio), rechts = p.kamera.clone();
  rechts.viewport = new Vector4(900, 0, 900, 1100);
  for (let i = 0; i < 2; i++) {
    p.renderer.info.render.frame++; p.nachladen();
    p.zeichnen(); p.zeichnen(rechts); await setImmediate();
  }
  expect(p.generate).toHaveBeenCalledTimes(2);
  expect(p.protokoll.filter((e) => e.aktion === 'target:xr')).toHaveLength(2);
  expect(p.protokoll.filter((e) => e.aktion === 'splat' || e.aktion === 'menue').map((e) => e.viewport)).toEqual([
    [0, 0, 900, 1100], [0, 0, 900, 1100], [900, 0, 900, 1100], [900, 0, 900, 1100],
    [0, 0, 900, 1100], [0, 0, 900, 1100], [900, 0, 900, 1100], [900, 0, 900, 1100],
  ]);
  p.beenden();
});
