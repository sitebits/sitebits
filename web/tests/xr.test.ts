import { afterEach, describe, expect, it, vi } from 'vitest';
import { Group, Matrix4, PerspectiveCamera, Vector2, Vector3, WebGLRenderTarget } from 'three';
import MainLoop from '@giro3d/giro3d/core/MainLoop';
import View from '@giro3d/giro3d/renderer/View';
import CoordinateSystem from '@giro3d/giro3d/core/geographic/CoordinateSystem';
import type Instance from '@giro3d/giro3d/core/Instance';
import { erstelleXrRig, schuetzeXrRenderziel, uebernehmeXrSchleife } from '../src/xrAdapter';
import type { XrMainLoop } from '../src/xrAdapter';

afterEach(() => vi.unstubAllGlobals());

describe('XR-Rig in Z-oben-Welt', () => {
  it.each([0, Math.PI / 2, Math.PI, -Math.PI / 3])('behält Gier %s und bildet Y auf Z ab', (gier) => {
    const richtung = new Vector3(Math.cos(gier), Math.sin(gier), -0.5).normalize();
    const rig = erstelleXrRig(new Vector3(12, 34, 56), richtung);
    expect(new Vector3(0, 1, 0).applyQuaternion(rig.quaternion).distanceTo(new Vector3(0, 0, 1))).toBeLessThan(1e-14);
    const blick = new Vector3(0, 0, -1).applyQuaternion(rig.quaternion);
    expect(blick.distanceTo(new Vector3(richtung.x, richtung.y, 0).normalize())).toBeLessThan(1e-14);
    const zurueck = new Matrix4().copy(rig.matrixWorld).invert().multiply(rig.matrixWorld);
    zurueck.elements.forEach((v, i) => expect(v).toBeCloseTo(new Matrix4().elements[i]!, 12));
  });

  it('erhält Millimeter bei großen UTM-Koordinaten und lokaler Kopfbewegung', () => {
    const position = new Vector3(370000.123456, 5800000.654321, 153.456789);
    const rig = erstelleXrRig(position, new Vector3(0, 1, 0));
    const kopf = new PerspectiveCamera();
    rig.add(kopf);
    kopf.position.set(0.001234, 0.002345, -0.003456);
    rig.updateMatrixWorld(true);
    const welt = kopf.getWorldPosition(new Vector3());
    expect(welt.distanceTo(position.clone().add(new Vector3(0.001234, 0.003456, 0.002345)))).toBeLessThan(1e-9);
    const lokal = rig.worldToLocal(welt.clone());
    expect(lokal.distanceTo(kopf.position)).toBeLessThan(1e-9);
    // Negativkontrolle: der Weltpunkt in Float32 verlöre hier die Submillimeter-Präzision.
    expect(new Vector3(...new Float32Array(welt.toArray())).distanceTo(welt)).toBeGreaterThan(0.01);
    expect(rig.position.toArray()).toEqual(position.toArray());
  });

  it('liefert bei senkrechtem Blick eine endliche, aufrechte Orientierung', () => {
    const rig = erstelleXrRig(new Vector3(), new Vector3(0, 0, -1));
    expect(rig.quaternion.toArray().every(Number.isFinite)).toBe(true);
    expect(new Vector3(0, 0, -1).applyQuaternion(rig.quaternion).y).toBeCloseTo(1);
  });
});

describe('Renderziel-Shim', () => {
  it('schützt null, erlaubt Offscreen-Pässe, erfasst jeden Frame neu und stellt Originalfunktion her', () => {
    let gebunden: WebGLRenderTarget | null = null;
    const renderer = {
      xr: { isPresenting: true },
      getRenderTarget: () => gebunden,
      setRenderTarget: vi.fn<(ziel: WebGLRenderTarget | null, seite?: number, mip?: number) => void>((ziel) => { gebunden = ziel; }),
    };
    const original = renderer.setRenderTarget;
    const xr = new WebGLRenderTarget();
    const offscreen = new WebGLRenderTarget();
    const neu = new WebGLRenderTarget();
    const shim = schuetzeXrRenderziel(renderer);
    expect(shim.renderZielOk()).toBe(false);
    renderer.setRenderTarget(xr);
    shim.frame();
    renderer.setRenderTarget(null);
    expect(gebunden).toBe(xr);
    expect(shim.renderZielOk()).toBe(true);
    renderer.setRenderTarget(offscreen, 2, 3);
    expect(original).toHaveBeenLastCalledWith(offscreen, 2, 3);
    expect(shim.renderZielOk()).toBe(false);
    renderer.setRenderTarget(null);
    expect(gebunden).toBe(xr);
    renderer.setRenderTarget(neu);
    shim.frame();
    renderer.setRenderTarget(null);
    expect(gebunden).toBe(neu);
    renderer.xr.isPresenting = false;
    renderer.setRenderTarget(null);
    expect(gebunden).toBeNull();
    renderer.xr.isPresenting = true;
    shim.ende();
    expect(renderer.setRenderTarget).toBe(original);
    renderer.setRenderTarget(null);
    expect(gebunden).toBeNull();
    expect(shim.renderZielOk()).toBe(false);
  });
});

describe('Giro3D-Frameguard mit echtem MainLoop 2.0.4', () => {
  function umgebung() {
    const wartend: FrameRequestCallback[] = [];
    vi.stubGlobal('requestAnimationFrame', (cb: FrameRequestCallback) => wartend.push(cb));
    const view = new View({ width: 800, height: 600, crs: CoordinateSystem.epsg3857 });
    const render = vi.fn();
    const ereignisse: string[] = [];
    const inst = {
      view, render,
      getEntities: () => [],
      threeObjects: new Group(),
      engine: { getWindowSize: () => new Vector2(800, 600) },
      dispatchEvent: (e: { type: string }) => { ereignisse.push(e.type); },
    } as unknown as Instance;
    const loop = new MainLoop();
    return { loop, inst, render, wartend, ereignisse };
  }

  it('belegt den verschluckten immediate-Aufruf ohne Guard', () => {
    const { loop, inst, render, wartend } = umgebung();
    loop.scheduleUpdate(inst);
    loop.scheduleUpdate(inst, inst.view.camera, { immediate: true });
    expect(render).not.toHaveBeenCalled();
    expect(wartend).toHaveLength(1);
    wartend[0]!(0);
    expect(render).toHaveBeenCalledTimes(1);
  });

  it('rendert genau einmal je XR-Frame trotz altem rAF und Nachmeldungen und kehrt zu Desktop zurück', () => {
    const { loop, inst, render, wartend, ereignisse } = umgebung();
    loop.scheduleUpdate(inst);
    const original = loop.scheduleUpdate;
    const adapter = uebernehmeXrSchleife(loop as unknown as XrMainLoop<Instance>, inst, inst.view.camera);
    render.mockImplementation(() => loop.scheduleUpdate(inst, { nachgeladen: true }, { immediate: true }));
    expect(adapter.frame(10)).toBe(true);
    expect(render).toHaveBeenCalledTimes(1);
    wartend.shift()!(11); // Schon vor Sitzungsbeginn geplanter window-rAF: darf nicht zeichnen.
    expect(render).toHaveBeenCalledTimes(1);
    expect(adapter.frame(10)).toBe(false);
    loop.scheduleUpdate(inst, inst.view.camera, { immediate: true });
    expect(adapter.frame(20)).toBe(true);
    expect(render).toHaveBeenCalledTimes(2);
    expect(ereignisse.filter((x) => x === 'update-start')).toHaveLength(2);
    expect(wartend).toHaveLength(0);
    adapter.ende();
    adapter.ende();
    expect(loop.scheduleUpdate).toBe(original);
    expect(adapter.frame(30)).toBe(false);
    render.mockImplementation(() => undefined);
    loop.scheduleUpdate(inst);
    expect(wartend).toHaveLength(1);
    wartend[0]!(40);
    expect(render).toHaveBeenCalledTimes(3);
    expect(inst.view.camera.matrixAutoUpdate).toBe(true);
  });
});
