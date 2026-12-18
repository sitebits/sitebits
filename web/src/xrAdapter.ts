// Adapter für Giro3D 2.0.4 / three r180; ausschließlich über xr.ts dynamisch geladen.
import { Group, Quaternion, Vector3 } from 'three';
import type { WebGLRenderer, WebGLRenderTarget } from 'three';

/** XR-Y-oben → Welt-Z-oben; Blick entlang lokal -Z behält die horizontale Desktop-Richtung. */
export function erstelleXrRig(position: Vector3, richtung: Vector3): Group {
  const rig = new Group();
  rig.name = 'scanview-xr-rig';
  rig.position.copy(position);
  const gier = Math.hypot(richtung.x, richtung.y) > 1e-10 ? Math.atan2(-richtung.x, richtung.y) : 0;
  rig.quaternion.setFromAxisAngle(new Vector3(0, 0, 1), gier)
    .multiply(new Quaternion().setFromAxisAngle(new Vector3(1, 0, 0), Math.PI / 2));
  rig.updateMatrixWorld(true);
  return rig;
}

/** Die einzige private Giro3D-Schnittstelle; bei Versionswechsel gegen MainLoop.js prüfen. */
export interface XrMainLoop<I> {
  _renderingState: number;
  _needsRedraw: boolean;
  step(instance: I): void;
  scheduleUpdate(instance: I, quelle?: unknown, optionen?: { needsRedraw?: boolean; immediate?: boolean }): void;
}

export function uebernehmeXrSchleife<I>(schleife: XrMainLoop<I>, instance: I, kamera: unknown): {
  frame(zeit: number): boolean;
  ende(): void;
} {
  const schritt = schleife.step;
  const planen = schleife.scheduleUpdate;
  let aktiv = true;
  let letzteZeit: number | null = null;
  // MainLoop.js:79–90: immediate wird bei SCHEDULED verschluckt. Quellen weiter sammeln,
  // aber keine neuen window-rAFs planen. Bereits wartende rAFs rufen this.step auf: neutralisieren.
  schleife.scheduleUpdate = function (inst, quelle, optionen) {
    this._renderingState = 1;
    planen.call(this, inst, quelle, optionen);
  };
  schleife.step = () => undefined;
  return {
    frame(zeit) {
      if (!aktiv || zeit === letzteZeit) return false;
      letzteZeit = zeit;
      schleife.scheduleUpdate(instance, kamera);
      // MainLoop.js:161–242: genau ein Update+Render, auch bei vorherigem SCHEDULED.
      // Nachmeldungen aus step bleiben über scheduleUpdate für den nächsten XR-Frame erhalten.
      schritt.call(schleife, instance);
      return true;
    },
    ende() {
      if (!aktiv) return;
      aktiv = false;
      schleife.step = schritt;
      schleife.scheduleUpdate = planen;
      schleife._renderingState = 0;
    },
  };
}

type ZielRenderer = Pick<WebGLRenderer, 'setRenderTarget' | 'getRenderTarget'> & {
  xr: Pick<WebGLRenderer['xr'], 'isPresenting'>;
};

export function schuetzeXrRenderziel(renderer: ZielRenderer): {
  frame(): void;
  renderZielOk(): boolean;
  ende(): void;
} {
  const setzen = renderer.setRenderTarget;
  let ziel: WebGLRenderTarget | null = null;
  let aktiv = true;
  renderer.setRenderTarget = function (neu, flaeche, mip) {
    // WebXRManager.js:926–927 bindet einmal vor dem Callback; c3DEngine.js:182 setzt null.
    // Explizite Offscreen-Ziele (z. B. Spark) bleiben erlaubt; null kehrt zum XR-Ziel zurück.
    setzen.call(this, aktiv && this.xr.isPresenting && neu === null ? ziel : neu, flaeche, mip);
  };
  return {
    frame() { ziel = renderer.getRenderTarget(); },
    renderZielOk: () => ziel !== null && renderer.getRenderTarget() === ziel,
    ende() { aktiv = false; ziel = null; renderer.setRenderTarget = setzen; },
  };
}
