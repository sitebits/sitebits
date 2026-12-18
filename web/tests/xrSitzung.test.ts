// Sitzungs-Lebenszyklus ohne Browser/WebGL: reale three-Kameras, Giro3D-View/MainLoop,
// nur DOM, XR-Runtime und Renderer sind Attrappen.
import { afterEach, describe, expect, it, vi } from 'vitest';
import { EventDispatcher, Group, PerspectiveCamera, Vector2, Vector3, WebGLRenderTarget } from 'three';
import MainLoop from '@giro3d/giro3d/core/MainLoop';
import View from '@giro3d/giro3d/renderer/View';
import CoordinateSystem from '@giro3d/giro3d/core/geographic/CoordinateSystem';
import { installiereXr } from '../src/xr';

afterEach(() => vi.unstubAllGlobals());

function umgebung(suche = '?xr=1') {
  const knopf = Object.assign(new EventTarget(), { disabled: false });
  const anhaengen = vi.fn();
  vi.stubGlobal('window', {});
  vi.stubGlobal('location', { search: suche });
  vi.stubGlobal('document', { createElement: (typ: string) => typ === 'canvas' ? { getContext: () => ({ fillRect: vi.fn(), strokeRect: vi.fn(), fillText: vi.fn() }) } : knopf, body: { append: anhaengen } });
  const raf = vi.fn();
  vi.stubGlobal('requestAnimationFrame', raf);
  const session = Object.assign(new EventTarget(), { inputSources: [], requestReferenceSpace: vi.fn(async () => ({})), end: vi.fn(async () => { session.dispatchEvent(new Event('end')); }) });
  const anfordern = vi.fn(async () => session);
  const unterstuetzt = vi.fn(async () => true);
  vi.stubGlobal('navigator', { xr: { requestSession: anfordern, isSessionSupported: unterstuetzt } });
  const kamera = new PerspectiveCamera(43, 4 / 3, 0.3, 2345);
  kamera.position.set(370000.123456, 5800000.654321, 42);
  kamera.up.set(0, 0, 1);
  const ziel = kamera.position.clone().add(new Vector3(3, 4, -1));
  kamera.lookAt(ziel);
  const parent = new Group();
  parent.add(kamera);
  parent.updateMatrixWorld(true);
  const view = new View({ width: 800, height: 600, crs: CoordinateSystem.epsg3857, camera: kamera });
  const controls = Object.assign(new EventDispatcher<{ change: unknown }>(), { enabled: true, target: ziel, update: vi.fn() });
  view.setControls(controls);
  const mainLoop = new MainLoop();
  const originalPlanen = mainLoop.scheduleUpdate;
  let gebunden: WebGLRenderTarget | null = null;
  const xrZiel = new WebGLRenderTarget();
  const xrKamera = new PerspectiveCamera();
  xrKamera.projectionMatrix.makePerspective(-0.15, 0.16, 0.14, -0.13, 0.1, 2000);
  xrKamera.projectionMatrixInverse.copy(xrKamera.projectionMatrix).invert();
  const projection = xrKamera.projectionMatrix.clone();
  let bild: ((zeit: number, frame: XRFrame) => void) | null = null;
  const renderer = {
    pixel: 2 as number | null,
    shadowMap: { enabled: true },
    getPixelRatio: () => renderer.pixel,
    setPixelRatio: vi.fn((p: number | null) => { renderer.pixel = p; }),
    getRenderTarget: () => gebunden,
    setRenderTarget: vi.fn((ziel: WebGLRenderTarget | null) => { gebunden = ziel; }),
    setAnimationLoop: vi.fn((cb: typeof bild) => { bild = cb; }),
    xr: {
      enabled: false, isPresenting: false, cameraAutoUpdate: true,
      setReferenceSpaceType: vi.fn(),
      setFramebufferScaleFactor: vi.fn(), getFoveation: () => undefined, setFoveation: vi.fn(),
      getReferenceSpace: () => ({}),
      getCamera: () => xrKamera,
      updateCamera: (cam: PerspectiveCamera) => {
        cam.position.set(0.001, 0.002, -0.003);
        cam.updateMatrixWorld(true);
        xrKamera.matrixWorld.copy(cam.matrixWorld);
        xrKamera.matrixWorldInverse.copy(cam.matrixWorld).invert();
      },
      setSession: vi.fn(async (s: typeof session) => {
        s.addEventListener('end', () => {
          renderer.setRenderTarget(null); // Wie three: vor isPresenting=false, muss Canvas treffen.
          // Wie three, wenn die Sitzung vor makeXRCompatible endet (WebXRManager.js:67–68, :261–262):
          // gesichertes Pixelverhältnis ist noch null. Der Adapter muss das selbst korrigieren.
          renderer.setPixelRatio(null);
          renderer.xr.isPresenting = false;
        });
        renderer.xr.isPresenting = true;
      }),
    },
  };
  const originalZiel = renderer.setRenderTarget;
  const optionen = { enableEDL: true, enableInpainting: true, enablePointCloudOcclusion: true };
  const render = vi.fn(() => { renderer.setRenderTarget(null); });
  const instance = {
    view, renderer, mainLoop, render, renderingOptions: optionen,
    engine: { getWindowSize: () => new Vector2(1920, 1080), onWindowResize: vi.fn() },
    domElement: { clientWidth: 1280, clientHeight: 720 },
    scene: new Group(), threeObjects: new Group(), getEntities: () => [], dispatchEvent: vi.fn(),
    notifyChange: vi.fn(),
  };
  const pad = { pausiere: vi.fn() };
  const sonne = { spielt: true, setzen: vi.fn() };
  const melde = vi.fn();
  const setEdl = vi.fn();
  const option = { v: { instance, controls, setEdl, cloud: null }, pad, sonne, melde, meshes: () => [], erlaubt: () => true,
    walk: { beenden: vi.fn() }, pano: { leave: vi.fn() }, durch: { leave: vi.fn() } };
  const vorher = kamera.clone();
  return {
    knopf, anhaengen, session, anfordern, unterstuetzt, kamera, parent, view, controls,
    renderer, originalZiel, option, setEdl, mainLoop, originalPlanen, optionen, render, instance, pad, sonne, melde, vorher, projection,
    installieren: () => installiereXr(option as unknown as Parameters<typeof installiereXr>[0]),
    frame: (zeit: number) => {
      renderer.setRenderTarget(xrZiel);
      bild?.(zeit, { getViewerPose: () => ({ transform: { position: { x: 0.001, y: 0.002, z: -0.003 }, orientation: { x: 0, y: 0, z: 0, w: 1 } } }) } as unknown as XRFrame);
    },
    ziel: () => gebunden,
  };
}

describe('XR-Sitzung', () => {
  it('installiert ohne Schalter weder Haken noch Featureabfrage oder Knopf', async () => {
    const u = umgebung('');
    await u.installieren();
    expect(window.__scanviewXr).toBeUndefined();
    expect(u.unterstuetzt).not.toHaveBeenCalled();
    expect(u.anhaengen).not.toHaveBeenCalled();
  });

  it('zeigt bei fehlender Unterstützung keinen Knopf', async () => {
    const u = umgebung();
    u.unterstuetzt.mockResolvedValue(false);
    await u.installieren();
    expect(u.unterstuetzt).toHaveBeenCalledWith('immersive-vr');
    expect(u.anhaengen).not.toHaveBeenCalled();
    expect(window.__scanviewXr!.status().aktiv).toBe(false);
  });

  it('meldet Ablehnung ohne die Kamera anzufassen und erlaubt Wiederholung', async () => {
    const u = umgebung();
    u.anfordern.mockRejectedValue(new Error('Abgelehnt'));
    await u.installieren();
    u.knopf.dispatchEvent(new Event('click'));
    await vi.waitFor(() => expect(u.melde).toHaveBeenCalledWith('VR nicht verfügbar: Abgelehnt'));
    expect(u.knopf.disabled).toBe(false);
    expect(u.kamera.position).toEqual(u.vorher.position);
    expect(u.renderer.setAnimationLoop).not.toHaveBeenCalled();
    expect(window.__scanviewXr!.status().aktiv).toBe(false);
  });

  it('bewahrt XR-Projektion und Weltposition in step und stellt die ganze Desktop-Sitzung wieder her', async () => {
    const u = umgebung();
    await u.installieren();
    u.knopf.dispatchEvent(new Event('click'));
    await vi.waitFor(() => expect(window.__scanviewXr!.status().aktiv).toBe(true));
    expect(u.anfordern).toHaveBeenCalledWith('immersive-vr', { optionalFeatures: ['local-floor', 'hand-tracking'] });
    expect(u.kamera.parent?.name).toBe('scanview-xr-rig');
    expect(u.optionen).toEqual({ enableEDL: false, enableInpainting: false, enablePointCloudOcclusion: false });
    expect(u.view.controls).toBeNull();
    u.frame(10);
    expect(u.render).toHaveBeenCalledTimes(1);
    expect(u.view.camera.projectionMatrix).toEqual(u.projection);
    expect(u.view.camera.position.distanceTo(u.kamera.getWorldPosition(new Vector3()))).toBeLessThan(1e-9);
    expect(u.view.camera.matrixAutoUpdate).toBe(true);
    u.frame(20);
    expect(window.__scanviewXr!.status()).toEqual({ aktiv: true, frames: 2, letzteFrameMs: 10, renderZielOk: true });
    await window.__scanviewXr!.ende();
    expect(u.ziel()).toBeNull();
    expect(u.renderer.setRenderTarget).toBe(u.originalZiel);
    expect(u.mainLoop.scheduleUpdate).toBe(u.originalPlanen);
    expect(u.view.camera).toBe(u.kamera);
    expect(u.kamera.parent).toBe(u.parent);
    expect(u.kamera.position).toEqual(u.vorher.position);
    expect(u.kamera.quaternion.toArray()).toEqual(u.vorher.quaternion.toArray());
    expect(u.kamera.fov).toBe(u.vorher.fov);
    expect(u.kamera.near).toBe(u.vorher.near);
    expect(u.kamera.far).toBe(u.vorher.far);
    expect(u.kamera.projectionMatrix).toEqual(u.vorher.projectionMatrix);
    expect(u.view.controls).toBe(u.controls);
    expect(u.controls.enabled).toBe(true);
    expect(u.mainLoop.automaticCameraPlaneComputation).toBe(true);
    expect(u.renderer.xr.enabled).toBe(false);
    expect(u.renderer.xr.cameraAutoUpdate).toBe(true);
    expect(u.renderer.setAnimationLoop).toHaveBeenLastCalledWith(null);
    expect(u.renderer.xr.setReferenceSpaceType).toHaveBeenLastCalledWith('local-floor');
    expect(u.pad.pausiere).toHaveBeenLastCalledWith(false);
    expect(u.sonne.setzen).toHaveBeenLastCalledWith({ spielt: true });
    expect(u.optionen).toEqual({ enableEDL: true, enableInpainting: true, enablePointCloudOcclusion: true });
    expect(u.instance.notifyChange).toHaveBeenCalledWith(u.kamera);
    expect(u.renderer.pixel).toBe(2);
    expect(u.instance.engine.onWindowResize).toHaveBeenLastCalledWith(1280, 720);
    expect(u.option.v.setEdl).toBe(u.setEdl);
    expect(u.melde).not.toHaveBeenCalled();
  });

  it('merkt die Tiefenschattierung während der Sitzung nur vor und wendet sie beim Ende an', async () => {
    const u = umgebung();
    await u.installieren();
    u.knopf.dispatchEvent(new Event('click'));
    await vi.waitFor(() => expect(window.__scanviewXr!.status().aktiv).toBe(true));
    u.option.v.setEdl(false);
    u.option.v.setEdl(true);
    u.option.v.setEdl(false);
    expect(u.optionen.enableEDL).toBe(false);
    expect(u.setEdl).not.toHaveBeenCalled();
    await window.__scanviewXr!.ende();
    expect(u.optionen.enableEDL).toBe(false);
    expect(u.option.v.setEdl).toBe(u.setEdl);
  });

  it('baut auch nach fehlgeschlagenem setSession vollständig zurück', async () => {
    const u = umgebung();
    u.renderer.xr.setSession.mockRejectedValue(new Error('Referenzraum fehlt'));
    await u.installieren();
    u.knopf.dispatchEvent(new Event('click'));
    await vi.waitFor(() => expect(u.melde).toHaveBeenCalledWith('VR nicht verfügbar: Referenzraum fehlt'));
    expect(u.session.end).toHaveBeenCalledTimes(1);
    expect(u.renderer.setRenderTarget).toBe(u.originalZiel);
    expect(u.mainLoop.scheduleUpdate).toBe(u.originalPlanen);
    expect(u.kamera.parent).toBe(u.parent);
    expect(u.view.camera).toBe(u.kamera);
    expect(u.controls.enabled).toBe(true);
    expect(u.optionen.enableEDL).toBe(true);
    expect(u.pad.pausiere).toHaveBeenLastCalledWith(false);
    expect(u.sonne.setzen).toHaveBeenLastCalledWith({ spielt: true });
    expect(u.knopf.disabled).toBe(false);
    // Frühes Ende: three hatte noch kein Pixelverhältnis gesichert (null) → Adapter stellt es selbst her.
    expect(u.renderer.pixel).toBe(2);
    expect(u.instance.engine.onWindowResize).toHaveBeenLastCalledWith(1280, 720);
    expect(window.__scanviewXr!.status().aktiv).toBe(false);
  });
});
