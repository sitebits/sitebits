import { describe, expect, it, vi } from 'vitest';
import { PlaneGeometry, BufferAttribute, Group, LineSegments, Matrix4, Mesh, MeshBasicMaterial, MeshLambertMaterial, MeshNormalMaterial, MeshStandardMaterial, Plane,
  Raycaster, Texture, Vector3 } from 'three';
import type { Material } from 'three';
import { DRAHT_DECKKRAFT, GRAU } from '../src/meshMath';
import { KachelMaterialien } from '../src/kachelMaterial';
import { schattenUniform } from '../src/sonneSchatten';

const kachel = (o: { normalen?: boolean; map?: Texture; opacity?: number } = {}): { szene: Group; mesh: Mesh; original: MeshStandardMaterial } => {
  const g = new PlaneGeometry(1, 1);
  if (!o.normalen) g.deleteAttribute('normal');
  const original = new MeshStandardMaterial({ map: o.map ?? null, opacity: o.opacity ?? 1, transparent: (o.opacity ?? 1) < 1 });
  const mesh = new Mesh(g, original); const szene = new Group(); szene.add(mesh);
  return { szene, mesh, original };
};
const zustand = { planes: null as Plane[] | null, opacity: 1 };
const neu = (): KachelMaterialien => { zustand.planes = null; zustand.opacity = 1; return new KachelMaterialien(() => zustand); };

describe('KachelMaterialien', () => {
  it('ersetzt PBR-Material durch unbeleuchtetes Basic-Material mit Textur und Seite des Originals', () => {
    const map = new Texture(); const { szene, mesh, original } = kachel({ map }); original.side = 2;
    neu().uebernehmen(szene);
    const m = mesh.material as MeshBasicMaterial;
    expect(m).toBeInstanceOf(MeshBasicMaterial); expect(m.map).toBe(map); expect(m.side).toBe(2);
    expect(mesh.castShadow).toBe(false);
  });
  it('Schnittebenen und Deckkraft des Entity gelten auch für die Ersatzmaterialien', () => {
    const { szene, mesh } = kachel(); const k = neu();
    zustand.planes = [new Plane(new Vector3(0, 0, 1), 0)]; zustand.opacity = 0.5;
    k.uebernehmen(szene);
    const m = mesh.material as MeshBasicMaterial;
    expect(m.clippingPlanes).toBe(zustand.planes); expect(m.opacity).toBe(0.5); expect(m.transparent).toBe(true);
    zustand.planes = []; zustand.opacity = 1; k.auffrischen(szene);
    expect(m.clippingPlanes).toEqual([]); expect(m.opacity).toBe(1); expect(m.transparent).toBe(false);
  });
  it('Ausgangsdeckkraft des Originals bleibt erhalten (Giro3D-Regel)', () => {
    const { szene, mesh } = kachel({ opacity: 0.4 }); const k = neu(); zustand.opacity = 0.5;
    k.uebernehmen(szene);
    expect((mesh.material as MeshBasicMaterial).opacity).toBeCloseTo(0.2, 12);
  });
  it('Sonne: beleuchtetes Material (flach ohne Normalen), wirft und empfängt Schatten; aus → wieder Basic', () => {
    const { szene, mesh } = kachel(); const k = neu(); const s = schattenUniform(() => new Matrix4());
    k.uebernehmen(szene); const basis = mesh.material;
    k.setSonne(s, [szene]);
    const l = mesh.material as MeshLambertMaterial;
    expect(l).toBeInstanceOf(MeshLambertMaterial); expect(l.flatShading).toBe(true);
    expect(mesh.castShadow && mesh.receiveShadow).toBe(true); expect(k.mitSonne).toBe(true);
    expect(typeof l.onBeforeCompile).toBe('function'); expect(l.customProgramCacheKey()).toBe('scanview-sonne-schatten');
    const ld = vi.spyOn(l, 'dispose');
    k.setSonne(null, [szene]);
    // Zurück zum Original: dieselbe Basic-Instanz, die beleuchtete Variante ist freigegeben.
    expect(mesh.material).toBe(basis); expect(mesh.castShadow).toBe(false); expect(ld).toHaveBeenCalled();
    k.setSonne(s, [szene]); expect(mesh.material).toBeInstanceOf(MeshLambertMaterial); expect(mesh.material).not.toBe(l);
  });
  it('Mit Normalen schattiert die Sonne glatt', () => {
    const { szene, mesh } = kachel({ normalen: true }); const k = neu();
    k.setSonne(schattenUniform(() => new Matrix4()), []); k.uebernehmen(szene);
    expect((mesh.material as MeshLambertMaterial).flatShading).toBe(false);
    expect(mesh.geometry.getAttribute('normal')).toBeInstanceOf(BufferAttribute);
  });
  it('verwerfen gibt Originale und Ersatzmaterialien frei, die Textur gehört dem Renderer', () => {
    const map = new Texture(); const tex = vi.spyOn(map, 'dispose');
    const { szene, mesh, original } = kachel({ map }); const k = neu();
    const od = vi.spyOn(original, 'dispose'); k.uebernehmen(szene);
    const basis = mesh.material as MeshBasicMaterial; const bd = vi.spyOn(basis, 'dispose');
    k.verwerfen(szene);
    expect(od).toHaveBeenCalled(); expect(bd).toHaveBeenCalled(); expect(tex).not.toHaveBeenCalled();
  });
});

const linieVon = (m: Mesh): LineSegments | undefined => m.children.find((c): c is LineSegments => c instanceof LineSegments);
const mat = (m: Mesh): Material => m.material as Material;

describe('KachelMaterialien — Darstellung wie bei Mesh-Ebenen', () => {
  it('Fläche Grau/Normalen/Aus und zurück auf Textur: dasselbe Original-Ersatzmaterial, übrige Varianten freigegeben', () => {
    const map = new Texture(); const { szene, mesh, original } = kachel({ map }); const k = neu();
    k.uebernehmen(szene); const basis = mat(mesh);
    k.setDarstellung({ flaeche: 'grau' }, [szene]);
    const grau = mesh.material as MeshLambertMaterial;
    expect(grau).toBeInstanceOf(MeshLambertMaterial); expect(grau.color.getHex()).toBe(GRAU); expect(grau.map).toBeNull();
    expect(grau.flatShading).toBe(true); // Kachel ohne Normalen: flach im Shader, keine nachgerechneten Normalen
    expect(mesh.geometry.getAttribute('normal')).toBeUndefined();
    expect(grau.userData.kachelOriginal).toBe(original);
    k.setDarstellung({ flaeche: 'normalen' }, [szene]);
    expect(mesh.material).toBeInstanceOf(MeshNormalMaterial); expect(mat(mesh).userData.kachelOriginal).toBe(original);
    k.setDarstellung({ flaeche: 'grau' }, [szene]); expect(mesh.material).toBe(grau); // zwischen Varianten wiederverwendet
    const gd = vi.spyOn(grau, 'dispose');
    // „Aus“ zeigt das Original ausgeblendet; dabei werden die abgeleiteten Varianten frei.
    k.setDarstellung({ flaeche: 'aus' }, [szene]);
    expect(mesh.material).toBe(basis); expect(basis.visible).toBe(false); expect(gd).toHaveBeenCalledTimes(1);
    k.setDarstellung({ flaeche: 'textur' }, [szene]);
    expect(mesh.material).toBe(basis); expect(basis.visible).toBe(true); expect((basis as MeshBasicMaterial).map).toBe(map);
    expect(k.flaeche).toBe('textur');
    k.setDarstellung({ flaeche: 'grau' }, [szene]); expect(mesh.material).not.toBe(grau); // neu angelegt, nicht das entsorgte
  });
  it('Schattierung beleuchtet die Textur (Lambert mit Textur); mit Normalen glatt', () => {
    const map = new Texture(); const { szene, mesh } = kachel({ map, normalen: true }); const k = neu();
    k.uebernehmen(szene); k.setDarstellung({ schattiert: true }, [szene]);
    const l = mesh.material as MeshLambertMaterial;
    expect(l).toBeInstanceOf(MeshLambertMaterial); expect(l.map).toBe(map); expect(l.flatShading).toBe(false); expect(k.schattiert).toBe(true);
  });
  it('Grau unter der Sonne: gepatchter Schatten-Shader; Normalen ohne', () => {
    const { szene, mesh } = kachel(); const k = neu(); k.uebernehmen(szene);
    k.setSonne(schattenUniform(() => new Matrix4()), [szene]); k.setDarstellung({ flaeche: 'grau' }, [szene]);
    expect((mesh.material as MeshLambertMaterial).customProgramCacheKey()).toBe('scanview-sonne-schatten');
    k.setDarstellung({ flaeche: 'normalen' }, [szene]);
    expect(mesh.material).toBeInstanceOf(MeshNormalMaterial); expect(mat(mesh).customProgramCacheKey()).not.toBe('scanview-sonne-schatten');
  });
  it('Drahtgitter: Linien teilen die Positionen, 24 Byte je Dreieck, nie raycastbar; aus → frei, Positionen bleiben', () => {
    const { szene, mesh } = kachel(); const k = neu(); k.uebernehmen(szene); k.sichtbarkeit(szene, true);
    k.setDarstellung({ draht: true }, [szene]);
    const linie = linieVon(mesh)!;
    expect(linie).toBeInstanceOf(LineSegments); expect(linie.material).toBe(k.drahtMaterial);
    expect(linie.geometry.getAttribute('position')).toBe(mesh.geometry.getAttribute('position'));
    const dreiecke = mesh.geometry.index!.count / 3;
    expect(linie.geometry.index!.count).toBe(dreiecke * 6); expect(k.drahtBytes).toBe(dreiecke * 24);
    expect(mat(mesh).polygonOffset).toBe(true);
    szene.updateMatrixWorld(true);
    const ray = new Raycaster(new Vector3(0.1, 0.1, 1), new Vector3(0, 0, -1));
    const treffer = ray.intersectObject(szene, true);
    expect(treffer.length).toBeGreaterThan(0); expect(treffer.every((t) => t.object === mesh)).toBe(true);
    const ld = vi.spyOn(linie.geometry, 'dispose'); const pos = mesh.geometry.getAttribute('position');
    k.setDarstellung({ draht: false }, [szene]);
    expect(linieVon(mesh)).toBeUndefined(); expect(ld).toHaveBeenCalled(); expect(k.drahtBytes).toBe(0);
    expect(linie.geometry.getAttribute('position')).toBeUndefined(); expect(mesh.geometry.getAttribute('position')).toBe(pos);
    expect(mat(mesh).polygonOffset).toBe(false);
  });
  it('später geladene Kachel übernimmt die Fläche beim Laden, das Drahtgitter erst beim Sichtbarwerden', () => {
    const k = neu(); const a = kachel();
    k.uebernehmen(a.szene); k.sichtbarkeit(a.szene, true); k.setDarstellung({ flaeche: 'normalen', draht: true }, [a.szene]);
    const b = kachel(); k.uebernehmen(b.szene);
    const jeKachel = (a.mesh.geometry.index!.count / 3) * 24;
    expect(b.mesh.material).toBeInstanceOf(MeshNormalMaterial); expect(linieVon(b.mesh)).toBeUndefined();
    expect(k.drahtBytes).toBe(jeKachel);
    k.sichtbarkeit(b.szene, true);
    expect(linieVon(b.mesh)).toBeInstanceOf(LineSegments); expect(k.drahtBytes).toBe(2 * jeKachel);
  });
  it('Drahtgitter nur für gezeigte Kacheln: LRU-Kacheln ohne Linien, Ausblenden gibt frei, Einblenden baut neu', () => {
    const k = neu(); const gezeigt = kachel(); const nurLru = kachel();
    k.uebernehmen(gezeigt.szene); k.uebernehmen(nurLru.szene); k.sichtbarkeit(gezeigt.szene, true);
    const jeKachel = (gezeigt.mesh.geometry.index!.count / 3) * 24;
    k.setDarstellung({ draht: true }, [gezeigt.szene, nurLru.szene]);
    expect(linieVon(gezeigt.mesh)).toBeInstanceOf(LineSegments); expect(linieVon(nurLru.mesh)).toBeUndefined();
    expect(k.drahtBytes).toBe(jeKachel);
    // Sonne und Flächenwechsel weisen alle gehaltenen Kacheln neu zu, bauen aber keine Linien für ungezeigte.
    k.setSonne(schattenUniform(() => new Matrix4()), [gezeigt.szene, nurLru.szene]);
    k.setDarstellung({ flaeche: 'grau' }, [gezeigt.szene, nurLru.szene]);
    expect(linieVon(nurLru.mesh)).toBeUndefined(); expect(k.drahtBytes).toBe(jeKachel);
    const linie = linieVon(gezeigt.mesh)!; const ld = vi.spyOn(linie.geometry, 'dispose');
    k.sichtbarkeit(gezeigt.szene, false);
    expect(linieVon(gezeigt.mesh)).toBeUndefined(); expect(ld).toHaveBeenCalled(); expect(k.drahtBytes).toBe(0);
    expect(gezeigt.mesh.geometry.getAttribute('position')).toBeDefined();
    k.sichtbarkeit(gezeigt.szene, true);
    expect(linieVon(gezeigt.mesh)).toBeInstanceOf(LineSegments); expect(k.drahtBytes).toBe(jeKachel);
    // Ohne Drahtgitter merkt sie sich nur, was gezeigt wird; Einschalten baut dann genau dafür.
    k.setDarstellung({ draht: false }, [gezeigt.szene, nurLru.szene]); expect(k.drahtBytes).toBe(0);
    k.sichtbarkeit(nurLru.szene, true); expect(linieVon(nurLru.mesh)).toBeUndefined();
    k.setDarstellung({ draht: true }, [gezeigt.szene, nurLru.szene]); expect(k.drahtBytes).toBe(2 * jeKachel);
    // Entsorgte Kachel vergisst ihre Sichtbarkeit (der Renderer meldet vorher „unsichtbar“, hier ohne).
    k.verwerfen(nurLru.szene); expect(k.drahtBytes).toBe(jeKachel);
    k.uebernehmen(nurLru.szene); expect(linieVon(nurLru.mesh)).toBeUndefined();
  });
  it('Linienmaterial folgt Deckkraft und Schnittebenen; Sonne lässt die Linien schattenfrei', () => {
    const { szene, mesh } = kachel(); const k = neu(); k.uebernehmen(szene); k.sichtbarkeit(szene, true); k.setDarstellung({ draht: true }, [szene]);
    zustand.opacity = 0.5; zustand.planes = [new Plane(new Vector3(0, 0, 1), 0)]; k.auffrischen(szene);
    expect(k.drahtMaterial.opacity).toBeCloseTo(DRAHT_DECKKRAFT * 0.5, 12); expect(k.drahtMaterial.clippingPlanes).toBe(zustand.planes);
    expect(k.drahtMaterial.userData.originalOpacity).toBe(DRAHT_DECKKRAFT); // Giro3D rechnet Deckkraft × originalOpacity
    linieVon(mesh)!.castShadow = true; // wie Tiles3D.updateObject beim Umschalten der Sonne
    k.setSonne(schattenUniform(() => new Matrix4()), [szene]);
    expect(mesh.castShadow).toBe(true); expect(linieVon(mesh)!.castShadow).toBe(false);
  });
  it('verwerfen gibt Varianten und Drahtgitter frei; dispose das gemeinsame Linienmaterial', () => {
    const { szene, mesh } = kachel(); const k = neu(); k.uebernehmen(szene); k.sichtbarkeit(szene, true);
    k.setDarstellung({ flaeche: 'grau' }, [szene]); const grau = mat(mesh); const gd = vi.spyOn(grau, 'dispose');
    k.setDarstellung({ flaeche: 'normalen', draht: true }, [szene]); const nd = vi.spyOn(mat(mesh), 'dispose');
    const linie = linieVon(mesh)!; const ld = vi.spyOn(linie.geometry, 'dispose');
    k.verwerfen(szene);
    expect(gd).toHaveBeenCalled(); expect(nd).toHaveBeenCalled(); expect(ld).toHaveBeenCalled();
    expect(linieVon(mesh)).toBeUndefined(); expect(k.drahtBytes).toBe(0);
    const md = vi.spyOn(k.drahtMaterial, 'dispose'); k.dispose(); expect(md).toHaveBeenCalled();
  });
});
