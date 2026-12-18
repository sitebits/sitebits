import { MeasureStore } from '../src/measureStore';
import { afterEach, expect, it, vi } from 'vitest';
import { Group, Matrix4, Mesh, MeshBasicMaterial, PerspectiveCamera, PlaneGeometry, Quaternion, Vector3 } from 'three';
import { erstelleXrBedienung } from '../src/xrBedienung';
import { erstelleXrRig } from '../src/xrAdapter';
import { xrTestStation } from './fixtures/xrStation';
import type { LayerRegistry } from '../src/layers';
import type { Viewer } from '../src/viewer';

afterEach(() => vi.unstubAllGlobals());

function umgebung(mitPanorama = false, mitMessen = false) {
  vi.stubGlobal('document', { createElement: () => ({ getContext: () => ({ clearRect: vi.fn(), fillRect: vi.fn(), strokeRect: vi.fn(), fillText: vi.fn() }) }) });
  const raum = {} as XRReferenceSpace, boden = {} as XRReferenceSpace;
  const scene = new Group();
  const rig = erstelleXrRig(new Vector3(370000.123456, 5800000.654321, 42), new Vector3(0, 1, 0));
  const kamera = new PerspectiveCamera(60, 1, 0.1, 200); rig.add(kamera);
  const flaeche = new Mesh(new PlaneGeometry(10, 10), new MeshBasicMaterial());
  flaeche.position.copy(rig.position).add(new Vector3(0, 2, -1.6));
  const taste = { pressed: false };
  const achsen = [0, 0, 0, 0];
  const rechts = { handedness: 'right', targetRayMode: 'tracked-pointer', targetRaySpace: {},
    gamepad: { mapping: 'xr-standard', buttons: [taste], axes: achsen } } as unknown as XRInputSource;
  const links = { handedness: 'left', targetRayMode: 'tracked-pointer', targetRaySpace: {} } as XRInputSource;
  const session = Object.assign(new EventTarget(), { inputSources: [links, rechts], end: vi.fn(async () => undefined),
    requestReferenceSpace: vi.fn(async () => boden) });
  const rechtePose = new Matrix4(), linkePose = new Matrix4().makeTranslation(-0.3, -0.2, -0.5);
  const frame = { getViewerPose: (r: XRReferenceSpace) => ({ transform: { position: { x: 0.2, y: r === boden ? 1.65 : 0, z: 0 }, orientation: { x: 0, y: 0, z: 0, w: 1 } } }),
    getPose: (s: XRSpace) => ({ transform: { matrix: (s === links.targetRaySpace ? linkePose : rechtePose).toArray(),
      position: new Vector3().setFromMatrixPosition(s === links.targetRaySpace ? linkePose : rechtePose) } }),
  } as unknown as XRFrame;
  const v = { instance: { scene, renderer: { xr: { getReferenceSpace: () => raum } } }, cloud: null } as unknown as Viewer;
  const eintraege = [{ id: 'punkte', kind: 'pointcloud', title: 'Wolke', visible: true, supported: true, opacity: 1 },
    { id: 'mesh', kind: 'mesh', title: 'Mesh', visible: true, supported: true, opacity: 1 }];
  const setVisible = vi.fn((id: string, an: boolean) => { eintraege.find((e) => e.id === id)!.visible = an; });
  const ebenen = { entries: () => eintraege, setVisible } as unknown as LayerRegistry;
  const station = xrTestStation();
  if (!mitPanorama) station.panorama = null;
  const meshes = [flaeche];
  const store = new MeasureStore(), geaendert = vi.fn();
  const messen = mitMessen ? { store, geaendert, kategorien: ['Mangel'], poi: () => null,
    meshQuelle: () => ({ source: 'mesh' as const, layerId: 'modell' }), wolkenQuelle: () => null } : undefined;
  const bedienung = erstelleXrBedienung({ v, messen, betrachten: { stationen: [station], ebenen, paketBasis: 'https://example.invalid/', mitte: () => flaeche.position.clone() }, session: session as unknown as XRSession, rig, kamera, meshes: () => meshes, erlaubt: () => true, melde: vi.fn() });
  function zielen(ziel: Vector3) {
    const start = new Vector3(0.25, -0.15, -0.4);
    const richtung = rig.worldToLocal(ziel.clone()).sub(start).normalize();
    rechtePose.compose(start, new Quaternion().setFromUnitVectors(new Vector3(0, 0, -1), richtung), new Vector3(1, 1, 1));
  }
  const bild = (zeit: number) => bedienung.frame(zeit, frame, raum);
  return { bedienung, store, geaendert, scene, eintraege, setVisible, station, rig, session, frame, zielen, bild, taste, achsen, flaeche, rechts, rechtePose, meshes };
}

function menueKlick(u: ReturnType<typeof umgebung>, aktion: string, zeit: number) {
  u.bild(zeit);
  const knopf = u.scene.getObjectByName('scanview-xr-menue')!.getObjectByName(aktion)!;
  expect(knopf).toBeDefined();
  u.zielen(knopf.getWorldPosition(new Vector3()));
  u.taste.pressed = true; u.bild(zeit + 10); u.bild(zeit + 100); u.bild(zeit + 115); u.bild(zeit + 250);
  u.taste.pressed = false; u.bild(zeit + 260);
}

it('Tischmodell: Controllerstrahl findet Ziel samt skaliertem Ring und teleportiert (Fund 3)', async () => {
  const u = umgebung(); await Promise.resolve();
  menueKlick(u, 'massstab', 0);
  expect(u.rig.scale.x).toBe(100);
  const ziel = u.flaeche.position.clone();
  u.zielen(ziel); u.bild(300);
  const hand = new Vector3().setFromMatrixPosition(u.rechtePose).applyMatrix4(u.rig.matrixWorld);
  expect(hand.distanceTo(ziel)).toBeGreaterThan(20);
  const ring = u.scene.getObjectByName('scanview-xr-ziel') as Mesh;
  expect(ring.visible).toBe(true);
  expect(ring.position.distanceTo(ziel.clone().add(new Vector3(0, 0, 1.5)))).toBeLessThan(1e-8);
  ring.geometry.computeBoundingSphere();
  expect(ring.geometry.boundingSphere!.radius * ring.scale.x / 100).toBeCloseTo(0.19, 6);
  u.taste.pressed = true; u.bild(310); u.bild(400); u.bild(415);
  expect(new Vector3(0.2, 0, 0).applyMatrix4(u.rig.matrixWorld).distanceTo(ziel.clone().add(new Vector3(0, 0, 165)))).toBeLessThan(1e-8);
  expect(u.rig.scale.x).toBe(100);
  u.bedienung.ende();
});

it('Tischmodell: 1 cm Handzittern behält das frische Ziel beim Trigger (Fund 3)', async () => {
  const u = umgebung(); await Promise.resolve();
  menueKlick(u, 'massstab', 0);
  const ziel = u.flaeche.position.clone(); u.zielen(ziel); u.bild(300);
  expect(u.scene.getObjectByName('scanview-xr-ziel')!.visible).toBe(true);
  // 1 cm im Referenzraum = 1 m Welt: gültiges Vorschauziel darf bis zum Trigger bleiben.
  // Entfernte Pickliste macht eine irrtümlich neu gestartete Suche beobachtbar.
  u.rechtePose.elements[12]! += 0.01; u.meshes.length = 0;
  u.taste.pressed = true; u.bild(310); u.bild(400); u.bild(415);
  expect(new Vector3(0.2, 0, 0).applyMatrix4(u.rig.matrixWorld).distanceTo(ziel.clone().add(new Vector3(0, 0, 165)))).toBeLessThan(1e-8);
  u.bedienung.ende();
});

it('Stationssprung verwirft Tischzustand, setzt 1:1 und erhält Zurück zum Start (Fund 4)', () => {
  const u = umgebung(), start = u.rig.position.clone();
  menueKlick(u, 'massstab', 0); expect(u.rig.scale.x).toBe(100);
  menueKlick(u, 'stationen', 300); menueKlick(u, `station:${u.station.id}`, 600);
  expect(u.rig.scale.toArray()).toEqual([1, 1, 1]);
  expect(new Vector3(0.2, 0, 0).applyMatrix4(u.rig.matrixWorld).distanceTo(new Vector3(...u.station.pose.translation))).toBeLessThan(1e-8);
  const stationPosition = u.rig.position.clone(), stationDrehung = u.rig.quaternion.clone();
  // Der nächste Maßstabwechsel muss einen neuen Tischzustand öffnen, keinen alten restaurieren.
  menueKlick(u, 'massstab', 900); expect(u.rig.scale.x).toBe(100);
  menueKlick(u, 'massstab', 1200); expect(u.rig.scale.x).toBe(1);
  expect(u.rig.position).toEqual(stationPosition); expect(u.rig.quaternion.toArray()).toEqual(stationDrehung.toArray());
  menueKlick(u, 'massstab', 1500); menueKlick(u, 'start', 1800);
  expect(u.rig.scale.x).toBe(1); expect(u.rig.position).toEqual(start);
  u.bedienung.ende();
});

it('verbindet echten Mesh-Pick, Trigger und Fade; Snap dreht einmal um den Kopf', async () => {
  const u = umgebung();
  await Promise.resolve();
  const ziel = u.flaeche.position.clone();
  const gier = u.rig.quaternion.clone();
  const alt = u.rig.position.clone();
  u.zielen(ziel); u.bild(0);
  expect(u.scene.getObjectByName('scanview-xr-ziel')!.visible).toBe(true);
  u.taste.pressed = true; u.bild(10); u.bild(100);
  expect(u.rig.position).toEqual(alt); // Erst ein schwarzes Bild.
  u.bild(115);
  expect(new Vector3(0.2, 0, 0).applyMatrix4(u.rig.matrixWorld).distanceTo(ziel.clone().add(new Vector3(0, 0, 1.65)))).toBeLessThan(1e-9);
  expect(u.rig.quaternion.toArray()).toEqual(gier.toArray());
  u.taste.pressed = false; u.bild(250);
  const kopf = new Vector3(0.2, 0, 0).applyMatrix4(u.rig.matrixWorld);
  u.achsen[2] = 0.9; u.bild(260); u.bild(360); u.bild(375); u.bild(600);
  expect(u.rig.quaternion.angleTo(gier)).toBeCloseTo(Math.PI / 6, 8);
  expect(new Vector3(0.2, 0, 0).applyMatrix4(u.rig.matrixWorld).distanceTo(kopf)).toBeLessThan(1e-9);
  u.bedienung.ende();
  expect(u.scene.children).toEqual([]);
});

it('linkes Raum-Menü lässt sich rechts auslösen: Startpose und Sitzungsende', () => {
  const u = umgebung();
  const start = u.rig.position.clone();
  u.rig.position.x += 2; u.rig.updateMatrixWorld(true); u.bild(0);
  const menue = u.scene.getObjectByName('scanview-xr-menue')!;
  u.zielen(menue.children[1]!.getWorldPosition(new Vector3()));
  u.taste.pressed = true; u.bild(10); u.bild(100); u.bild(115); u.bild(250);
  expect(u.rig.position).toEqual(start);
  u.taste.pressed = false; u.bild(260);
  u.zielen(menue.children[0]!.getWorldPosition(new Vector3()));
  u.taste.pressed = true; u.bild(270);
  expect(u.session.end).toHaveBeenCalledTimes(1);
  u.bedienung.ende();
});

it.each([false, true])('transient select der linken Hand, Quelle im nächsten Bild vorhanden: %s', (vorhanden) => {
  const u = umgebung();
  const ziel = u.flaeche.position.clone();
  u.zielen(ziel);
  const transient = { ...u.rechts, handedness: 'left', targetRayMode: 'transient-pointer' } as XRInputSource;
  u.session.dispatchEvent(Object.assign(new Event('select'), { frame: u.frame, inputSource: transient }));
  u.session.inputSources = vorhanden ? [transient] : [];
  u.bild(0); u.bild(100); u.bild(115);
  expect(new Vector3(0.2, 0, 0).applyMatrix4(u.rig.matrixWorld).distanceTo(ziel.clone().add(new Vector3(0, 0, 1.6)))).toBeLessThan(1e-9);
  u.bedienung.ende();
});


it('Raummenü: Maßstab hin/zurück, Ebenen genau einmal, Stationssprung und Desktopwunsch bleiben erhalten', () => {
  const u = umgebung(), start = u.rig.position.clone(), drehung = u.rig.quaternion.toArray();
  let zeit = 0;
  const klick = (aktion: string) => {
    u.bild(zeit);
    const menue = u.scene.getObjectByName('scanview-xr-menue')!;
    const knopf = menue.getObjectByName(aktion)!; expect(knopf).toBeDefined();
    u.zielen(knopf.getWorldPosition(new Vector3()));
    u.taste.pressed = true; u.bild(zeit + 10); u.bild(zeit + 100); u.bild(zeit + 115); u.bild(zeit + 250);
    u.taste.pressed = false; u.bild(zeit + 260); zeit += 300;
  };
  klick('massstab'); expect(u.rig.scale.x).toBe(100);
  expect(u.scene.getObjectByName('scanview-xr-menue')!.scale.x).toBe(100);
  klick('massstab'); expect(u.rig.scale.x).toBe(1); expect(u.rig.position).toEqual(start);
  expect(u.rig.quaternion.toArray()).toEqual(drehung);
  klick('ebenen'); klick('ebene:wolke');
  expect(u.eintraege[0]!.visible).toBe(false); expect(u.setVisible).toHaveBeenCalledTimes(1);
  klick('ebene:wolke'); expect(u.eintraege[0]!.visible).toBe(true); expect(u.setVisible).toHaveBeenCalledTimes(2);
  // Dieselbe Registry bleibt auf dem Desktop bedienbar, kein Snapshot darf diesen Wunsch verwerfen.
  u.setVisible('punkte', false);
  klick('haupt'); klick('stationen'); klick(`station:${u.station.id}`);
  expect(new Vector3(0.2, 0, 0).applyMatrix4(u.rig.matrixWorld).distanceTo(new Vector3(...u.station.pose.translation))).toBeLessThan(1e-8);
  klick('massstab'); klick('start');
  expect(u.rig.scale.x).toBe(1); expect(u.rig.position).toEqual(start);
  u.bedienung.ende(); expect(u.eintraege[0]!.visible).toBe(false); expect(u.scene.children).toEqual([]);
});


it('Stationspanorama wird über Menü und Teleport verlassen; Texturen werden jeweils freigegeben', async () => {
  vi.stubGlobal('fetch', vi.fn(async () => ({ ok: true, blob: async () => new Blob() })));
  const bilder: { close: ReturnType<typeof vi.fn> }[] = [];
  vi.stubGlobal('createImageBitmap', vi.fn(async () => { const b = { close: vi.fn() }; bilder.push(b); return b; }));
  const u = umgebung(true);
  let zeit = 0;
  const klick = (aktion: string) => {
    u.bild(zeit);
    const m = u.scene.getObjectByName('scanview-xr-menue')!;
    u.zielen(m.getObjectByName(aktion)!.getWorldPosition(new Vector3()));
    u.taste.pressed = true; u.bild(zeit + 10); u.bild(zeit + 100); u.bild(zeit + 115); u.bild(zeit + 250);
    u.taste.pressed = false; u.bild(zeit + 260); zeit += 300;
  };
  klick('stationen'); klick(`station:${u.station.id}`);
  await vi.waitFor(() => expect(bilder).toHaveLength(6));
  expect(u.scene.getObjectByName('scanview-xr-panorama')).toBeDefined();
  klick('panorama');
  expect(u.scene.getObjectByName('scanview-xr-panorama')).toBeUndefined();
  for (const b of bilder) expect(b.close).toHaveBeenCalledTimes(1);
  klick('stationen'); klick(`station:${u.station.id}`);
  await vi.waitFor(() => expect(bilder).toHaveLength(12));
  u.zielen(u.flaeche.position.clone()); u.bild(zeit);
  expect(u.scene.getObjectByName('scanview-xr-ziel')!.visible).toBe(true);
  u.taste.pressed = true; u.bild(zeit + 10); u.bild(zeit + 100); u.bild(zeit + 115);
  expect(u.scene.getObjectByName('scanview-xr-panorama')).toBeUndefined();
  for (const b of bilder) expect(b.close).toHaveBeenCalledTimes(1);
  u.bedienung.ende(); expect(u.scene.children).toEqual([]);
});

it('Messen: echte Controller-Haltegeste, genau ein Punkt je Druck, Menü-Fertig und Rückbau', () => {
  const u = umgebung(false, true);
  menueKlick(u, 'messen', 0); menueKlick(u, 'messen:distance', 300);
  const punkt = u.flaeche.position.clone();
  const halten = (ziel: Vector3, zeit: number) => {
    u.zielen(ziel); u.taste.pressed = true;
    for (let t = zeit; t <= zeit + 800; t += 20) u.bild(t);
    u.taste.pressed = false; u.bild(zeit + 820);
  };
  halten(punkt, 600); halten(punkt.clone().add(new Vector3(3, 0, 0)), 1500);
  expect(u.store.list()).toHaveLength(0);
  const schild = u.scene.getObjectByName('scanview-xr-messwert')!;
  expect(schild.userData.text).toContain('3,000 m');
  menueKlick(u, 'fertig', 2400);
  expect(u.store.list()).toHaveLength(1);
  expect(u.store.list()[0]).toMatchObject({ kind: 'distance', distanceM: 3, erfassung: { art: 'vr', massstab: 1 } });
  expect(u.geaendert).toHaveBeenCalledTimes(1);
  u.bedienung.ende();
  expect(u.scene.getObjectByName('scanview-xr-messanzeige')).toBeUndefined();
});

it('Poseverlust während eines gehaltenen Triggers erzeugt nach Wiederkehr keinen zweiten Messpunkt', () => {
  const u = umgebung(false, true);
  menueKlick(u, 'messen', 0); menueKlick(u, 'messen:polyline', 300);
  u.zielen(u.flaeche.position); u.taste.pressed = true;
  for (let t = 600; t <= 1100; t += 20) u.bild(t);
  const pose = u.frame.getPose;
  u.frame.getPose = () => undefined; u.bild(1120); u.frame.getPose = pose;
  for (let t = 1140; t <= 1800; t += 20) u.bild(t);
  expect(u.scene.getObjectByName('scanview-xr-messwert')?.userData.text).toContain('1 Punkte');
  u.bedienung.ende();
});

it('Messproben takten ab Abschluss und behalten Suchläufe über 120 ms', async () => {
  const pick = await import('../src/xrMessPick');
  const u = umgebung(false, true);
  menueKlick(u, 'messen', 0); menueKlick(u, 'messen:distance', 300);
  let zeit = 600;
  const starts: number[] = [], fertig: number[] = [];
  const suche = vi.spyOn(pick, 'sucheXrMesspunkt').mockImplementation(function* () {
    starts.push(zeit);
    // Eine Portion je Frame: 160 ms bis zum Ergebnis, danach ein schneller Lauf.
    for (let i = 0; i < (starts.length === 1 ? 8 : 0); i++) yield;
    fertig.push(zeit);
    return { punkt: u.flaeche.position.clone(), quelle: { source: 'mesh', layerId: 'modell' } };
  });
  let cpu = 0;
  const now = vi.spyOn(performance, 'now').mockImplementation(() => cpu += 3);
  try {
    u.zielen(u.flaeche.position); u.taste.pressed = true;
    for (; zeit <= 1100; zeit += 20) u.bild(zeit);
    expect(fertig[0]! - starts[0]!).toBe(160);
    expect(starts[1]! - fertig[0]!).toBe(40);
    expect(u.scene.getObjectByName('scanview-xr-messwert')?.userData.text).toContain('1 Punkte');
  } finally { now.mockRestore(); suche.mockRestore(); u.bedienung.ende(); }
});
