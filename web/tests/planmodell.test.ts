// Planmodell (provenance.kind 'design', ADR 0019): Vertrag, Kennzeichnung im Ebenen-Panel, Ausschluss von Messen/Fang.
import { describe, expect, it, vi } from 'vitest';
import { DoubleSide, Mesh, MeshBasicMaterial, PerspectiveCamera, PlaneGeometry } from 'three';
import { CompositePickSource } from '../src/compositePick';
import { createLayerRegistry } from '../src/layers';
import { istPlanmodell, ManifestError, parseManifest } from '../src/manifest';
import type { MeshLayerHandle } from '../src/meshLayer';
import { materialDeckkraft, quellAlpha } from '../src/meshMath';
import { MeshPickSource } from '../src/meshPick';
import { measurementNotes } from '../src/pointSources';
import type { PickSource, RayPickResult } from '../src/rayPick';
import plan from './fixtures/manifest-v2-planmodell.json';

const mitEbene = (ersatz: Record<string, unknown>, index = 2): unknown =>
  ({ ...plan, layers: plan.layers.map((l, i) => (i === index ? { ...l, ...ersatz } : l)) });
const designProv = { kind: 'design', interpolated: false, scaleVerified: false, scaleSource: 'ifc' };

describe('Vertrag: provenance.kind design', () => {
  it('Paket mit Scan-Mesh und Planmodell lädt; nur das Planmodell ist eins, mit erklärtem Rahmen', () => {
    const p = parseManifest(plan);
    expect(p.meshes.map((m) => [m.id, istPlanmodell(m)])).toEqual([['scan-mesh', false], ['entwurf', true]]);
    const entwurf = p.meshes[1]!;
    expect(entwurf.provenance.kind).toBe('design');
    expect(entwurf.frameCheck).toEqual({ declared: true, reason: 'Planrahmen EPSG:25833 aus dem Modell übernommen' });
    // Der Deckungsbeleg einer gemessenen Mesh-Ebene erreicht das Innenmodell weiterhin nicht.
    expect(p.meshes[0]!.frameCheck).toBeUndefined();
  });
  it('Planmodell ohne frameCheck (oder null) ist zulässig', () => {
    expect(parseManifest(mitEbene({ frameCheck: undefined })).meshes[1]!.frameCheck).toBeUndefined();
    expect(parseManifest(mitEbene({ frameCheck: null })).meshes[1]!.frameCheck).toBeUndefined();
  });
  it.each([
    ['bestandener Deckungsbeleg', { ok: true, samples: 2000, p50M: 0, p95M: 0 }],
    ['ohne Begründung', { declared: true }],
    ['leere Begründung', { declared: true, reason: '  ' }],
    ['declared false', { declared: false, reason: 'x' }],
    ['Liste', [true]],
  ])('frameCheck eines Planmodells abgelehnt: %s', (_, frameCheck) => {
    expect(() => parseManifest(mitEbene({ frameCheck }))).toThrow(/frameCheck eines Planmodells/);
  });
  it('design auf einer Punktwolke wird abgelehnt (dort würde gemessen)', () => {
    expect(() => parseManifest(mitEbene({ provenance: designProv }, 0))).toThrow(/nur bei kind "mesh" erlaubt/);
  });
  it('design auf einer gekachelten Ebene wird abgelehnt', () => {
    const kacheln = { id: 'kacheln', kind: 'mesh-tiles', title: 'Kacheln', format: '3dtiles', url: 'k/tileset.json',
      triangleCount: 1, boundsWorld: [[0, 0, 0], [1, 1, 1]], positionStepM: 0.001, crs: 'EPSG:25833',
      heightSystem: 'DHHN2016', provenance: designProv };
    expect(() => parseManifest({ ...plan, layers: [...plan.layers, kacheln] })).toThrow(ManifestError);
  });
  it('unbekannte Herkunft bleibt ein Fehler', () => {
    expect(() => parseManifest(mitEbene({ provenance: { ...designProv, kind: 'bim' } })))
      .toThrow('Ebene entwurf: provenance.kind "bim" wird nicht unterstützt.');
  });
});

const viewer = () => ({ cloud: { visible: true, opacity: 1, frozen: false }, instance: { notifyChange() {}, view: { camera: { fov: 30 } } }, frameAt: vi.fn() });

describe('Ebenen-Panel', () => {
  const p = parseManifest(plan);
  const handles = { 'scan-mesh': { id: 'scan-mesh', setVisible: vi.fn(), setOpacity: vi.fn() },
    entwurf: { id: 'entwurf', setVisible: vi.fn(), setOpacity: vi.fn() } };
  const reg = createLayerRegistry({ project: p, viewer: viewer() as unknown as import('../src/viewer').Viewer, stationLayer: null,
    initial: { punkte: true, 'scan-mesh': true, entwurf: true }, meshes: Object.values(handles) });
  it('Planmodell: eigener Hinweis statt Modellmaß, keine Genauigkeitszeilen', () => {
    const e = reg.entries().find((x) => x.id === 'entwurf')!;
    expect(e.notes).toEqual(['Planmodell – keine Messung', 'Lage erklärt, nicht geprüft: Planrahmen EPSG:25833 aus dem Modell übernommen']);
    expect(e.notes).not.toContain('Modellmaß – Maßstab nicht belegt');
    expect(e.genauigkeit).toBeUndefined();
  });
  it('Scan-Mesh daneben bleibt unverändert (Genauigkeit, keine Planmodell-Kennzeichnung)', () => {
    const e = reg.entries().find((x) => x.id === 'scan-mesh')!;
    expect(e.notes).toEqual([]); expect(e.genauigkeit).toEqual(['kein Genauigkeitsnachweis']);
  });
  it('Deckkraft-Regler wirkt auf das Planmodell', () => {
    reg.setOpacity('entwurf', 0.3);
    expect(handles.entwurf.setOpacity).toHaveBeenLastCalledWith(0.3);
    expect(reg.entries().find((x) => x.id === 'entwurf')!.opacity).toBe(0.3);
  });
});

describe('Messen, Fang und Vorschau schließen das Planmodell aus', () => {
  const camera = new PerspectiveCamera(45, 1, .01, 100);
  camera.position.set(500000, 5800000, 110); camera.lookAt(500000, 5800000, 100); camera.updateMatrixWorld(true);
  const flaeche = (z: number): Mesh => {
    const m = new Mesh(new PlaneGeometry(4, 4), new MeshBasicMaterial({ side: DoubleSide }));
    m.position.set(500000, 5800000, z); m.updateMatrixWorld(true); return m;
  };
  const vorn = flaeche(105); const hinten = flaeche(100);
  const handle = (id: string, mesh: Mesh, planmodell: boolean) => ({ id, stage: 'full', visible: true, failure: null, planmodell,
    pickMeshes: [mesh], occluderMeshes: [mesh], requestFull: vi.fn() }) as unknown as MeshLayerHandle;
  const entwurf = handle('entwurf', vorn, true); const scan = handle('scan-mesh', hinten, false);
  const picker = (layers: MeshLayerHandle[]) => new MeshPickSource({ camera: () => camera,
    rect: () => ({ left: 0, top: 0, width: 1000, height: 1000 }), layers: () => layers, clip: () => undefined });

  it('Strahl geht durch das Planmodell auf den Bestand dahinter, auch mit Fang', async () => {
    for (const opts of [{}, { snapEdges: true }]) {
      const r = await picker([entwurf, scan]).pickAtScreen(500, 500, opts);
      expect(r.info.layerId).toBe('scan-mesh'); expect(r.point![2]).toBeCloseTo(100, 6);
    }
  });
  it('nur das Planmodell sichtbar: kein Messpunkt, keine Vollstufe angefordert', async () => {
    const r = await picker([entwurf]).pickAtScreen(500, 500);
    expect(r.point).toBeNull(); expect(r.info.reason).toBe('hidden');
    expect(entwurf.requestFull).not.toHaveBeenCalled();
  });
  it('Vorschau (Rückfrage vorn/hinten) sieht nur den Bestand', () => {
    const v = picker([entwurf, scan]).vorschauAtScreen(500, 500);
    expect(v.tiefeM).toBeCloseTo(10, 5); expect(v.mitteTiefen).toHaveLength(1);
  });
  it('Verbund: Planmodell vor der Wolke verdeckt den Wolkentreffer nicht', async () => {
    const wolke: PickSource = { pickAtEvent: vi.fn(), warm: vi.fn(),
      pickAtScreen: vi.fn(async (): Promise<RayPickResult> => ({ point: [500000, 5800000, 102],
        info: { level: 'fine', ms: 0, wideCandidates: 1, nearCandidates: 1, tiefeM: 8 } })),
      vorschauAtScreen: () => ({ punktWelt: [500000, 5800000, 102], tiefeM: 8, mitteTiefen: [8], fensterTiefen: [8], ms: 0 }) };
    const verbund = new CompositePickSource({ pointcloud: wolke, cloudLayerId: 'punkte', meshes: [picker([entwurf])],
      preference: () => 'mesh', panorama: () => false });
    const r = await verbund.pickAtScreen(500, 500);
    expect(r.info.source).toBe('pointcloud'); expect(r.info.layerId).toBe('punkte');
    expect(verbund.vorschauAtScreen(500, 500).tiefeM).toBe(8);
  });
});

describe('Messhinweise', () => {
  const p = parseManifest(plan);
  it('Eckpunkt auf dem Planmodell (alter Link, API) trägt den Hinweis statt Maßstabsangaben', () => {
    const m = { pointSources: [{ source: 'mesh' as const, layerId: 'scan-mesh' }, { source: 'mesh' as const, layerId: 'entwurf' }] };
    expect(measurementNotes(m, p.layers)).toEqual(['Planmodell – keine Messung']);
    expect(measurementNotes(m, p.layers, 'en')).toEqual(['Design model – not a measurement']);
  });
});

describe('Material-Alpha (alphaMode BLEND) und Deckkraft-Regler', () => {
  it('BLEND bleibt durchsichtig und schreibt keine Tiefe, auch bei Regler 1', () => {
    const q = quellAlpha({ transparent: true, opacity: 0.5 });
    expect(materialDeckkraft(q, 1)).toEqual({ opacity: 0.5, transparent: true, depthWrite: false });
    expect(materialDeckkraft(q, 0.5)).toEqual({ opacity: 0.25, transparent: true, depthWrite: false });
  });
  it('OPAQUE ignoriert eine Material-Deckkraft (glTF) und ist nur über den Regler durchsichtig', () => {
    const q = quellAlpha({ transparent: false, opacity: 0.2 });
    expect(materialDeckkraft(q, 1)).toEqual({ opacity: 1, transparent: false, depthWrite: true });
    expect(materialDeckkraft(q, 0.4)).toEqual({ opacity: 0.4, transparent: true, depthWrite: false });
  });
});
