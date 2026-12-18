import { expect, it } from 'vitest';
import { Vector3 } from 'three';
import { erstelleXrRig } from '../src/xrAdapter';
import { erstelleXrMassstab, springeZuStation, TISCH_MASSSTAB } from '../src/xrMassstab';
import { dreheSchritt, teleportiere } from '../src/xrBewegung';

it('stellt nach Tisch-Teleport/Drehung die vorherige 1:1-Pose exakt wieder her', () => {
  const rig = erstelleXrRig(new Vector3(370000.123456, 5800000.654321, 42), new Vector3(1, 2, 0));
  const position = rig.position.clone(), drehung = rig.quaternion.clone(), skala = rig.scale.clone();
  const kopf = new Vector3(0.23, 0.1, -0.07), mitte = position.clone().add(new Vector3(1, 3, -1));
  const m = erstelleXrMassstab(rig);
  m.wechseln(kopf, new Vector3(0, 0, -1), mitte, 1.65);
  expect(m.tisch).toBe(true);
  const auge = kopf.clone().applyMatrix4(rig.matrixWorld);
  expect(auge.z - mitte.z).toBeCloseTo(85, 8);
  expect(Math.hypot(auge.x - mitte.x, auge.y - mitte.y)).toBeCloseTo(80, 8);
  const ziel = mitte.clone().add(new Vector3(1.1, 2.2, 3.3));
  teleportiere(rig, kopf, ziel, 1.65);
  const neu = kopf.clone().applyMatrix4(rig.matrixWorld);
  expect(neu.distanceTo(ziel.clone().add(new Vector3(0, 0, 165)))).toBeLessThan(1e-8);
  dreheSchritt(rig, kopf, 30);
  expect(kopf.clone().applyMatrix4(rig.matrixWorld).distanceTo(neu)).toBeLessThan(1e-8);
  m.wechseln(kopf, new Vector3(0, 0, -1), mitte, 1.65);
  expect(m.tisch).toBe(false); expect(rig.position).toEqual(position);
  expect(rig.quaternion.toArray()).toEqual(drehung.toArray()); expect(rig.scale).toEqual(skala);
});

it.each([1, TISCH_MASSSTAB])('Stationssprung setzt die Kopfhöhe ohne Augenhöhenzuschlag, Skala %s', (skala) => {
  const rig = erstelleXrRig(new Vector3(7, 8, 9), new Vector3(1, 2, 0));
  rig.scale.setScalar(skala);
  const kopf = new Vector3(0.25, 0.08, -0.13), station = [370000.123456, 5800000.654321, 43.21];
  const drehung = rig.quaternion.clone();
  springeZuStation(rig, kopf, station);
  expect(kopf.clone().applyMatrix4(rig.matrixWorld).distanceTo(new Vector3(...station))).toBeLessThan(1e-8);
  expect(rig.quaternion.toArray()).toEqual(drehung.toArray()); expect(rig.scale.x).toBe(skala);
});
