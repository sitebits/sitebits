import { Matrix3, Mesh, Raycaster, Vector3 } from 'three';
import type { Ray } from 'three';
import { strahlSchnitte } from './meshStrahl';
import { punktStrahl } from './punktStrahl';
import type { Viewer } from './viewer';
import { waagerecht } from './xrBewegung';

/** Ungemessene Komfort-Reichweite; kein fernes Springen durch die ganze Szene. */
export const TELEPORT_WEITE_M = 20;
export interface XrPickUmgebung {
  v: Viewer;
  meshes(): readonly Mesh[];
  erlaubt(p: Vector3): boolean;
}

/** CPU-Picks, ohne Bildschirm-/GPU-Pick. Generator portioniert den Punkt-Rasterbau über XR-Frames. */
export function* sucheXrZiel(o: XrPickUmgebung, strahl: Ray, skala = 1): Generator<void, Vector3 | null> {
  const reichweite = TELEPORT_WEITE_M * skala;
  const raycaster = new Raycaster(strahl.origin, strahl.direction, 0.05 * skala, reichweite);
  const meshes = o.meshes();
  meshes.forEach((m) => m.updateWorldMatrix(true, false));
  const schnitte = strahlSchnitte(raycaster, meshes);
  const treffer = schnitte.find((t) => o.erlaubt(t.point));
  let meshZiel: Vector3 | null = null;
  if (treffer?.face && treffer.object instanceof Mesh) {
    // meshStrahl.ts:185: face.normal ist leer. Die originale Dreiecksfläche liefert die Normale.
    const mesh = treffer.object as Mesh;
    const g = mesh.geometry.getAttribute('position');
    const a = new Vector3().fromBufferAttribute(g, treffer.face.a);
    const b = new Vector3().fromBufferAttribute(g, treffer.face.b);
    const c = new Vector3().fromBufferAttribute(g, treffer.face.c);
    const normale = b.sub(a).cross(c.sub(a)).applyMatrix3(new Matrix3().getNormalMatrix(treffer.object.matrixWorld));
    if (waagerecht(normale)) meshZiel = treffer.point;
  }
  // Auch eine steile Mesh-Fläche verdeckt dahinterliegende Wolkenpunkte.
  const weit = treffer?.distance ?? reichweite;
  const wolke = o.v.cloud;
  if (wolke?.visible && wolke.opacity > 0) {
    const punkt = yield* punktStrahl(wolke.object3d, strahl, 0, weit);
    if (punkt?.point && o.erlaubt(punkt.point) && (!treffer || strahl.origin.distanceTo(punkt.point) < weit - 0.02 * skala)) return punkt.point;
  }
  return meshZiel;
}
