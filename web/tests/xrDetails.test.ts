import { readFileSync } from 'node:fs';
import { runInNewContext } from 'node:vm';
import { afterAll, expect, it, vi } from 'vitest';
import { ArrayCamera, Box3, Frustum, Matrix4, PerspectiveCamera, Vector2, Vector3, Vector4 } from 'three';
import View from '@giro3d/giro3d/renderer/View';
import Tiles3D from '@giro3d/giro3d/entities/Tiles3D';
import PointCloud from '@giro3d/giro3d/entities/PointCloud';
import CoordinateSystem from '@giro3d/giro3d/core/geographic/CoordinateSystem';
import type Instance from '@giro3d/giro3d/core/Instance';
import { aktiviereXrDetails, vereinigeXrAugen } from '../src/xrDetails';

// Giro3Ds importierter Decoder-Worker registriert beim Modulimport onmessage; kein Worker wird gestartet.
vi.hoisted(() => { vi.stubGlobal('onmessage', null); vi.stubGlobal('requestAnimationFrame', vi.fn(() => 1)); vi.stubGlobal('cancelAnimationFrame', vi.fn()); });
afterAll(() => vi.unstubAllGlobals());

function augen(skala = 1) {
  return new ArrayCamera([-1, 1].map((seite) => {
    const a = new PerspectiveCamera(80, 1, 0.1, 200);
    a.projectionMatrix.makePerspective(-0.09 + seite * 0.01, 0.11 + seite * 0.01, 0.12, -0.08, 0.1, 200);
    a.projectionMatrixInverse.copy(a.projectionMatrix).invert();
    a.position.set(370000.123456 + seite * 0.032 * skala, 5800000.654321, 42);
    a.rotation.y = seite * 0.04; a.scale.setScalar(skala); a.updateMatrixWorld(true);
    a.viewport = new Vector4(seite < 0 ? 0 : 900, 0, seite < 0 ? 900 : 1000, seite < 0 ? 1100 : 1200);
    return a;
  }));
}

it.each([0.01, 0.1])('Union bleibt bei near=%s eng und umfasst alle 16 Ecken (Fund 5)', (near) => {
  for (const skala of [1, 100]) {
    const xr = new ArrayCamera([-1, 1].map((seite) => {
      const a = new PerspectiveCamera(90, 1, near, 200);
      a.position.set(370000.123456 + seite * 0.032 * skala, 5800000.654321, 42);
      a.scale.setScalar(skala); a.updateMatrixWorld(true);
      return a;
    }));
    vereinigeXrAugen(xr);
    const inverse = xr.projectionMatrixInverse;
    const halbwinkel = [-1, 1].map((x) => {
      const rand = new Vector3(x, 0, -1).applyMatrix4(inverse);
      return Math.atan(Math.abs(rand.x / rand.z)) * 180 / Math.PI;
    });
    console.info('Union near/skala/Halbwinkel:', near, skala, halbwinkel);
    expect(Math.max(...halbwinkel)).toBeLessThan(47);
    const frustum = new Frustum().setFromProjectionMatrix(new Matrix4().multiplyMatrices(xr.projectionMatrix, xr.matrixWorldInverse));
    for (const a of xr.cameras) for (const x of [-1, 1]) for (const y of [-1, 1]) for (const z of [-1, 1]) {
      expect(frustum.containsPoint(new Vector3(x, y, z).applyMatrix4(a.projectionMatrixInverse).applyMatrix4(a.matrixWorld))).toBe(true);
    }
  }
});

it('Union bleibt bei einer rückwärts gerichteten Augenecke konservativ (Fund 5)', () => {
  const xr = augen();
  xr.cameras[1]!.rotation.y = Math.PI / 2; xr.cameras[1]!.updateMatrixWorld(true);
  vereinigeXrAugen(xr);
  const f = new Frustum().setFromProjectionMatrix(new Matrix4().multiplyMatrices(xr.projectionMatrix, xr.matrixWorldInverse));
  for (const a of xr.cameras) for (const x of [-1, 1]) for (const y of [-1, 1]) for (const z of [-1, 1]) {
    expect(f.planes.every((p) => p.distanceToPoint(new Vector3(x, y, z).applyMatrix4(a.projectionMatrixInverse).applyMatrix4(a.matrixWorld)) >= -1e-6)).toBe(true);
  }
});

it.each([1, 100])('Union umfasst alle Ecken beider asymmetrischen, gedrehten Augen bei Rig-Skala %s', (skala) => {
  const xr = augen(skala);
  const vorher = xr.cameras.map((a) => ({ matrix: a.matrixWorld.clone(), projektion: a.projectionMatrix.clone(), nah: a.near, fern: a.far }));
  vereinigeXrAugen(xr);
  const frustum = new Frustum().setFromProjectionMatrix(new Matrix4().multiplyMatrices(xr.projectionMatrix, xr.matrixWorldInverse));
  for (const [i, a] of xr.cameras.entries()) {
    for (const x of [-1, 1]) for (const y of [-1, 1]) for (const z of [-1, 1]) {
      const p = new Vector3(x, y, z).applyMatrix4(a.projectionMatrixInverse).applyMatrix4(a.matrixWorld);
      expect(frustum.containsPoint(p)).toBe(true);
    }
    expect(a.matrixWorld).toEqual(vorher[i]!.matrix); expect(a.projectionMatrix).toEqual(vorher[i]!.projektion);
    expect(a.near).toBe(vorher[i]!.nah); expect(a.far).toBe(vorher[i]!.fern);
  }
  expect(xr.scale.toArray()).toEqual([1, 1, 1]);
  expect(frustum.containsPoint(new Vector3(370000, 5800000, 100000))).toBe(false);
});

it('echte Giro3D-View und Tiles3D: XR-Auflösung, beide Kameras, Nachladen und vollständige Abmeldung', () => {
  const desktop = new PerspectiveCamera(), welt = new PerspectiveCamera();
  welt.updateProjectionMatrix = () => undefined;
  const view = new View({ width: 800, height: 600, camera: welt, crs: CoordinateSystem.epsg3857 });
  const a = new Tiles3D({ url: '/synthetisch/tileset.json' }), b = new Tiles3D({ url: '/synthetisch/zweite.json' });
  a.tiles.setCamera(desktop);
  const liste = [a];
  const renderer = { getSize: (v: Vector2) => v.set(1280, 720) };
  const instance = { view, renderer, getEntities: () => liste } as unknown as Instance;
  const altSetzen = view.setSize, altTiles = a.tiles.setResolutionFromRenderer;
  const aufloesung = vi.spyOn(a.tiles, 'setResolution');
  const adapter = aktiviereXrDetails(instance, desktop, welt), xr = augen();
  vereinigeXrAugen(xr);
  adapter.frame(xr); view.setSize(300, 200); view.update();
  expect([view.width, view.height]).toEqual([1000, 1200]);
  expect(a.tiles.cameras).toEqual(xr.cameras);
  expect(aufloesung).toHaveBeenCalledWith(xr.cameras[0], 900, 1100);
  expect(aufloesung).toHaveBeenCalledWith(xr.cameras[1], 1000, 1200);
  a.tiles.setResolutionFromRenderer(welt, renderer as never);
  expect(a.tiles.hasCamera(welt)).toBe(false);
  // Tiles3D.preprocess registriert bei Nachladen die aktuelle View-Kamera.
  b.tiles.setCamera(welt); liste.push(b); adapter.frame(xr);
  expect(b.tiles.cameras).toEqual(xr.cameras);
  const spaet = new Tiles3D({ url: '/synthetisch/spaet.json' });
  spaet.tiles.setCamera(welt); liste.push(spaet); // Kein weiteres XR-Bild vor end.
  adapter.ende(); adapter.ende();
  expect(spaet.tiles.cameras).toEqual([desktop]);
  expect(a.tiles.cameras).toEqual([desktop]); expect(b.tiles.cameras).toEqual([desktop]);
  expect(a.tiles.setResolutionFromRenderer).toBe(altTiles); expect(view.setSize).toBe(altSetzen);
  expect(aufloesung).toHaveBeenLastCalledWith(desktop, 1280, 720);
  view.setSize(123, 456); expect(view.height).toBe(456);
  a.dispose(); b.dispose(); spaet.dispose();
});

it('echte PointCloud-SSE verfeinert, wenn nur das nähere Auge genügend Pixel sieht', () => {
  const wolke = new PointCloud({ source: { addEventListener: vi.fn(), removeEventListener: vi.fn(), dispose: vi.fn() } as never });
  const testWolke = wolke as unknown as { testNodeSSE(v: { camera: PerspectiveCamera }, n: unknown, f: number): boolean };
  const original = testWolke.testNodeSSE;
  const desktop = new PerspectiveCamera(), welt = new PerspectiveCamera();
  const view = new View({ width: 100, height: 100, camera: welt, crs: CoordinateSystem.epsg3857 });
  const xr = augen(100), nah = xr.cameras[1]!;
  const knoten = { depth: 1, geometricError: 0.01, center: nah.position.clone().add(new Vector3(0, 0, -0.2)), volume: new Box3() };
  wolke.pointSize = 1;
  welt.position.copy(nah.position).add(new Vector3(100, 0, 0));
  expect(testWolke.testNodeSSE({ camera: welt }, knoten, 50)).toBe(false);
  const adapter = aktiviereXrDetails({ view, getEntities: () => [wolke] } as unknown as Instance, desktop, welt);
  adapter.frame(xr);
  expect(testWolke.testNodeSSE({ camera: welt }, knoten, 50)).toBe(true);
  adapter.ende(); expect(testWolke.testNodeSSE).toBe(original); wolke.dispose();
});


it('führt threes originale Union aus: paralleles 1:1 passt, Rig-Skala verletzt die Annahmen', () => {
  // Private reine Bibliotheksfunktion unverändert ausführen, ohne WebGL/Runtime oder Bibliothekspatch.
  const quelle = readFileSync(new URL('../node_modules/three/src/renderers/webxr/WebXRManager.js', import.meta.url), 'utf8');
  const anfang = quelle.indexOf('function setProjectionFromUnion('), ende = quelle.indexOf('function updateCamera(', anfang);
  expect(anfang).toBeGreaterThan(0); expect(ende).toBeGreaterThan(anfang);
  const union = runInNewContext(`${quelle.slice(anfang, ende)}; setProjectionFromUnion`, {
    cameraLPos: new Vector3(), cameraRPos: new Vector3(),
  }) as (k: ArrayCamera, l: PerspectiveCamera, r: PerspectiveCamera) => void;
  const fehlt = (k: ArrayCamera) => {
    const f = new Frustum().setFromProjectionMatrix(new Matrix4().multiplyMatrices(k.projectionMatrix, k.matrixWorldInverse));
    return k.cameras.flatMap((a) => [-1, 1].flatMap((x) => [-1, 1].flatMap((y) => [-1, 1].map((z) =>
      new Vector3(x, y, z).applyMatrix4(a.projectionMatrixInverse).applyMatrix4(a.matrixWorld)))))
      .filter((p) => f.planes.some((e) => e.distanceToPoint(p) < -1e-6)).length;
  };
  for (const skala of [1, 100]) {
    const k = augen(skala);
    for (const a of k.cameras) { a.rotation.set(0, 0, 0); a.updateMatrixWorld(true); a.updateProjectionMatrix(); }
    union(k, k.cameras[0]!, k.cameras[1]!);
    expect(fehlt(k) === 0).toBe(skala === 1);
    vereinigeXrAugen(k); expect(fehlt(k)).toBe(0);
  }
});
