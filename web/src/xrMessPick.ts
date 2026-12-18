import { strahlBoxIntervall } from './tilesMath';
import type { TilesKnoten } from './tilesMath';
import type { KachelMessEbene } from './tilesPick';
import { Box3, Mesh, Raycaster, Vector3 } from 'three';
import type { Object3D, Points, Ray } from 'three';
import { strahlSchnitte } from './meshStrahl';
import type { PointSource } from './pointSources';
import type { XrPickUmgebung } from './xrZiel';

export interface XrMessTreffer { punkt: Vector3; quelle: PointSource }
export interface XrMessQuellen {
  /** Nur Vollstufe/Bestand liefern eine Quelle; Vorschauen blockieren weiter den Strahl. */
  meshQuelle(mesh: Mesh): PointSource | null;
  wolkenQuelle(): PointSource | null;
  messNetze?(): readonly Mesh[];
  kacheln?(): readonly KachelMessEbene[];
}
/** Ungemessener Fangwinkel; echte geladene Punkte, keine Voxelmitten, keine Splats. */
export const MESS_FANG_WINKEL = 0.003;
const PORTION = 2048;
// Geteilte Blatt-Caches gehören den bestehenden Ebenen. Höchstens sechs neue Abrufe zugleich.
const fehlerBis = new WeakMap<KachelMessEbene, Map<string, number>>();
const abrufe = new WeakMap<KachelMessEbene, Set<string>>();

/** Der vorhandene CPU-Schnitt wird in Dreiecksportionen ausgeführt. drawRange wird vor jedem yield
 * exakt restauriert; weder Renderer noch ein anderer Picker sehen eine temporäre Einschränkung. */
export function* sucheXrMesspunkt(o: XrPickUmgebung & XrMessQuellen, ray: Ray): Generator<void, XrMessTreffer | null> {
  const caster = new Raycaster(ray.origin, ray.direction, 0, 100000);
  let vorne = Infinity, ergebnis: XrMessTreffer | null = null;
  const netze = (o.messNetze?.() ?? o.meshes()).map(mesh => ({ mesh, quelle: o.meshQuelle(mesh) }));
  for (const h of o.kacheln?.() ?? []) {
    if (!h.visible || h.opacity <= 0 || h.flaeche === 'aus') continue;
    const laufend = abrufe.get(h) ?? new Set<string>(); abrufe.set(h, laufend);
    const fehler = fehlerBis.get(h) ?? new Map<string, number>(); fehlerBis.set(h, fehler);
    const stapel: TilesKnoten[] = [h.tileset.wurzel];
    while (stapel.length) {
      const knoten = stapel.pop()!;
      const intervall = strahlBoxIntervall(ray, knoten);
      yield;
      if (!intervall) continue;
      if (knoten.kinder.length) { for (const kind of knoten.kinder) stapel.push(kind); continue; }
      if (!knoten.uri) continue;
      const uri = knoten.uri, geo = h.blaetter.vorhanden(uri);
      if (geo) for (const mesh of geo.meshes) netze.push({ mesh, quelle: { source: 'mesh', layerId: h.id } });
      else {
        // Fehlendes Blatt blockiert konservativ schon an seiner Hülle, nie auf der Vorschau messen.
        vorne = Math.min(vorne, Math.max(0, intervall[0]));
        if (laufend.size < 6 && !laufend.has(uri) && (fehler.get(uri) ?? 0) <= performance.now()) {
          laufend.add(uri);
          void h.blaetter.hole(h.blattUrl(knoten), uri, knoten).catch(() => {
            if (fehler.size >= 64) fehler.clear();
            fehler.set(uri, performance.now() + 5000);
          }).finally(() => laufend.delete(uri));
        }
      }
      yield;
    }
  }
  for (const { mesh, quelle } of netze) {
    mesh.updateWorldMatrix(true, false);
    const g = mesh.geometry, alt = { ...g.drawRange };
    const ende = Math.min(g.index?.count ?? g.getAttribute('position').count, alt.start + alt.count);
    for (let start = alt.start; start < ende; start += PORTION * 3) {
      try {
        g.setDrawRange(start, Math.min(PORTION * 3, ende - start));
        const hit = strahlSchnitte(caster, [mesh]).find(t => o.erlaubt(t.point));
        if (hit && hit.distance < vorne) {
          vorne = hit.distance;
          ergebnis = quelle ? { punkt: hit.point, quelle } : null;
        }
      } finally { g.setDrawRange(alt.start, alt.count); }
      yield;
    }
  }
  const cloud = o.v.cloud, quelle = o.wolkenQuelle();
  if (!cloud?.visible || cloud.opacity <= 0 || !quelle) return ergebnis;
  // Iterativer Baumgang, ebenfalls portioniert; nur sichtbare Geometrie und erlaubte Punkte.
  const stapel: Object3D[] = [cloud.object3d];
  let zaehler = 0;
  const box = new Box3(), mitte = new Vector3(), halb = new Vector3(), punkt = new Vector3();
  const meshTiefe = vorne;
  while (stapel.length) {
    const objekt = stapel.pop()!;
    if (!objekt.visible) continue;
    for (const kind of objekt.children) stapel.push(kind);
    if (++zaehler % PORTION === 0) yield;
    if (!(objekt as Points).isPoints) continue;
    const points = objekt as Points, pos = points.geometry.getAttribute('position');
    if (!pos) continue;
    points.updateWorldMatrix(true, false);
    // Geladene Knoten liefern lokale Hüllen. Der am fernsten Ende maximale
    // Fangradius erweitert die Welthülle konservativ (auch bei rotierten Knoten).
    if (!points.geometry.boundingBox) points.geometry.computeBoundingBox();
    box.copy(points.geometry.boundingBox!).applyMatrix4(points.matrixWorld);
    box.getCenter(mitte).sub(ray.origin); box.getSize(halb).multiplyScalar(0.5);
    const tiefeMax = mitte.dot(ray.direction) + Math.abs(ray.direction.x) * halb.x
      + Math.abs(ray.direction.y) * halb.y + Math.abs(ray.direction.z) * halb.z;
    if (tiefeMax <= 0 || !ray.intersectsBox(box.expandByScalar(tiefeMax * MESS_FANG_WINKEL))) continue;
    // Tiefe direkt im lokalen Knoten berechnen; Welttransformation nur für
    // Punkte vor dem bisherigen Treffer. Object3D-Matrizen sind affin.
    const e = points.matrixWorld.elements, d = ray.direction;
    const tx = d.x * e[0]! + d.y * e[1]! + d.z * e[2]!;
    const ty = d.x * e[4]! + d.y * e[5]! + d.z * e[6]!;
    const tz = d.x * e[8]! + d.y * e[9]! + d.z * e[10]!;
    const t0 = (e[12]! - ray.origin.x) * d.x + (e[13]! - ray.origin.y) * d.y + (e[14]! - ray.origin.z) * d.z;
    for (let i = 0; i < pos.count; i++) {
      const x = pos.getX(i), y = pos.getY(i), z = pos.getZ(i);
      const tiefe = x * tx + y * ty + z * tz + t0;
      if (tiefe > 0 && tiefe < vorne && tiefe < meshTiefe - tiefe * MESS_FANG_WINKEL) {
        punkt.set(x, y, z).applyMatrix4(points.matrixWorld);
        if (ray.distanceSqToPoint(punkt) <= (tiefe * MESS_FANG_WINKEL) ** 2 && o.erlaubt(punkt)) {
          vorne = tiefe;
          if (ergebnis?.quelle === quelle) ergebnis.punkt.copy(punkt);
          else ergebnis = { punkt: punkt.clone(), quelle };
        }
      }
      if ((i + 1) % PORTION === 0) yield;
    }
    yield;
  }
  return ergebnis;
}
