import { PerspectiveCamera, Vector3 } from 'three';
import type { ArrayCamera, Camera } from 'three';
import type Instance from '@giro3d/giro3d/core/Instance.js';
import type { TilesRenderer } from '3d-tiles-renderer';

/** Konservativer gemeinsamer Sichtkegel auch bei asymmetrischen/gedrehten Augen und Rig-Skala.
 * WebXRManager.js:630–692 setzt parallele Augen voraus und mischt Welt-IPD mit lokalen Clip-Ebenen.
 * Alle 16 Frustum-Ecken in Weltmetern einschließen; unveränderte Augen zeichnen weiterhin stereo.
 */
export function vereinigeXrAugen(kamera: ArrayCamera): void {
  const augen = kamera.cameras ?? [];
  if (!augen?.length) return;
  const mitte = new Vector3();
  for (const auge of augen) mitte.add(new Vector3().setFromMatrixPosition(auge.matrixWorld));
  mitte.divideScalar(augen.length);
  augen[0]!.matrixWorld.decompose(kamera.position, kamera.quaternion, kamera.scale);
  kamera.scale.setScalar(1);
  const invers = kamera.quaternion.clone().invert();
  const punkte: Vector3[] = [];
  let tanX = 0, tanY = 0, vorwaerts = true;
  for (const auge of augen) {
    for (const x of [-1, 1]) for (const y of [-1, 1]) for (const z of [-1, 1]) {
      const lokal = new Vector3(x, y, z).applyMatrix4(auge.projectionMatrixInverse);
      const richtung = lokal.clone().transformDirection(auge.matrixWorld).applyQuaternion(invers);
      if (richtung.z >= -1e-8) vorwaerts = false;
      else {
        tanX = Math.max(tanX, Math.abs(richtung.x / richtung.z));
        tanY = Math.max(tanY, Math.abs(richtung.y / richtung.z));
      }
      punkte.push(lokal.applyMatrix4(auge.matrixWorld).sub(mitte).applyQuaternion(invers));
    }
  }
  let rueck = Math.max(0, ...punkte.map((p) => p.z)) + 0.001;
  // Wie threes zOffset = IPD / (-leftFov + rightFov), aber in einer gemeinsamen
  // Weltbasis: |x| / (rueck-z) <= tanX und analog für y nach rueck auflösen.
  // So bestimmt der Augenwinkel statt IPD/near die Breite. Bei rückwärts weisenden
  // Ecken bleibt die allgemeine, breitere Hülle erhalten; alle Ecken liegen davor.
  if (vorwaerts && tanX > 0 && tanY > 0) {
    for (const p of punkte) rueck = Math.max(rueck, p.z + Math.abs(p.x) / tanX, p.z + Math.abs(p.y) / tanY);
  }
  kamera.position.copy(mitte).add(new Vector3(0, 0, rueck).applyQuaternion(kamera.quaternion));
  let nah = Infinity, fern = 0, links = Infinity, rechts = -Infinity, unten = Infinity, oben = -Infinity;
  for (const p of punkte) {
    const tiefe = rueck - p.z;
    nah = Math.min(nah, tiefe); fern = Math.max(fern, tiefe);
    links = Math.min(links, p.x / tiefe); rechts = Math.max(rechts, p.x / tiefe);
    unten = Math.min(unten, p.y / tiefe); oben = Math.max(oben, p.y / tiefe);
  }
  // Rundungsreserve für UTM-Matrixprodukte, keine sichtbare Änderung der Augenprojektionen.
  const reserve = 1e-6;
  kamera.near = nah * (1 - reserve); kamera.far = fern * (1 + reserve);
  kamera.projectionMatrix.makePerspective((links - reserve) * kamera.near, (rechts + reserve) * kamera.near,
    (oben + reserve) * kamera.near, (unten - reserve) * kamera.near, kamera.near, kamera.far);
  kamera.projectionMatrixInverse.copy(kamera.projectionMatrix).invert();
  kamera.matrixWorld.compose(kamera.position, kamera.quaternion, kamera.scale);
  kamera.matrixWorldInverse.copy(kamera.matrixWorld).invert();
}

export function aktiviereXrDetails(instance: Instance, desktop: Camera, welt: PerspectiveCamera) {
  const view = instance.view;
  const setzen = view.setSize;
  let breite = view.width, hoehe = view.height;
  let augen: PerspectiveCamera[] = [];
  let beendet = false;
  type WolkenSse = { testNodeSSE(view: { camera: Camera }, knoten: unknown, faktor: number): boolean };
  const wolken = new Map<WolkenSse, WolkenSse['testNodeSSE']>();
  let augenLod: { kamera: PerspectiveCamera; faktor: number }[] = [];
  const registriert = new Map<TilesRenderer, { original: TilesRenderer['setResolutionFromRenderer']; desktop: boolean; augen: Set<Camera> }>();
  // MainLoop.js:191 überschreibt sonst in jedem Bild mit der Desktop-Canvasgröße.
  view.setSize = () => setzen.call(view, breite, hoehe);
  return {
    frame(kamera: ArrayCamera): void {
      if (beendet) return;
      augen = kamera.cameras ?? [];
      if (augen.length) {
        breite = Math.max(...augen.map((a) => (a.viewport?.z ?? breite)));
        hoehe = Math.max(...augen.map((a) => (a.viewport?.w ?? hoehe)));
        // PointCloud.js:882 benutzt fov, nicht projectionMatrix. Größte Pixelfokallänge beider Augen.
        const fokus = Math.max(...augen.map((a) => (a.viewport?.w ?? hoehe) * a.projectionMatrix.elements[5]!));
        welt.fov = 2 * Math.atan(hoehe / fokus) * 180 / Math.PI;
      }
      augenLod = augen.map((a) => {
        const kamera = new PerspectiveCamera(); kamera.position.setFromMatrixPosition(a.matrixWorld);
        return { kamera, faktor: (a.viewport?.w ?? hoehe) * a.projectionMatrix.elements[5]! / 2 };
      });
      for (const entity of instance.getEntities()) {
        if ('testNodeSSE' in entity && typeof entity.testNodeSSE === 'function') {
          const wolke = entity as unknown as WolkenSse;
          if (!wolken.has(wolke)) {
            const original = wolke.testNodeSSE;
            // PointCloud.js:1045–1058 liest position als Weltpunkt. Der nähere Augenabstand entscheidet,
            // nicht der Abstand zur versetzten Union-Kamera (besonders bei 1:100 relevant).
            wolke.testNodeSSE = (v, n, f) => augenLod.length
              ? augenLod.some((a) => original.call(wolke, { camera: a.kamera }, n, a.faktor))
              : original.call(wolke, v, n, f);
            wolken.set(wolke, original);
          }
        }
        if (!('tiles' in entity)) continue;
        const tiles = entity.tiles as TilesRenderer;
        if (!registriert.has(tiles)) {
          const original = tiles.setResolutionFromRenderer;
          const hatteDesktop = tiles.hasCamera(desktop);
          tiles.deleteCamera(desktop);
          // Tiles3D.js:326 meldet die Weltkamera mit Canvasgröße nach. Auswahl nur über echte Augen.
          tiles.deleteCamera(welt);
          tiles.setResolutionFromRenderer = (k, r) => k === welt ? false : original.call(tiles, k, r);
          registriert.set(tiles, { original, desktop: hatteDesktop, augen: new Set() });
        }
        const eintrag = registriert.get(tiles)!;
        tiles.deleteCamera(welt); tiles.deleteCamera(desktop);
        for (const alt of eintrag.augen) if (!augen.includes(alt as PerspectiveCamera)) { tiles.deleteCamera(alt); eintrag.augen.delete(alt); }
        for (const auge of augen) {
          if (tiles.setCamera(auge)) eintrag.augen.add(auge);
          tiles.setResolution(auge, auge.viewport?.z ?? breite, auge.viewport?.w ?? hoehe);
        }
      }
    },
    ende(): void {
      if (beendet) return; beendet = true;
      view.setSize = setzen;
      for (const [wolke, original] of wolken) wolke.testNodeSSE = original;
      // Eine Entität kann zwischen dem letzten XR-Bild und end ihre Weltkamera registrieren.
      for (const entity of instance.getEntities()) {
        if (!('tiles' in entity)) continue;
        const tiles = entity.tiles as TilesRenderer;
        if (!registriert.has(tiles) && tiles.hasCamera(welt)) {
          tiles.deleteCamera(welt); tiles.setCamera(desktop);
          tiles.setResolutionFromRenderer(desktop, instance.renderer);
        }
      }
      for (const [tiles, e] of registriert) {
        for (const auge of e.augen) tiles.deleteCamera(auge);
        tiles.deleteCamera(welt);
        tiles.setResolutionFromRenderer = e.original;
        // Während XR neu geladene Tiles3D waren an der temporären Weltkamera registriert.
        if (e.desktop || !tiles.hasCamera(desktop)) tiles.setCamera(desktop);
        tiles.setResolutionFromRenderer(desktop, instance.renderer);
      }
    },
  };
}
