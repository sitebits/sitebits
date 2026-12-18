import { Vector3 } from 'three';
import type { Group, Quaternion } from 'three';

/** Ungemessene Startwerte: 1:100, 80 cm Tischhöhe und 80 cm vor der Person. */
export const TISCH_MASSSTAB = 100;
export const TISCH_HOEHE_M = 0.8;
export const TISCH_ABSTAND_M = 0.8;

export function springeZuStation(rig: Group, kopf: Vector3, position: readonly number[]): void {
  rig.position.fromArray(position).sub(kopf.clone().multiply(rig.scale).applyQuaternion(rig.quaternion));
  rig.updateMatrixWorld(true);
}

export function erstelleXrMassstab(rig: Group) {
  let vorher: { position: Vector3; drehung: Quaternion; skala: Vector3 } | null = null;
  return {
    get tisch() { return vorher !== null; },
    station(kopf: Vector3, position: readonly number[]): void {
      vorher = null;
      rig.scale.setScalar(1);
      springeZuStation(rig, kopf, position);
    },
    wechseln(kopf: Vector3, blick: Vector3, mitte: Vector3, augenhoehe: number): void {
      if (vorher) {
        rig.position.copy(vorher.position); rig.quaternion.copy(vorher.drehung); rig.scale.copy(vorher.skala);
        vorher = null;
      } else {
        vorher = { position: rig.position.clone(), drehung: rig.quaternion.clone(), skala: rig.scale.clone() };
        const vor = blick.clone().applyQuaternion(rig.quaternion); vor.z = 0;
        if (vor.lengthSq() < 1e-8) vor.set(0, 1, 0);
        vor.normalize().multiplyScalar(TISCH_ABSTAND_M * TISCH_MASSSTAB);
        const kopfZiel = mitte.clone().sub(vor).add(new Vector3(0, 0, (augenhoehe - TISCH_HOEHE_M) * TISCH_MASSSTAB));
        rig.scale.setScalar(TISCH_MASSSTAB);
        springeZuStation(rig, kopf, kopfZiel.toArray());
      }
      rig.updateMatrixWorld(true);
    },
    zurueck(): void {
      if (!vorher) return;
      rig.position.copy(vorher.position); rig.quaternion.copy(vorher.drehung); rig.scale.copy(vorher.skala);
      vorher = null; rig.updateMatrixWorld(true);
    },
  };
}
