// 2D-Ansichten (experimentell): Leser für `ansichten2d.json` neben project.json (formatVersion 1, vom Import
// geschrieben, scanview_import/ansicht2d.py). Reines Modul ohne DOM (Vitest). Dem Deskriptor wird nichts
// blind geglaubt: Die Kachel-URL baut der Viewer selbst aus id und Format (nie die Zeichenkette aus der Datei),
// Zahlen müssen endlich und positiv sein, `resolutions` muss zur Bildgröße passen. Ungültige Blätter fallen
// einzeln weg (Zähler `verworfen`), ein falsches Format der ganzen Datei ist ein Fehler. Dieselbe Regel prüft der
// Server (server/src/scanview_server/ansichten2d.py, `blatt`) für den Link der Projektkarte und `paket_lesen`.

export const DESKRIPTOR = 'ansichten2d.json';
export const ORDNER = 'ansichten2d';
/** Kachelordner je Art: Orthofotos getrennt, die Plattform legt `orthofotos/` hinter die Freigabe (F20). */
export const ORDNER_JE_ART = { plan: ORDNER, orthophoto: 'orthofotos' } as const;
export const KACHEL = 256;
/** Wie der Server (paket.py): höchstens so viele Blätter je Paket. */
export const MAX_BLAETTER = 500;
/** Obergrenze der Stufen: 2^30 Pixel Bildfläche (Import-Grenze) → lange Kante < 2^30 → höchstens 23 Stufen. */
export const MAX_STUFEN = 32;

const ID_RE = /^[a-z0-9][a-z0-9_-]{0,63}$/;
const FORMATE = ['webp', 'jpg', 'png'] as const;
export type KachelFormat = (typeof FORMATE)[number];
export type Art = 'orthophoto' | 'plan';

export interface Blatt {
  id: string;
  titel: string;
  art: Art;
  breitePx: number;
  hoehePx: number;
  /** Quellpixel je Kachelpixel, z = 0 (gröbste Stufe) zuerst — geht unverändert ins OpenLayers-TileGrid. */
  aufloesungen: number[];
  format: KachelFormat;
  /** Bildpixel je Meter, oder null (kein Maßstab hinterlegt). */
  pxProM: number | null;
  /** Herkunft des Maßstabs: Planmaßstab mit Scanauflösung (nominal) oder nur der px/m-Wert. */
  massstab: { n: number; dpi: number } | null;
  /** Georeferenz liegt vor (vorgesehen für 1.1); ohne sie ist jedes Maß ein Modellmaß. */
  georeferenziert: boolean;
}

export interface Deskriptor {
  blaetter: Blatt[];
  verworfen: number;
}

export class DeskriptorFehler extends Error {}

const istObjekt = (x: unknown): x is Record<string, unknown> => typeof x === 'object' && x !== null && !Array.isArray(x);
const ganzPositiv = (x: unknown): x is number => typeof x === 'number' && Number.isSafeInteger(x) && x > 0;
const positiv = (x: unknown): x is number => typeof x === 'number' && Number.isFinite(x) && x > 0;

/** Stufen wie der Import (ansicht2d.stufen): bis die lange Kante auf z = 0 höchstens eine Kachel füllt. */
export function stufen(breite: number, hoehe: number): number {
  let n = 1;
  const lang = Math.max(breite, hoehe);
  while (lang > KACHEL * 2 ** (n - 1) && n <= MAX_STUFEN) n++;
  return n;
}

function blatt(v: unknown): Blatt | null {
  if (!istObjekt(v)) return null;
  const { id, title, kind, widthPx, heightPx, tiles, pxPerM, scale, georef } = v;
  if (typeof id !== 'string' || !ID_RE.test(id)) return null;
  if (typeof title !== 'string' || title.trim().length === 0 || title.length > 200) return null;
  if (kind !== 'orthophoto' && kind !== 'plan') return null;
  if (!ganzPositiv(widthPx) || !ganzPositiv(heightPx)) return null;
  if (!istObjekt(tiles) || tiles.scheme !== 'xyz-pixel' || tiles.tileSizePx !== KACHEL) return null;
  const format = tiles.format;
  if (typeof format !== 'string' || !(FORMATE as readonly string[]).includes(format)) return null;
  const levels = tiles.levels;
  if (!ganzPositiv(levels) || levels > MAX_STUFEN || levels !== stufen(widthPx, heightPx)) return null;
  if (!ganzPositiv(tiles.count)) return null;
  const res = tiles.resolutions;
  if (!Array.isArray(res) || res.length !== levels) return null;
  // Genau 2^(n-1-z): Das Raster gehört zur Bildgröße; abweichende Werte würden Kacheln an falsche Stellen legen.
  if (!res.every((r, z) => r === 2 ** (levels - 1 - z))) return null;
  let massstab: Blatt['massstab'] = null;
  if (scale !== null && scale !== undefined) {
    if (!istObjekt(scale) || !positiv(scale.denominator) || !positiv(scale.dpi)) return null;
    massstab = { n: scale.denominator, dpi: scale.dpi };
  }
  let pxProM: number | null = null;
  if (pxPerM !== null && pxPerM !== undefined) {
    if (!positiv(pxPerM)) return null;
    pxProM = pxPerM;
  } else if (massstab) {
    pxProM = massstab.dpi / 0.0254 / massstab.n;
  }
  return {
    id, titel: title.trim(), art: kind, breitePx: widthPx, hoehePx: heightPx,
    aufloesungen: res as number[], format: format as KachelFormat, pxProM, massstab,
    georeferenziert: georef !== null && georef !== undefined,
  };
}

/** Prüft und übersetzt den Deskriptor. Wirft DeskriptorFehler, wenn die Datei nicht formatVersion 1 ist. */
export function leseDeskriptor(roh: unknown): Deskriptor {
  if (!istObjekt(roh) || roh.formatVersion !== 1 || !Array.isArray(roh.views))
    throw new DeskriptorFehler('Unbekanntes Format der 2D-Ansichten (erwartet formatVersion 1 mit views).');
  const blaetter: Blatt[] = [];
  const ids = new Set<string>();
  let verworfen = 0;
  for (const v of roh.views.slice(0, MAX_BLAETTER)) {
    const b = blatt(v);
    if (!b || ids.has(b.id)) { verworfen++; continue; }
    ids.add(b.id);
    blaetter.push(b);
  }
  verworfen += Math.max(0, roh.views.length - MAX_BLAETTER);
  return { blaetter, verworfen };
}

/** Kachel-URL-Vorlage für ol/source/XYZ, relativ zum Paket; nur aus geprüften Feldern gebaut (Ordner aus der Art). */
export function kachelVorlage(paketBasis: string, b: Blatt): string {
  return `${paketBasis}${ORDNER_JE_ART[b.art]}/${b.id}/{z}/{x}/{y}.${b.format}`;
}

/** Orthofoto, das die Rolle laut Server nicht laden darf (Freigabe F20, `orthofotos_sichtbar: false`). Unbekannt
 *  (Antwort fehlt) zählt nicht als gesperrt: Der Server sperrt die Kacheln ohnehin, die Seite meldet dann Kachelfehler. */
export function nichtFreigegeben(b: Blatt, orthofotosSichtbar: boolean | undefined): boolean {
  return b.art === 'orthophoto' && orthofotosSichtbar === false;
}

export function artText(a: Art): string {
  return a === 'orthophoto' ? 'Orthofoto' : 'Plan';
}
