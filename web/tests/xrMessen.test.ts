import { writeFileSync } from 'node:fs';
import { afterEach, expect, it, vi } from 'vitest';
import { Group, Matrix4, Mesh, MeshBasicMaterial, PlaneGeometry, Points, BufferGeometry, Float32BufferAttribute, Ray, Vector3, Quaternion } from 'three';
import { erstelleXrMessung, halteErgebnis, MAX_HALTE_MS } from '../src/xrMessen';
import { sucheXrMesspunkt } from '../src/xrMessPick';
import { erstelleXrMessAnzeige } from '../src/xrMessAnzeige';
import { MeasureStore, evaluate } from '../src/measureStore';
import type { MeasureKind } from '../src/measureStore';
import { PoiStore, parsePoiFile } from '../src/poiStore';
import { parseErfassung } from '../src/erfassung';
import { measurementNotes } from '../src/pointSources';
import { measurementsCsv } from '../src/measureCsv';
import { messungDaten } from '../src/serverMessungen';
import { poiDaten } from '../src/serverPois';
import { hashGeometrie } from '../src/hashGeometrie';
import { decodeHash, encodeHash } from '../src/hash';
import { messMenue, menueTreffer } from '../src/xrMenue';
import type { Viewer } from '../src/viewer';

const quelle = { source: 'mesh' as const, layerId: 'modell' };
const erfassung = { art: 'vr' as const, massstab: 100 as const, zeigeunsicherheitM: [0.002, 0.003] };
const treffer = (x = 0, y = 0, z = 0) => ({ punkt: new Vector3(x, y, z), quelle });
function umgebung() {
  const store = new MeasureStore(), pois = new PoiStore('synthetisch'), geaendert = vi.fn();
  const tool = erstelleXrMessung({ store, geaendert, kategorien: ['Mangel'], poi: d => pois.add(d) });
  return { store, pois, geaendert, tool };
}
function setzen(t: ReturnType<typeof umgebung>['tool'], p: [number, number, number], skala: 1 | 100 = 1) {
  t.starten(0, skala);
  for (let zeit = 0; zeit <= 400; zeit += 40) { t.probe(zeit, treffer(...p)); t.weiter(zeit, skala); }
}
afterEach(() => vi.unstubAllGlobals());

it('berechnet Mittel und RMS in Weltmetern statt Standardfehler oder Referenzraum', () => {
  const proben = [-2, -1, 0, 1, 2].map(x => treffer(370000 + x * 0.01, 5800000, 42));
  const r = halteErgebnis(proben);
  expect(r.treffer.punkt.toArray()).toEqual([370000, 5800000, 42]);
  expect(r.rms).toBeCloseTo(Math.sqrt(0.0002), 8);
  expect(() => halteErgebnis(proben.slice(1))).toThrow('Zu wenige');
  expect(() => halteErgebnis(proben.map(p => ({ ...p, punkt: p.punkt.clone().multiplyScalar(100) })))).toThrow('Zu große');
  expect(() => halteErgebnis([...proben.slice(1), { ...proben[0]!, quelle: { source: 'mesh', layerId: 'andere' } }])).toThrow('Quelle');
});

it.each<MeasureKind>(['distance', 'height', 'polyline', 'area', 'angle'])('wertet %s über evaluate aus und speichert mit Beleg genau einmal', kind => {
  const u = umgebung(); u.tool.waehlen(kind);
  const punkte: [number, number, number][] = kind === 'area' || kind === 'angle' ? [[0, 0, 0], [3, 0, 0], [3, 4, 0]] : [[0, 0, 0], [3, 4, 2]];
  for (const p of punkte) setzen(u.tool, p, 100);
  expect(u.store.list()).toEqual([]);
  expect(u.tool.text).not.toContain('halten');
  u.tool.fertig(); u.tool.fertig();
  expect(u.store.list()).toHaveLength(1); expect(u.geaendert).toHaveBeenCalledTimes(1);
  expect(u.store.list()[0]).toMatchObject({ ...evaluate('M1', kind, punkte), erfassung: { art: 'vr', massstab: 100, zeigeunsicherheitM: punkte.map(() => 0) }, pointSources: punkte.map(() => quelle) });
});

it('setzt erst nach 400 ms, begrenzt Proben und verwirft Abbruch/Trackingverlust/Maßstabwechsel', () => {
  const u = umgebung(); u.tool.waehlen('distance'); u.tool.starten(0, 1);
  for (let i = 0; i < 400; i++) { u.tool.probe(i, treffer(1)); u.tool.weiter(i, 1); }
  expect(u.tool.punkte).toEqual([]); u.tool.unterbrechen(); u.tool.weiter(500, 1);
  expect(u.tool.punkte).toEqual([]);
  u.tool.starten(600, 1); u.tool.probe(1000, treffer()); u.tool.weiter(1000, 1);
  expect(u.tool.haelt).toBe(true); expect(u.tool.punkte).toEqual([]); u.tool.unterbrechen();
  u.tool.starten(1100, 1); u.tool.weiter(1101, 100); expect(u.tool.text).toContain('Maßstab');
  setzen(u.tool, [0, 0, 0]); setzen(u.tool, [1, 0, 0]); u.tool.zurueck();
  expect(u.tool.punkte).toHaveLength(1); setzen(u.tool, [2, 0, 0], 100);
  expect(u.tool.punkte).toHaveLength(1); expect(u.tool.text).toContain('Maßstab');
  u.tool.abbrechen(); u.tool.fertig(); expect(u.store.list()).toEqual([]);
});

it('Befund nutzt Kategorien, automatische Titel, dieselbe Erfassung und POI-Persistenzdaten', () => {
  const u = umgebung(); u.tool.waehlen('poi', 'Mangel'); setzen(u.tool, [1, 2, 3], 100);
  u.tool.weiter(9999, 100); setzen(u.tool, [4, 5, 6]);
  const pois = u.pois.list(); expect(pois.map(p => p.title)).toEqual(['VR-Befund 1', 'VR-Befund 2']);
  expect(poiDaten(pois[0]!)).toMatchObject({ category: 'Mangel', position: [1, 2, 3], positionSource: quelle, erfassung: { art: 'vr', massstab: 100, zeigeunsicherheitM: [0] } });
  expect(parsePoiFile(u.pois.toFile(1), 'synthetisch', 'browser')[0]?.erfassung?.massstab).toBe(100);
});

it.each([null, {}, { ...erfassung, extra: 1 }, { ...erfassung, massstab: true }, { ...erfassung, zeigeunsicherheitM: [0] },
  { ...erfassung, zeigeunsicherheitM: [-1, 0] }, { ...erfassung, zeigeunsicherheitM: [false, 0] }, { ...erfassung, zeigeunsicherheitM: [NaN, 0] }, { ...erfassung, zeigeunsicherheitM: [Infinity, 0] },
  { ...erfassung, zeigeunsicherheitM: [5.001, 0] }])('weist ungültige Erfassung zurück: %j', roh => {
  expect(() => parseErfassung(roh, 2)).toThrow();
});

it('Beleg bleibt in JSON, CSV, API und Deep-Link; Desktopänderung verwirft ihn, Undo stellt ihn wieder her', () => {
  const store = new MeasureStore();
  const m = store.addGeometry('distance', [[370000.123456, 0, 0], [370001.654321, 0, 0]], [quelle, quelle], erfassung);
  expect(measurementNotes(m, [ { id: 'modell', title: 'Modell', provenance: { scaleVerified: false, interpolated: false } } ])).toEqual(expect.arrayContaining([expect.stringContaining('in VR gemessen ± 3,0 mm'), expect.stringContaining('Maßstab nicht belegt')]));
  expect(messungDaten(m).erfassung).toEqual(erfassung);
  expect(JSON.stringify(store.toJSON({ projectId: 'synthetisch', revision: 1 }))).toContain('zeigeunsicherheitM');
  expect(measurementsCsv(store.list())).toContain('Erfassung;Zeigeunsicherheit je Punkt [m];Erfassungsmaßstab');
  const h = encodeHash(hashGeometrie(store.list()), [370000, 0, 0]);
  const geladen = decodeHash(h, [370000, 0, 0]);
  expect(geladen.vr?.[0]).toEqual({ erfassung, pointSources: [quelle, quelle], points: m.points });
  const falsch = h.replace('vr=', 'vr=%7B'); expect(decodeHash(falsch, [370000, 0, 0]).vr).toBeUndefined();
  store.moveVertex(m.id, 0, [0, 0, 0]); expect(store.get(m.id)?.erfassung).toBeUndefined();
  store.undo(); expect(store.get(m.id)?.erfassung).toEqual(erfassung);
  expect(measurementsCsv([evaluate('alt', 'distance', [[0, 0, 0], [1, 0, 0]])])).not.toContain('Erfassung');
});

it('Messmenü trifft alle Arten und Entwurfsaktionen bei Rig-Skala 100', () => {
  const eintraege = messMenue(), matrix = new Matrix4().makeScale(100, 100, 100);
  for (const e of eintraege) {
    const ray = new Ray(new Vector3(e.x, e.y, 1), new Vector3(0, 0, -1)).applyMatrix4(matrix);
    expect(menueTreffer(ray, matrix, eintraege)).toBe(e.aktion);
  }
  expect(eintraege.map(e => e.aktion)).toContain('fertig');
});

function fertig<T>(g: Generator<void, T>): T { let s = g.next(); while (!s.done) s = g.next(); return s.value; }
it('CPU-Messpick: echte Fläche, Originalpunkte, Schnittbox, Verdeckung und keine Splat-Quelle', () => {
  const mesh = new Mesh(new PlaneGeometry(10, 10), new MeshBasicMaterial()); mesh.position.z = -4;
  const root = new Group();
  const points = new Points(new BufferGeometry().setAttribute('position', new Float32BufferAttribute([0.001, 0, -2, 0.002, 0, -2], 3)));
  root.add(points);
  const v = { cloud: { visible: true, opacity: 1, object3d: root } } as unknown as Viewer;
  const ray = new Ray(new Vector3(), new Vector3(0, 0, -1));
  const o = { v, meshes: () => [mesh], erlaubt: () => true, meshQuelle: () => quelle, wolkenQuelle: () => ({ source: 'pointcloud' as const, layerId: 'punkte' }) };
  expect(fertig(sucheXrMesspunkt(o, ray))).toMatchObject({ quelle: { source: 'pointcloud', layerId: 'punkte' } });
  expect(fertig(sucheXrMesspunkt(o, ray))?.punkt.x).toBeCloseTo(0.001, 8); // kein Voxel-/Strahlmittel
  root.visible = false; expect(fertig(sucheXrMesspunkt(o, ray))?.punkt.z).toBe(-4);
  expect(fertig(sucheXrMesspunkt({ ...o, meshQuelle: () => null }, ray))).toBeNull();
  expect(fertig(sucheXrMesspunkt({ ...o, erlaubt: () => false }, ray))).toBeNull();
  expect(fertig(sucheXrMesspunkt({ ...o, meshes: () => [] }, ray))).toBeNull();
  expect(mesh.geometry.drawRange).toEqual({ start: 0, count: Infinity });
});

it('Canvas-Wert ist maßstabsfest, kopfgerichtet und gibt Ressourcen einmal frei', () => {
  const fillText = vi.fn();
  vi.stubGlobal('document', { createElement: () => ({ getContext: () => ({ clearRect: vi.fn(), fillRect: vi.fn(), fillText }) }) });
  const a = erstelleXrMessAnzeige(), rig = new Group(); rig.scale.setScalar(100); rig.updateMatrixWorld(true);
  const schild = a.gruppe.getObjectByName('scanview-xr-messwert') as Mesh<PlaneGeometry, MeshBasicMaterial>;
  const dispose = vi.spyOn(schild.material.map!, 'dispose');
  a.aktualisieren('3,000 m', [new Vector3(370000, 5800000, 0), new Vector3(370003, 5800000, 0)]);
  a.positionieren(new Vector3(), new Quaternion(), rig); a.aktualisieren('3,000 m', []);
  expect(fillText).toHaveBeenCalledTimes(1); expect(schild.scale.x).toBe(100);
  expect(schild.position.distanceTo(new Vector3())).toBeCloseTo(Math.hypot(0.15, 0.3, 0.8) * 100);
  expect(schild.getWorldDirection(new Vector3()).dot(schild.position.clone().negate().normalize())).toBeCloseTo(1);
  a.ende(); a.ende(); expect(dispose).toHaveBeenCalledTimes(1);
});

it.each([1, 100] as const)('Zeigeunsicherheit aus echten Strahl-Schnitten bei Rig-Skala %i', skala => {
  const mesh = new Mesh(new PlaneGeometry(100, 100), new MeshBasicMaterial());
  const o = { v: { cloud: null } as unknown as Viewer, meshes: () => [mesh], erlaubt: () => true,
    meshQuelle: () => quelle, wolkenQuelle: () => null };
  const matrix = new Matrix4().makeScale(skala, skala, skala);
  const proben = [-2, -1, 0, 1, 2].map(x => fertig(sucheXrMesspunkt(o,
    new Ray(new Vector3(x * 0.0001, 0, 1), new Vector3(0, 0, -1)).applyMatrix4(matrix)))!);
  expect(halteErgebnis(proben).rms).toBeCloseTo(Math.sqrt(2) * 0.0001 * skala, 10);
});

it('verwirft ein zuletzt verlorenes Ziel trotz genügend früherer Treffer', () => {
  const u = umgebung(); u.tool.waehlen('distance'); u.tool.starten(0, 1);
  for (let t = 0; t < 400; t += 40) u.tool.probe(t, treffer());
  u.tool.probe(400, null); u.tool.weiter(400, 1);
  expect(u.tool.punkte).toEqual([]); expect(u.tool.text).toContain('Ziel verloren');
});

it('Kachelmessung lädt nur Blätter und misst nie auf der groben Vorschau', async () => {
  const { synthetischesTileset, MITTE, GROB_VERSATZ_M } = await import('./tilesFixture');
  const { pruefeTileset } = await import('../src/tilesMath');
  const { BlattSpeicher } = await import('../src/tilesBlatt');
  const syn = synthetischesTileset(), ts = pruefeTileset(syn.json, { crs: 'EPSG:25833', heightSystem: 'DHHN2016' });
  const lade = vi.fn(async (uri: string) => syn.dateien.get(uri)!);
  const speicher = new BlattSpeicher({ lade });
  const h = { id: 'kacheln', visible: true, opacity: 1, tileset: ts, blaetter: speicher,
    blattUrl: (k: { uri: string | null }) => k.uri!, occluderMeshes: [] };
  const ray = new Ray(new Vector3(MITTE[0] + 0.5, MITTE[1] + 0.5, MITTE[2] + 3), new Vector3(0, 0, -1));
  const o = { v: { cloud: null } as unknown as Viewer, meshes: () => [], erlaubt: () => true,
    meshQuelle: () => null, wolkenQuelle: () => null, kacheln: () => [h] };
  expect(fertig(sucheXrMesspunkt(o, ray))).toBeNull();
  await vi.waitFor(() => expect(speicher.anzahl).toBe(1));
  const r = fertig(sucheXrMesspunkt(o, ray));
  expect(r?.quelle).toEqual({ source: 'mesh', layerId: 'kacheln' });
  expect(r?.punkt.z).toBeCloseTo(MITTE[2], 8);
  expect(r?.punkt.z).not.toBeCloseTo(MITTE[2] + GROB_VERSATZ_M, 3);
  expect(lade.mock.calls.map(c => c[0])).toEqual(['k2.glb']);
  h.visible = false; expect(fertig(sucheXrMesspunkt(o, ray))).toBeNull();
  speicher.leeren();
});

it.each([1, 100] as const)('physische Unsicherheitsgrenze bei Maßstab %i, gespeichert in Weltmetern', skala => {
  const proben = [-2, -1, 0, 1, 2].map(x => treffer(x * 0.01 * skala));
  const r = halteErgebnis(proben, skala);
  expect(r.rms).toBeCloseTo(Math.sqrt(2) * 0.01 * skala);
  expect(parseErfassung({ art: 'vr', massstab: skala, zeigeunsicherheitM: [r.rms, 0.05 * skala] }, 2).zeigeunsicherheitM[0]).toBe(r.rms);
  expect(() => parseErfassung({ art: 'vr', massstab: skala, zeigeunsicherheitM: [0.05001 * skala] }, 1)).toThrow();
  expect(() => halteErgebnis(proben.map(p => ({ ...p, punkt: p.punkt.multiplyScalar(4) })), skala)).toThrow('Zu große');
  const u = umgebung(); u.tool.waehlen('distance'); u.tool.starten(0, skala);
  for (const [i, p] of [-2, -1, 0, 1, 2].entries()) u.tool.probe(100 * i, treffer(p * 0.01 * skala));
  u.tool.weiter(400, skala);
  expect(u.tool.punkte).toHaveLength(1);
});

it('langsames Halten wartet auf fünf Treffer, schnelle Abschlüsse werden nicht verworfen', () => {
  const u = umgebung(); u.tool.waehlen('distance'); u.tool.starten(0, 1);
  for (const t of [120, 280, 440, 600]) { u.tool.probe(t, treffer()); u.tool.weiter(t, 1); }
  expect(u.tool.haelt).toBe(true); expect(u.tool.punkte).toHaveLength(0);
  u.tool.probe(610, treffer()); u.tool.weiter(610, 1);
  expect(u.tool.punkte).toHaveLength(1); expect(u.tool.haelt).toBe(false);
});

it('Halten endet an der Höchstdauer auch ohne genügend Treffer oder ganz ohne Ziel', () => {
  for (const mitTreffer of [false, true]) {
    const u = umgebung(); u.tool.waehlen('distance'); u.tool.starten(0, 1);
    u.tool.weiter(MAX_HALTE_MS - 1, 1); expect(u.tool.haelt).toBe(true);
    if (mitTreffer) u.tool.probe(MAX_HALTE_MS, treffer());
    u.tool.weiter(MAX_HALTE_MS, 1);
    expect(u.tool.haelt).toBe(false); expect(u.tool.punkte).toHaveLength(0);
    expect(u.tool.text).toContain(mitTreffer ? 'Zu wenige' : 'Ziel verloren');
  }
});

it('Mehrheitsquelle verwirft verrauschte Minderheit; Gleichstand oder zu kleine Mehrheit scheitern', () => {
  const mesh = Array.from({ length: 5 }, (_, i) => treffer(i * 0.001));
  const wolke = Array.from({ length: 4 }, () => ({ punkt: new Vector3(1, 0, 0), quelle: { source: 'pointcloud' as const, layerId: 'punkte' } }));
  expect(halteErgebnis([...wolke, ...mesh])).toEqual(halteErgebnis(mesh));
  expect(() => halteErgebnis([...wolke, ...mesh.slice(1)])).toThrow('Quelle');
  expect(() => halteErgebnis([...wolke.slice(1), ...mesh.slice(1)])).toThrow('Quelle');
  const u = umgebung(); u.tool.waehlen('distance'); u.tool.starten(0, 1);
  for (const [i, p] of [...wolke.slice(1), ...mesh.slice(1)].entries()) u.tool.probe(i * 70, p);
  u.tool.weiter(420, 1); expect(u.tool.haelt).toBe(true);
  u.tool.probe(490, mesh[0]!); u.tool.weiter(490, 1);
  expect(u.tool.punkte).toHaveLength(1);
});

it('verrauschte Wolke auf Mesh-Fläche bleibt Mesh, deutlicher Vorsprung gewinnt', () => {
  const mesh = new Mesh(new PlaneGeometry(10, 10), new MeshBasicMaterial()); mesh.position.z = -4;
  const geo = new BufferGeometry().setAttribute('position', new Float32BufferAttribute([0, 0, -3.995], 3));
  const points = new Points(geo), root = new Group(); root.add(points);
  const o = { v: { cloud: { visible: true, opacity: 1, object3d: root } } as unknown as Viewer,
    meshes: () => [mesh], erlaubt: () => true, meshQuelle: () => quelle,
    wolkenQuelle: () => ({ source: 'pointcloud' as const, layerId: 'punkte' }) };
  const ray = new Ray(new Vector3(), new Vector3(0, 0, -1));
  for (const z of [-4.005, -4, -3.995]) {
    points.position.z = z + 3.995;
    expect(fertig(sucheXrMesspunkt(o, ray))?.quelle.source).toBe('mesh');
  }
  points.position.z = 0.1;
  expect(fertig(sucheXrMesspunkt(o, ray))?.quelle.source).toBe('pointcloud');
});

it('Knotenbox ist konservativ für Fangkegel und transformierte Knoten', () => {
  const points = new Points(new BufferGeometry().setAttribute('position', new Float32BufferAttribute([0, 0, 0], 3)));
  points.position.set(0.02, 0, -10); points.rotation.y = 0.7; points.scale.set(2, 3, 4);
  const root = new Group(); root.add(points);
  const o = { v: { cloud: { visible: true, opacity: 1, object3d: root } } as unknown as Viewer,
    meshes: () => [], erlaubt: () => true, meshQuelle: () => null, wolkenQuelle: () => ({ source: 'pointcloud' as const, layerId: 'punkte' }) };
  const ray = new Ray(new Vector3(), new Vector3(0, 0, -1));
  expect(fertig(sucheXrMesspunkt(o, ray))?.punkt.toArray()).toEqual([0.02, 0, -10]);
  points.position.x = 0.04; expect(fertig(sucheXrMesspunkt(o, ray))).toBeNull();
});

it('Leistung: 500 000 Punkte in 100 Knoten, Strahlsuche deutlich unter alter Laufzeit', () => {
  const root = new Group();
  for (let k = 0; k < 100; k++) {
    const a = new Float32Array(5000 * 3);
    for (let i = 0; i < 5000; i++) { a[i * 3] = k * 2 + (i % 50) * 0.01; a[i * 3 + 1] = Math.floor(i / 50) * 0.01; a[i * 3 + 2] = -10; }
    const g = new BufferGeometry().setAttribute('position', new Float32BufferAttribute(a, 3));
    g.computeBoundingBox(); root.add(new Points(g));
  }
  const o = { v: { cloud: { visible: true, opacity: 1, object3d: root } } as unknown as Viewer,
    meshes: () => [], erlaubt: () => true, meshQuelle: () => null, wolkenQuelle: () => ({ source: 'pointcloud' as const, layerId: 'punkte' }) };
  const ray = new Ray(new Vector3(), new Vector3(0, 0, -1));
  const laufzeiten: number[] = [], cpuZeiten: number[] = [];
  for (let i = 0; i < 35; i++) {
    const cpu = process.threadCpuUsage(), start = performance.now();
    const r = fertig(sucheXrMesspunkt(o, ray));
    const ms = performance.now() - start, verbrauch = process.threadCpuUsage(cpu);
    expect(r?.punkt.toArray()).toEqual([0, 0, -10]);
    if (i >= 5) { laufzeiten.push(ms); cpuZeiten.push((verbrauch.user + verbrauch.system) / 1000); }
  }
  laufzeiten.sort((a, b) => a - b);
  cpuZeiten.sort((a, b) => a - b);
  const protokoll = `XR-Pick 500000 Punkte: Median ${laufzeiten[15]!.toFixed(3)} ms, p90 ${laufzeiten[27]!.toFixed(3)} ms, Max ${laufzeiten[29]!.toFixed(3)} ms, CPU-Median ${cpuZeiten[15]!.toFixed(3)} ms\n`;
  console.info(protokoll);
  if (process.env.XR_PICK_BENCHMARK) writeFileSync(process.env.XR_PICK_BENCHMARK, protokoll);
  // Ziel < 2 ms; 5 ms im Test lassen Scheduler-/CI-Rauschen zu, trennen aber den alten Vollscan.
  expect(cpuZeiten[15]).toBeLessThan(5);
});

it('wartet bei genügend älteren Treffern auf den laufenden frischen Abschluss', () => {
  const u = umgebung(); u.tool.waehlen('distance'); u.tool.starten(0, 1);
  for (const t of [0, 60, 120, 180, 240]) u.tool.probe(t, treffer());
  u.tool.weiter(400, 1); expect(u.tool.haelt).toBe(true);
  u.tool.probe(500, treffer()); u.tool.weiter(500, 1);
  expect(u.tool.punkte).toHaveLength(1);
});

it('Knotenwahl erhält Originalpunkte bei Rotation, ungleicher Skalierung und großen Weltkoordinaten', () => {
  const root = new Group(); root.position.set(370000, 5800000, 42); root.rotation.z = 0.6;
  const points = new Points(new BufferGeometry().setAttribute('position', new Float32BufferAttribute([1, 2, 3], 3)));
  points.rotation.y = 0.4; points.scale.set(2, 3, 4); root.add(points); root.updateMatrixWorld(true);
  const ziel = new Vector3(1, 2, 3).applyMatrix4(points.matrixWorld);
  const ray = new Ray(ziel.clone().add(new Vector3(0, 0, 10)), new Vector3(0, 0, -1));
  const o = { v: { cloud: { visible: true, opacity: 1, object3d: root } } as unknown as Viewer,
    meshes: () => [], erlaubt: () => true, meshQuelle: () => null, wolkenQuelle: () => ({ source: 'pointcloud' as const, layerId: 'punkte' }) };
  expect(fertig(sucheXrMesspunkt(o, ray))?.punkt.distanceTo(ziel)).toBeLessThan(1e-8);
});
