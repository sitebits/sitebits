import { beobachteObjektBild } from './objektBild';
// Gekachelte Mesh-Ebene (3D Tiles 1.1): Giro3D-Tiles3D-Entity im Paketrahmen.
//   - Darstellung: Renderer (3d-tiles-renderer) wählt Kacheln nach Bildfehler (errorTarget) und hält sie in einem
//     LRU-Speicher; Budget und Handy-Stufe stehen in geraet.ts.
//   - Messen: nicht über das, was der Renderer gerade hält, sondern über den Blattabruf (tilesPick/tilesBlatt).
//   - Ausgeliefert wird nur vom eigenen Ursprung: Decoder (KTX2/Basis, Meshopt) kommen aus `<wasm>/…`, nicht von
//     unpkg (Giro3D-Vorgabe); Draco gehört nicht zum Vertrag, sein Pfad zeigt ins Leere statt ins Netz.
//   - Kein Verfeinern über den Renderer erzwungen (REPLACE wartet auf alle Geschwister, im Spike unzuverlässig).
//   - Darstellung wie bei Mesh-Ebenen (Fläche, Schattierung, Drahtgitter) über KachelMaterialien; das Drahtgitter
//     entsteht nur für gezeigte Kacheln und zählt beim Renderer nicht mit, deshalb gibt die LRU-Grenze ihm Platz ab
//     (lruGrenzen in tilesMath.ts). Gemeldet wird erst, was nach der Räumung noch über dem Budget liegt
//     (drahtUeberBudget, geprüft nach jedem update() des Renderers).
//   - Ausgeblendet lädt die Ebene keine Kacheln (tileset.json für die Vertragsprüfung schon): beim Start ausgeblendet
//     meldet sie sich erst beim ersten Einblenden bei Giro3D an (dessen `add` lädt sofort Wurzel und erste Ebene), beim
//     Ausblenden bricht sie wartende und laufende Abrufe ab (Giro3D ruft den Renderer dann nicht mehr auf, dessen
//     Warteschlange liefe sonst weiter).
import type { Plane } from 'three';
import { Matrix4 } from 'three';
import type { BufferGeometry, Material, Mesh, Object3D } from 'three';
import Tiles3D from '@giro3d/giro3d/entities/Tiles3D.js';
import type Instance from '@giro3d/giro3d/core/Instance.js';
import type { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';
import type { KTX2Loader } from 'three/examples/jsm/loaders/KTX2Loader.js';
import { GRENZEN, kachelBudget } from './geraet';
import type { Grenzen, KachelBudget } from './geraet';
import { kachelAbrufeAbbrechen, KachelLadestand } from './kachelAbruf';
import type { KachelAbruf } from './kachelAbruf';
import { ktx2EingebettetPlugin } from './ktx2Eingebettet';
import { istMesh, KachelMaterialien } from './kachelMaterial';
import type { MeshHandle } from './layers';
import { lichtAnmelden } from './meshLayer';
import type { MeshFlaeche } from './meshMath';
import type { Vec3, TilesLayer } from './manifest';
import { resolveUrl } from './manifest';
import type { SchattenUniform } from './sonneSchatten';
import { BlattSpeicher, holeBytes } from './tilesBlatt';
import type { LadeBytes } from './tilesBlatt';
import type { KachelMessEbene } from './tilesPick';
import { drahtUeberBudget, lruGrenzen, pruefeCrs, pruefeLage, pruefeTileset, TilesetFehler } from './tilesMath';
import type { LruStand, Tileset, TilesKnoten } from './tilesMath';

/** Wartezeit auf die Wurzelkachel (Giro3D `add` wartet darauf); danach gilt die Ebene als nicht ladbar. */
export const WURZEL_TIMEOUT_MS = 30_000;
export interface KachelStatistik {
  geladen: number; sichtbar: number; sichtbareDreiecke: number; lruBytes: number; lruObjekte: number;
  blaetterGeladen: number; blattBytes: number; laedt: boolean;
  /** Drahtgitter-Linienindizes [Byte] und die dafür verkleinerte LRU-Obergrenze. */
  drahtBytes: number; lruGrenze: number;
}

export interface TilesLayerHandle extends MeshHandle, KachelMessEbene {
  readonly kind: 'mesh-tiles';
  readonly failure: string | null;
  readonly worldBox: [Vec3, Vec3] | null;
  readonly clippingPlaneCounts: number[];
  readonly budget: KachelBudget;
  readonly shading: boolean;
  readonly flaeche: MeshFlaeche;
  readonly draht: boolean;
  setShading(on: boolean): void;
  setFlaeche(f: MeshFlaeche): void;
  /** Drahtgitter über der Fläche (bei Fläche „aus“ allein). 24 Byte je geladenem Dreieck, auf Kosten des LRU. */
  setDraht(on: boolean): void;
  setClippingPlanes(planes: Plane[]): void;
  setPanoramaOverlay(alpha: number): void;
  /** Live-Sonne (sonne.ts): beleuchtet, wirft und empfängt Schatten. null = aus. */
  setSonne(s: SchattenUniform | null): void;
  statistik(): KachelStatistik;
  dispose(): void;
  onChange(cb: () => void): void;
}

type KachelMesh = Mesh<BufferGeometry, Material | Material[]>;
const dreieckeVon = (m: KachelMesh): number => Math.floor((m.geometry.index?.count ?? m.geometry.attributes.position?.count ?? 0) / 3);

/** Absolute Adresse relativ zur Seite (Ursprung des Viewers); `resolveUrl` hängt relative Pfade an die Paketbasis. */
const absolut = (u: string): string => new URL(u, location.href).href;

export async function createTilesLayer(o: {
  instance: Instance; layer: TilesLayer; frameWkt: string | null; pkgBase: string; wasmBase: string;
  erstesBild?: () => void;
  notify: (text: string) => void; grenzen?: Grenzen; lade?: LadeBytes;
  /** Startsichtbarkeit (ly= bzw. Startebenen); ausgeblendet lädt die Ebene bis zum ersten Einblenden keine Kachel. */
  sichtbar?: boolean;
}): Promise<TilesLayerHandle> {
  const { instance, layer, notify } = o;
  const budget = kachelBudget(o.grenzen ?? GRENZEN);
  const url = absolut(resolveUrl(o.pkgBase, layer.url));
  // 1. Vertrag prüfen, bevor irgendetwas geladen wird: Rahmen, Hierarchie, Lage.
  const antwort = await fetch(url, { credentials: 'same-origin' });
  if (!antwort.ok) { void antwort.body?.cancel().catch(() => undefined); throw new TilesetFehler(`tileset.json: HTTP ${antwort.status}`); }
  const tileset: Tileset = pruefeTileset(await antwort.json(), { crs: layer.crs, heightSystem: layer.heightSystem }, new Matrix4());
  pruefeCrs(layer.crs, o.frameWkt);
  pruefeLage(tileset.weltBox, layer.boundsWorld);
  if (tileset.wurzel.uri === null) throw new TilesetFehler('tileset.json: Wurzelkachel ohne Inhalt wird nicht unterstützt.');

  const basis = new URL('.', url).href;
  const wasm = absolut(o.wasmBase);
  const ent = new Tiles3D({
    url, errorTarget: budget.errorTarget,
    // Eigener Ursprung statt unpkg.com (CSP/Egress). Draco ist nicht Teil des Vertrags: kein Decoder ausgeliefert.
    dracoDecoderPath: `${wasm}draco/`, ktx2DecoderPath: `${wasm}basis/`,
  });
  const tiles = ent.tiles;
  tiles.lruCache.maxBytesSize = budget.maxBytes; tiles.lruCache.minBytesSize = budget.minBytes;
  // Objektgrenze (Renderer-Vorgabe 8000 = Standard); höhere Qualitätsstufen ziehen sie mit dem Bytebudget mit.
  tiles.lruCache.maxSize = budget.maxObjekte;
  // Eingebettete KTX2-Texturen ohne blob:-URL (die CSP erlaubt sie nicht), wie bei den GLB-Meshes.
  const gltf = tiles.manager.getHandler('kachel.glb') as GLTFLoader | null;
  const ktx2 = (gltf as unknown as { ktx2Loader?: KTX2Loader | null } | null)?.ktx2Loader;
  if (gltf && ktx2) gltf.register(ktx2EingebettetPlugin(ktx2));

  const material = new KachelMaterialien(() => ({ planes: ent.clippingPlanes, opacity: ent.opacity }));
  const listeners: (() => void)[] = [];
  const geladen = new Set<Object3D>();
  let fehlerGemeldet = false; let disposed = false;
  const changed = (): void => { instance.notifyChange(ent); listeners.forEach((cb) => cb()); };
  // Drahtgitter liegt außerhalb der Renderer-Rechnung: die LRU-Grenze gibt ihm seinen Platz ab, sobald sich die
  // Linienbytes ändern. Räumen tut der Renderer erst nach seinem update(); geprüft wird darum nach dem update(), und
  // zwar, was nach der Räumung bleibt (drahtUeberBudget). Gemeldet einmal je Einschalten.
  let ueberGemeldet = false;
  const lruStand = (): LruStand => tiles.lruCache as unknown as LruStand;
  const lruNachfuehren = (): void => {
    const g = lruGrenzen(budget, material.drahtBytes);
    tiles.lruCache.maxBytesSize = g.max; tiles.lruCache.minBytesSize = g.min;
  };
  const budgetPruefen = (): void => {
    if (ueberGemeldet || !material.draht) return;
    if (drahtUeberBudget(lruStand(), tiles.lruCache.maxBytesSize, material.drahtBytes, budget.maxBytes)) {
      ueberGemeldet = true; notify(`Gekachelte Ebene ${layer.title}: Drahtgitter überschreitet das Grafikbudget`);
    }
  };
  const ladestand = new KachelLadestand();
  tiles.addEventListener('load-model', (e) => { geladen.add(e.scene); material.uebernehmen(e.scene); });
  tiles.addEventListener('dispose-model', (e) => { geladen.delete(e.scene); material.verwerfen(e.scene); if (material.draht) lruNachfuehren(); });
  // Linien nur für gezeigte Kacheln (KachelMaterialien.sichtbarkeit); disposeTile meldet vor dispose-model „unsichtbar“.
  tiles.addEventListener('tile-visibility-change', (e) => {
    const szene = e.scene as Object3D | null | undefined;
    if (!szene) return;
    material.sichtbarkeit(szene, e.visible);
    if (material.draht) lruNachfuehren();
  });
  tiles.addEventListener('update-after', () => { ladestand.aktualisiert(); budgetPruefen(); });
  tiles.addEventListener('load-error', (e) => {
    if (disposed || fehlerGemeldet) return;
    fehlerGemeldet = true; notify(`Gekachelte Ebene ${layer.title}: Kachel nicht ladbar – Ansicht unvollständig`);
    console.warn('Kachel nicht ladbar', e.url, e.error);
  });

  // Giro3D `add` wartet auf die erste Kachel; hängt der Server, darf der Start nicht ewig stehen. Einmal je Ebene.
  const bildAbbauen = beobachteObjektBild(instance, ent.object3d, o.erstesBild);
  let anmeldung: Promise<void> | null = null;
  let anmeldeFehler = false; let angemeldet = false;
  /** Seit dem letzten Einblenden abgebrochene Abrufe (der Renderer fordert sie erst im nächsten update() neu an). */
  let abgebrochen = 0;
  const anmelden = (): Promise<void> => anmeldung ??= (async () => {
    let timer: ReturnType<typeof setTimeout> | undefined;
    ladestand.anmeldungLaeuft(true);
    try {
      await Promise.race([instance.add(ent), new Promise<never>((_, nein) => {
        timer = setTimeout(() => nein(new Error('Wurzelkachel nicht rechtzeitig geladen')), WURZEL_TIMEOUT_MS);
      })]);
    } catch (e) { bildAbbauen(); anmeldeFehler = true; try { instance.remove(ent); } catch { /* war nie angemeldet */ } ent.dispose(); throw e; }
    finally { clearTimeout(timer); ladestand.anmeldungLaeuft(false); }
    angemeldet = true;
    // Während des Anmeldens ausgeblendet oder abgebaut: Giro3D hat nach der Wurzel schon weitere Kacheln angefordert.
    if (disposed) { try { instance.remove(ent); } catch { /* schon entfernt */ } ent.dispose(); }
    else if (!ent.visible) abgebrochen += kachelAbrufeAbbrechen(tiles as unknown as KachelAbruf);
  })();
  const startSichtbar = o.sichtbar ?? true;
  ent.visible = startSichtbar;

  const blaetter = new BlattSpeicher({ lade: o.lade ?? holeBytes });
  let desiredVisible = startSichtbar; let overlay = 0;
  /** Sichtbarkeit der Entity setzen; beim Wechsel auf unsichtbar laufende Abrufe abbrechen, beim ersten Einblenden
   *  einer ausgeblendet gestarteten Ebene bei Giro3D anmelden. */
  const zeigen = (sichtbar: boolean): void => {
    if (anmeldeFehler || disposed) return;
    if (ent.visible !== sichtbar) {
      ent.visible = sichtbar;
      if (!sichtbar && angemeldet) abgebrochen += kachelAbrufeAbbrechen(tiles as unknown as KachelAbruf);
      if (sichtbar) {
        const gezeigt = (tiles as unknown as { visibleTiles: ReadonlySet<unknown> }).visibleTiles.size;
        ladestand.eingeblendet(abgebrochen > 0 || gezeigt === 0); abgebrochen = 0;
      }
      changed();
    }
    if (sichtbar && !anmeldung) {
      anmelden().then(() => { if (!disposed) changed(); }, (e: unknown) => {
        if (disposed) return;
        ent.visible = false; // abgebaut: Register zeigt die Ebene nicht weiter als sichtbar
        notify(`Gekachelte Ebene ${layer.title} nicht ladbar: ${e instanceof Error ? e.message : String(e)}`);
        listeners.forEach((cb) => cb());
      });
    }
  };
  const gezeichnet = (): KachelMesh[] => {
    const meshes: KachelMesh[] = [];
    if (!ent.visible || ent.opacity <= 0) return meshes;
    tiles.group.traverseVisible((obj) => {
      if (!istMesh(obj)) return;
      const m = Array.isArray(obj.material) ? obj.material : [obj.material];
      if (m.some((x) => x.visible)) meshes.push(obj);
    });
    return meshes;
  };
  const weltBox: [Vec3, Vec3] = tileset.weltBox;
  // Grau und Schattierung brauchen Licht: dieselbe Lichtgruppe wie die Mesh-Ebenen (Richtung hängt nicht von der Lage ab).
  const licht = lichtAnmelden(instance, weltBox[0].map((x, i) => (x + weltBox[1][i]!) / 2) as Vec3);
  const lichtSetzen = (): void => licht.schattiert(material.schattiert || material.flaeche === 'grau');
  const handle: TilesLayerHandle = {
    kind: 'mesh-tiles', id: layer.id, tileset, blaetter, budget,
    get disabled() { return disposed || anmeldeFehler; },
    get failure() { return anmeldeFehler ? 'nicht-ladbar' : fehlerGemeldet ? 'load-error' : null; },
    get visible() { return ent.visible; },
    get opacity() { return ent.opacity; },
    get worldBox() { return weltBox; },
    get shading() { return material.schattiert; }, get flaeche() { return material.flaeche; }, get draht() { return material.draht; },
    get occluderMeshes() { return gezeichnet(); },
    get clippingPlaneCounts() {
      const counts: number[] = [];
      for (const m of gezeichnet()) for (const x of Array.isArray(m.material) ? m.material : [m.material]) counts.push(x.clippingPlanes?.length ?? 0);
      return counts;
    },
    blattUrl(k: TilesKnoten): string { return new URL(k.uri!, basis).href; },
    setVisible(on) { desiredVisible = on; zeigen(on && overlay < 1); },
    setPanoramaOverlay(alpha) { overlay = alpha; zeigen(desiredVisible && overlay < 1); },
    setOpacity(x) { ent.opacity = Math.max(0, Math.min(1, x)); for (const s of geladen) material.auffrischen(s); changed(); },
    setClippingPlanes(planes) {
      ent.clippingPlanes = planes; for (const s of geladen) material.auffrischen(s); changed();
    },
    setSonne(s) {
      if (s === null && !material.mitSonne) return;
      // Tiles3D setzt castShadow/receiveShadow auch auf später geladene Kacheln — und auf jedes Kind, also vor dem
      // Neuzuweisen, das die Drahtgitter-Linien wieder schattenfrei stellt.
      ent.castShadow = ent.receiveShadow = s !== null;
      material.setSonne(s, geladen); licht.sonne(s !== null);
      changed();
    },
    setShading(on) {
      if (material.schattiert === on) return;
      material.setDarstellung({ schattiert: on }, geladen); lichtSetzen(); changed();
    },
    setFlaeche(f) {
      if (material.flaeche === f) return;
      material.setDarstellung({ flaeche: f }, geladen); lichtSetzen(); changed();
    },
    setDraht(on) {
      if (material.draht === on) return;
      // Die Prüfung folgt nach dem nächsten update() (budgetPruefen), wenn der Renderer zur neuen Grenze geräumt hat.
      material.setDarstellung({ draht: on }, geladen); ueberGemeldet = false; lruNachfuehren(); changed();
    },
    statistik() {
      let sichtbar = 0, dreiecke = 0;
      for (const m of gezeichnet()) { sichtbar++; dreiecke += dreieckeVon(m); }
      const lru = tiles.lruCache as unknown as { itemSet: { size: number } };
      return { geladen: geladen.size, sichtbar, sichtbareDreiecke: dreiecke, lruBytes: lruStand().cachedBytes, lruObjekte: lru.itemSet.size,
        blaetterGeladen: blaetter.anzahl, blattBytes: blaetter.belegt, laedt: ladestand.laedt(ent.visible, ent.loading),
        drahtBytes: material.drahtBytes, lruGrenze: tiles.lruCache.maxBytesSize };
    },
    dispose() {
      bildAbbauen();
      if (disposed) return; disposed = true;
      // Eine laufende Anmeldung baut nach ihrem Ende selbst ab (anmelden), eine gescheiterte hat schon abgebaut.
      if (angemeldet) { try { instance.remove(ent); } catch { /* schon entfernt */ } ent.dispose(); }
      else if (!anmeldung) ent.dispose();
      material.dispose(); licht.abmelden(); blaetter.leeren(); geladen.clear();
      listeners.forEach((cb) => cb()); listeners.length = 0;
    },
    onChange(cb) { listeners.push(cb); },
  };
  // Die Wurzel lädt neben der Bedienoberfläche; zeigen() behandelt Fehler und meldet Änderungen.
  if (startSichtbar) zeigen(true);
  return handle;
}
