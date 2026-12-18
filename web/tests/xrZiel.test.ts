import { expect, it } from 'vitest';
import { BufferGeometry, Float32BufferAttribute, Mesh, MeshBasicMaterial, PlaneGeometry, Points, Ray, Vector3 } from 'three';
import { sucheXrZiel } from '../src/xrZiel';
import type { XrPickUmgebung } from '../src/xrZiel';

function fertig(o: XrPickUmgebung, ray: Ray) {
  const suche = sucheXrZiel(o, ray);
  let schritt = suche.next();
  while (!schritt.done) schritt = suche.next();
  return schritt.value;
}

it.each([1, 100])('Punkt-Zielsuche begrenzt die Reichweite in scheinbaren Metern, Skala %s (Fund 3)', (skala) => {
  const g = new BufferGeometry();
  g.setAttribute('position', new Float32BufferAttribute([0, 0, 0], 3));
  const punkte = new Points(g); punkte.position.copy(ursprung);
  const o = { v: { cloud: { visible: true, opacity: 1, object3d: punkte } }, meshes: () => [], erlaubt: () => true } as unknown as XrPickUmgebung;
  for (const abstand of [0.8, 21]) {
    const r = new Ray(ursprung.clone().add(new Vector3(0, 0, abstand * skala)), new Vector3(0, 0, -1));
    const suche = sucheXrZiel(o, r, skala);
    let schritt = suche.next(); while (!schritt.done) schritt = suche.next();
    if (abstand < 20) expect(schritt.value?.distanceTo(ursprung)).toBeLessThan(1e-8);
    else expect(schritt.value).toBeNull();
  }
  g.dispose();
});
const ursprung = new Vector3(370000.123456, 5800000.654321, 40);
const ray = new Ray(ursprung.clone().add(new Vector3(0.123, 0.234, 2)), new Vector3(0, 0, -1));
it('nutzt echte Mesh-CPU-Strahlen und Dreiecksnormalen in Weltkoordinaten', () => {
  const mesh = new Mesh(new PlaneGeometry(4, 4), new MeshBasicMaterial({ side: 2 }));
  mesh.position.copy(ursprung);
  const o = { v: { cloud: null }, meshes: () => [mesh], erlaubt: () => true } as unknown as XrPickUmgebung;
  expect(fertig(o, ray)?.distanceTo(ursprung.clone().add(new Vector3(0.123, 0.234, 0)))).toBeLessThan(1e-9);
  mesh.rotation.x = Math.PI / 3;
  expect(fertig(o, ray)).toBeNull();
  mesh.rotation.x = 0;
  expect(fertig({ ...o, erlaubt: () => false }, ray)).toBeNull();
  expect(fertig(o, new Ray(ray.origin, new Vector3(0, 0, 1)))).toBeNull();
});
it('nutzt die geladene Punktwolke ohne Normale, ignoriert ausgeblendete Wolken', () => {
  const g = new BufferGeometry();
  g.setAttribute('position', new Float32BufferAttribute([0, 0, 0, 0.1, 0, 0, 0, 0.1, 0, 0.1, 0.1, 0], 3));
  const punkte = new Points(g); punkte.position.copy(ursprung);
  const cloud = { visible: true, opacity: 1, object3d: punkte };
  const o = { v: { cloud }, meshes: () => [], erlaubt: () => true } as unknown as XrPickUmgebung;
  const r = new Ray(ursprung.clone().add(new Vector3(0.05, 0.05, 2)), new Vector3(0, 0, -1));
  expect(fertig(o, r)?.z).toBeCloseTo(40, 8);
  cloud.visible = false;
  expect(fertig(o, r)).toBeNull();
});
