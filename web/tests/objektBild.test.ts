import { expect, it, vi } from 'vitest';
import { BufferAttribute, BufferGeometry, Group, InstancedBufferGeometry, Mesh, MeshBasicMaterial, PerspectiveCamera, Scene } from 'three';
import type { WebGLRenderer } from 'three';
import type Instance from '@giro3d/giro3d/core/Instance.js';
import { beobachteObjektBild } from '../src/objektBild';

function aufbau(instanzen?: number) {
  const callbacks = new Map<string, Set<() => void>>();
  const instance = {
    addEventListener: (k: string, f: () => void) => { if (!callbacks.has(k)) callbacks.set(k, new Set()); callbacks.get(k)!.add(f); },
    removeEventListener: (k: string, f: () => void) => callbacks.get(k)?.delete(f),
  };
  const root = new Group();
  const geo = instanzen === undefined ? new BufferGeometry() : new InstancedBufferGeometry();
  if (geo instanceof InstancedBufferGeometry) geo.instanceCount = instanzen!;
  geo.setAttribute('position', new BufferAttribute(new Float32Array([0, 0, 0, 1, 0, 0, 0, 1, 0]), 3));
  const mesh = new Mesh(geo, new MeshBasicMaterial()); root.add(mesh);
  const alt = vi.fn(); mesh.onAfterRender = alt;
  const melden = vi.fn();
  const abbau = beobachteObjektBild(instance as unknown as Instance, root, melden);
  const frame = (k: string) => callbacks.get(k)?.forEach(f => f());
  return { mesh, root, melden, alt, abbau, frame, zeichnen: () => {
    mesh.onAfterRender({} as WebGLRenderer, new Scene(), new PerspectiveCamera(), geo, mesh.material, new Group());
  } };
}

it('meldet erst nach tatsächlich gezeichnetem Mesh und abgeschlossenem Frame; erhält vorherigen Render-Hook', () => {
  const s = aufbau();
  s.frame('before-render'); s.frame('after-render');
  expect(s.melden).not.toHaveBeenCalled(); // Nur vorhanden/geladen ist kein Bild.
  s.zeichnen(); expect(s.melden).not.toHaveBeenCalled();
  s.frame('after-render'); expect(s.melden).toHaveBeenCalledOnce();
  expect(s.alt).toHaveBeenCalledOnce(); expect(s.mesh.onAfterRender).toBe(s.alt);
  s.frame('before-render'); s.zeichnen(); s.frame('after-render');
  expect(s.melden).toHaveBeenCalledOnce();
});

it.each(['leer', 'transparent', 'index-leer', 'versteckt', 'splat-ohne-instanzen'])('kein echtes Bild: %s', (art) => {
  const s = aufbau(art === 'splat-ohne-instanzen' ? 0 : undefined);
  if (art === 'leer') s.mesh.geometry.setDrawRange(0, 0);
  if (art === 'index-leer') s.mesh.geometry.setIndex([]);
  if (art === 'transparent') s.mesh.material.opacity = 0;
  if (art === 'versteckt') s.root.visible = false;
  s.frame('before-render'); s.zeichnen(); s.frame('after-render');
  expect(s.melden).not.toHaveBeenCalled(); s.abbau();
  expect(s.mesh.onAfterRender).toBe(s.alt);
});

it('Spark zählt erst mit gezeichneten Instanzen', () => {
  const s = aufbau(0); s.frame('before-render'); s.zeichnen(); s.frame('after-render');
  expect(s.melden).not.toHaveBeenCalled();
  (s.mesh.geometry as InstancedBufferGeometry).instanceCount = 50;
  s.zeichnen(); s.frame('after-render'); expect(s.melden).toHaveBeenCalledOnce();
});
