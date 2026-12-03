// Materialien der gekachelten Meshes. GLTFLoader liefert PBR-Materialien, die ohne Szenenlicht schwarz bleiben;
// die GLB-Meshes (meshLayer.ts) zeichnen unbeleuchtet (MeshBasicMaterial, nur Textur/Farbe). Hier dasselbe für jede
// geladene Kachel — und dieselbe Darstellung wie bei Mesh-Ebenen: Fläche (Textur/Grau/Normalen/Aus), Schattierung,
// Drahtgitter, mit Live-Sonne beleuchtet und mit präzisen Schattenkoordinaten (sonneSchatten.ts).
//   - Die Variante wählt materialWahl (meshMath.ts), wie bei Meshes. Kacheln ohne Normalen schattieren flach im Shader;
//     nachgerechnete Normalen kosteten bei 20 Mio. Dreiecken je Kachel Zeit und Speicher.
//   - Ersatzmaterialien gehören dieser Klasse: zurück auf die unbeleuchtete Textur gibt alle anderen Varianten frei, das
//     Entsorgen der Kachel (dispose-model) alle. Texturen und Originalgeometrie entsorgt der Renderer.
//   - Drahtgitter: LineSegments als Kind des Kachelnetzes, teilt dessen Positionen, eigener Uint32-Linienindex
//     (drahtIndex), ein Linienmaterial für die ganze Ebene. Nie raycastbar, wirft keinen Schatten. Nur für Kacheln, die
//     der Renderer gerade zeigt (sichtbarkeit, Ereignis tile-visibility-change): Kacheln, die nur im LRU-Speicher liegen,
//     tragen keine Linien; beim Ausblenden gehen sie, beim Einblenden entstehen sie neu.
import { BufferAttribute, BufferGeometry, LineBasicMaterial, LineSegments, Mesh, MeshBasicMaterial, MeshLambertMaterial,
  MeshNormalMaterial } from 'three';
import type { Material, Object3D, Plane } from 'three';
import { DRAHT_DECKKRAFT, DRAHT_FARBE, drahtIndex, GRAU, materialWahl } from './meshMath';
import type { MeshFlaeche } from './meshMath';
import { sonnenMaterial } from './sonneSchatten';
import type { SchattenUniform } from './sonneSchatten';

/** Felder, die ein glTF-Material (PBR, Basic, Lambert) für die Ersatzmaterialien hergibt. */
type Quelle = Material & { map?: MeshBasicMaterial['map']; color?: MeshBasicMaterial['color']; vertexColors?: boolean; alphaTest: number };

export interface KachelZustand { planes: Plane[] | null; opacity: number }
export interface KachelDarstellung { flaeche: MeshFlaeche; schattiert: boolean; draht: boolean }

/** three typisiert `instanceof Mesh` als Mesh<any>; der Wächter gibt die tatsächlichen Typen zurück. */
export const istMesh = (o: Object3D): o is Mesh<BufferGeometry, Material | Material[]> => o instanceof Mesh;
const materialsOf = (m: Mesh<BufferGeometry, Material | Material[]>): Material[] => Array.isArray(m.material) ? m.material : [m.material as Material];
type KachelNetz = Mesh<BufferGeometry, Material | Material[]>;

export class KachelMaterialien {
  private sonne: SchattenUniform | null = null;
  private darstellung: KachelDarstellung = { flaeche: 'textur', schattiert: false, draht: false };
  private readonly original = new WeakMap<Object3D, Material[]>();
  /** Varianten je Originalmaterial, Schlüssel aus materialWahl. */
  private readonly je = new WeakMap<Material, Map<string, Material>>();
  private readonly linien = new WeakMap<Object3D, LineSegments>();
  /** Kachelszenen, die der Renderer gerade zeigt; nur sie tragen ein Drahtgitter. */
  private readonly sichtbar = new WeakSet<Object3D>();
  private linienBytes = 0;
  /** Ein Linienmaterial für alle Kacheln. Giro3D führt Deckkraft und Schnittebenen über `originalOpacity` mit. */
  readonly drahtMaterial = new LineBasicMaterial({ color: DRAHT_FARBE, transparent: true, depthWrite: false, opacity: DRAHT_DECKKRAFT });
  constructor(private readonly zustand: () => KachelZustand) {
    this.drahtMaterial.userData.originalOpacity = DRAHT_DECKKRAFT;
  }

  get mitSonne(): boolean { return this.sonne !== null; }
  get flaeche(): MeshFlaeche { return this.darstellung.flaeche; }
  get schattiert(): boolean { return this.darstellung.schattiert; }
  get draht(): boolean { return this.darstellung.draht; }
  /** Grafikspeicher der Drahtgitter-Linienindizes (die Positionen teilen sie mit den Kachelnetzen). */
  get drahtBytes(): number { return this.linienBytes; }

  /** Neu geladene Kachel: Originalmaterialien merken und durch die gerade passenden ersetzen. */
  uebernehmen(szene: Object3D): void {
    const netze: KachelNetz[] = [];
    szene.traverse((o) => { if (istMesh(o)) netze.push(o); });
    const mitDraht = this.darstellung.draht && this.sichtbar.has(szene);
    for (const o of netze) {
      if (!this.original.has(o)) this.original.set(o, materialsOf(o));
      this.zuweisen(o, mitDraht);
    }
  }

  /** Renderer zeigt die Kachel bzw. nicht mehr: Drahtgitter dazu bauen bzw. freigeben (nur bei eingeschaltetem). */
  sichtbarkeit(szene: Object3D, an: boolean): void {
    if (an) this.sichtbar.add(szene); else this.sichtbar.delete(szene);
    if (!this.darstellung.draht) return;
    const netze: KachelNetz[] = [];
    szene.traverse((o) => { if (istMesh(o) && this.original.has(o)) netze.push(o); });
    for (const o of netze) if (an) this.drahtDran(o); else this.drahtWeg(o);
  }

  /** Sonne an/aus: alle gehaltenen Kacheln neu zuweisen. */
  setSonne(s: SchattenUniform | null, szenen: Iterable<Object3D>): void {
    this.sonne = s;
    for (const szene of szenen) this.uebernehmen(szene);
  }

  /** Fläche, Schattierung, Drahtgitter: alle gehaltenen Kacheln neu zuweisen; nachgeladene übernehmen es beim Laden. */
  setDarstellung(d: Partial<KachelDarstellung>, szenen: Iterable<Object3D>): void {
    this.darstellung = { ...this.darstellung, ...d };
    for (const szene of szenen) this.uebernehmen(szene);
  }

  /** Sichtbares Material neu mit Schnittebenen/Deckkraft versehen (nach Änderung am Entity). */
  auffrischen(szene: Object3D): void {
    szene.traverse((o) => { if (istMesh(o)) for (const m of materialsOf(o)) this.einstellen(m, this.quelleVon(m)); });
    this.drahtEinstellen();
  }

  /** Kachel wird entsorgt: Originale, Ersatzmaterialien und Drahtgitter freigeben (die Texturen entsorgt der Renderer). */
  verwerfen(szene: Object3D): void {
    const netze: KachelNetz[] = [];
    szene.traverse((o) => { if (istMesh(o)) netze.push(o); });
    this.sichtbar.delete(szene);
    for (const o of netze) {
      this.drahtWeg(o);
      for (const orig of this.original.get(o) ?? []) {
        for (const v of this.je.get(orig)?.values() ?? []) v.dispose();
        orig.dispose();
        this.je.delete(orig);
      }
      for (const m of materialsOf(o)) m.dispose();
      this.original.delete(o);
    }
  }

  /** Ebene wird entsorgt: das gemeinsame Linienmaterial (die Kacheln selbst gehen über verwerfen). */
  dispose(): void { this.drahtMaterial.dispose(); }

  private quelleVon(m: Material): Material | undefined {
    return m.userData.kachelOriginal as Material | undefined;
  }

  private variante(orig: Material, flach: boolean): Material {
    const q = orig as Quelle;
    const wahl = materialWahl({ flaeche: this.darstellung.flaeche, schattiert: this.darstellung.schattiert, sonne: this.sonne !== null, flach });
    let varianten = this.je.get(orig);
    if (!varianten) { varianten = new Map(); this.je.set(orig, varianten); }
    // Zurück auf das Original: übrige Varianten freigeben. Unabhängig von `flach` — alle Netze, die dieses Original
    // teilen, bekommen im selben Durchlauf ebenfalls `basis`.
    if (wahl.art === 'basis') for (const [k, v] of varianten) if (k !== 'basis') { v.dispose(); varianten.delete(k); }
    let m = varianten.get(wahl.schluessel);
    // Sonnenvarianten hängen am Uniform; ein neues Uniform (neue Sonne) braucht einen neu gepatchten Shader.
    if (m && wahl.sonne && m.userData.kachelSonne !== this.sonne) { m.dispose(); varianten.delete(wahl.schluessel); m = undefined; }
    if (!m) {
      const farbe = { map: q.map ?? null, color: q.color, vertexColors: !!q.vertexColors && !q.map };
      const seite = { side: q.side, alphaTest: q.alphaTest };
      if (wahl.art === 'basis') m = new MeshBasicMaterial({ ...farbe, ...seite });
      else if (wahl.art === 'licht') m = new MeshLambertMaterial({ ...farbe, ...seite, flatShading: flach });
      else if (wahl.art === 'grau') m = new MeshLambertMaterial({ color: GRAU, ...seite, flatShading: flach });
      else m = new MeshNormalMaterial({ side: q.side, flatShading: flach });
      if (wahl.sonne && this.sonne) { sonnenMaterial(m, this.sonne); m.userData.kachelSonne = this.sonne; }
      m.userData.kachelOriginal = orig;
      varianten.set(wahl.schluessel, m);
    }
    return m;
  }

  private zuweisen(o: KachelNetz, mitDraht: boolean): void {
    const flach = !o.geometry.attributes.normal;
    const neu = (this.original.get(o) ?? []).map((orig) => {
      const m = this.variante(orig, flach);
      this.einstellen(m, orig);
      return m;
    });
    // Ein Array ohne geometry.groups zeichnet und raycastet in three.js nichts (siehe meshLayer.apply).
    o.material = neu.length === 1 && o.geometry.groups.length === 0 ? neu[0]! : neu;
    o.castShadow = o.receiveShadow = this.sonne !== null;
    if (mitDraht) this.drahtDran(o); else this.drahtWeg(o);
  }

  private drahtDran(o: KachelNetz): void {
    const vorhanden = this.linien.get(o);
    // Giro3D setzt castShadow beim Umschalten der Sonne auf jedes Objekt der Kachel, auch auf die Linien.
    if (vorhanden) { vorhanden.castShadow = vorhanden.receiveShadow = false; return; }
    const pos = o.geometry.attributes.position;
    if (!pos) return;
    const g = new BufferGeometry();
    g.setAttribute('position', pos);
    const index = drahtIndex(o.geometry.index?.array ?? null, pos.count);
    g.setIndex(new BufferAttribute(index, 1));
    const linie = new LineSegments(g, this.drahtMaterial); linie.name = 'scanview-kachel-draht';
    linie.raycast = () => undefined; // Messen und Verdecken laufen über die Fläche (bzw. den Blattabruf), nie über Linien.
    o.add(linie); this.linien.set(o, linie); this.linienBytes += index.byteLength;
    this.drahtEinstellen();
  }

  private drahtWeg(o: Object3D): void {
    const linie = this.linien.get(o);
    if (!linie) return;
    this.linienBytes -= (linie.geometry.index?.array.byteLength ?? 0);
    // Positionen gehören dem Kachelnetz: vor dispose() lösen, sonst löscht three.js auch dessen GPU-Puffer.
    linie.removeFromParent(); linie.geometry.deleteAttribute('position'); linie.geometry.dispose();
    this.linien.delete(o);
  }

  private drahtEinstellen(): void {
    const z = this.zustand(); const m = this.drahtMaterial;
    m.clippingPlanes = z.planes; m.opacity = DRAHT_DECKKRAFT * z.opacity;
  }

  private einstellen(m: Material, orig: Material | undefined): void {
    const z = this.zustand();
    // Dieselben Felder wie Giro3D Tiles3D.setupMaterial: Schnittebenen des Entity, Deckkraft × Ausgangsdeckkraft.
    m.clippingPlanes = z.planes;
    const ausgang = orig ? (orig.userData.originalOpacity as number | undefined) ?? orig.opacity : 1;
    m.userData.originalOpacity = ausgang;
    const deckkraft = z.opacity * ausgang;
    const transparent = deckkraft < 1;
    m.opacity = deckkraft;
    if (m.transparent !== transparent) { m.transparent = transparent; m.needsUpdate = true; }
    // „Aus“ zeigt nur das Drahtgitter; ausgeblendetes Material zählt weder als gezeichnet noch als verdeckend.
    m.visible = this.darstellung.flaeche !== 'aus';
    // Drahtgitter liegt sonst in derselben Tiefe wie die Fläche und flimmert (Z-Fighting).
    m.polygonOffset = this.darstellung.draht; m.polygonOffsetFactor = 1; m.polygonOffsetUnits = 1;
  }
}
