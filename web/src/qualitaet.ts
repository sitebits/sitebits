// Qualitätsstufe des Viewers: Sparsam, Standard, Hoch, Maximal. Standard ist die bisherige Wahl je Gerät
// (geraet.ts: DESKTOP oder TOUCH, dieselben Objekte) — ohne Zutun ändert sich nichts, außer den gemessenen parallelen
// RAD-Abrufen des Gaussian Splat (SplatGrenzen.abrufe). Die anderen Stufen setzen alle
// Budgets gemeinsam: Punktbudget und Verfeinerung der Wolke, Bildfehler und Speicher der 3D Tiles, Mesh- und
// Panoramaspeicher, Schattenkarte, Pixelverhältnis, Tiefenschattierung und (eigene Tabelle) Splat-/RAD-Budget.
//
// Wahl: `?q=` im Link (nur für diesen Aufruf, wie `?debug=`; nichts wird gespeichert) vor dem gespeicherten Wert
// (localStorage `sv-qualitaet`) vor Standard. Die Stufe wird beim Laden der Seite bestimmt, weil die Budgets beim
// Anlegen der Ebenen gelesen werden (Panorama sogar beim Import des Moduls); ein Wechsel lädt deshalb neu.
//
// Speicher: `navigator.deviceMemory` meldet Chrome gerundet und höchstens 8 (GB), Firefox und Safari gar nicht; fehlt
// der Wert, gilt am Desktop 8 und auf Touch-Geräten 4. Grafikspeicher lässt sich in WebGL nicht abfragen. Maximal
// skaliert deshalb mit diesem Wert und bleibt auf Touch-Geräten bei einem Viertel. Zusammen bleiben die Maximal-Budgets
// unter GESAMT_ANTEIL des angenommenen Speichers (maximalSumme); wo das nicht geht (schwaches Gerät) oder der Speicher
// unbekannt ist, warnt der Viewer (maximalWarnung). Harte WebGL-Grenzen (MAX_TEXTURE_SIZE, MAX_RENDERBUFFER_SIZE,
// MAX_VIEWPORT_DIMS) begrenzen an der Stelle, wo es einen Renderer gibt: sonne.ts (Schattenkarte), viewer.ts
// (Pixelverhältnis). Der Splat-Pager bleibt in jeder Stufe bei höchstens 256 Seiten, der WebGL2-Garantie.
//
// Alle Werte jenseits von Standard sind STARTWERTE, am Gerät nicht gemessen (docs/public/qualitaetsstufe.md); gemessen
// sind nur die parallelen RAD-Abrufe (abrufe).
import type { Grenzen } from './geraet';

const MIB = 2 ** 20;
const GIB = 2 ** 30;

export type Stufe = 'sparsam' | 'standard' | 'hoch' | 'maximal';
export const STUFEN: readonly Stufe[] = ['sparsam', 'standard', 'hoch', 'maximal'];
export const STUFE_NAME: Readonly<Record<Stufe, string>> = { sparsam: 'Sparsam', standard: 'Standard', hoch: 'Hoch', maximal: 'Maximal' };
export const STUFE_SCHLUESSEL = 'sv-qualitaet';

/** Schreibweisen im Link: deutsche Namen, Kurzformen und die englischen für Vorführungen (`q=max`). */
const ALIAS: Readonly<Record<string, Stufe>> = {
  sparsam: 'sparsam', spar: 'sparsam', min: 'sparsam', low: 'sparsam',
  standard: 'standard', std: 'standard', normal: 'standard',
  hoch: 'hoch', high: 'hoch',
  maximal: 'maximal', max: 'maximal', ultra: 'maximal',
};

/** Stufe aus einem Text (Link oder Speicher); unbekannt oder leer → null. */
export function stufeAus(wert: string | null | undefined): Stufe | null {
  if (typeof wert !== 'string') return null;
  return ALIAS[wert.trim().toLowerCase()] ?? null;
}

export interface StufenWahl { stufe: Stufe; quelle: 'link' | 'gespeichert' | 'vorgabe' }

/** `?q=` vor gespeichertem Wert vor Standard. Ein unbekannter Linkwert zählt nicht (dann gilt der Speicher). */
export function leseStufe(search: string, speicher: Pick<Storage, 'getItem'> | null): StufenWahl {
  const link = stufeAus(new URLSearchParams(search).get('q'));
  if (link) return { stufe: link, quelle: 'link' };
  let gespeichert: Stufe | null = null;
  try {
    gespeichert = stufeAus(speicher?.getItem(STUFE_SCHLUESSEL));
  } catch { /* gesperrter Browser-Speicher: Standard */ }
  return gespeichert ? { stufe: gespeichert, quelle: 'gespeichert' } : { stufe: 'standard', quelle: 'vorgabe' };
}

/** Stufe merken; Standard löscht den Eintrag (ein neues Gerät startet wieder mit seiner Vorgabe). false = nicht gespeichert. */
export function speichereStufe(stufe: Stufe, speicher: Pick<Storage, 'setItem' | 'removeItem'> | null): boolean {
  if (!speicher) return false;
  try {
    if (stufe === 'standard') speicher.removeItem(STUFE_SCHLUESSEL);
    else speicher.setItem(STUFE_SCHLUESSEL, stufe);
    return true;
  } catch {
    return false;
  }
}

/** Suchteil ohne `q`; alle anderen Parameter bleiben Zeichen für Zeichen (kein Neukodieren von `p=/data/…`). */
export function sucheOhneStufe(search: string): string {
  const teile = search.replace(/^\?/, '').split('&').filter((t) => t !== '');
  const rest = teile.filter((t) => {
    try {
      return decodeURIComponent(t.split('=')[0]!.replace(/\+/g, ' ')) !== 'q';
    } catch {
      return true;
    }
  });
  if (rest.length === teile.length) return search;
  return rest.length ? `?${rest.join('&')}` : '';
}

/** Adresse für das Neuladen nach einem Wechsel: `q` fällt weg (sonst gewönne der Link über die neue Wahl), der Rest
 *  samt Ansicht im Hash bleibt. */
export function adresseOhneStufe(href: string): string {
  const u = new URL(href);
  const suche = sucheOhneStufe(u.search);
  return suche === u.search ? href : `${u.origin}${u.pathname}${suche}${u.hash}`;
}

export interface GeraetInfo {
  /** `pointer: coarse` (geraet.ts istTouch). */
  touch: boolean;
  /** `navigator.deviceMemory` in GB, undefined wenn der Browser ihn nicht meldet. */
  speicherGb: number | undefined;
}

/** Schwaches Gerät: Touch oder höchstens 4 GB gemeldeter Speicher — dieselbe Regel, nach der die Splat-Ebene schon
 *  vorher ihr kleines Budget wählte (splatLayer.ts). Bei Maximal warnt der Viewer. */
export function istSchwach(g: GeraetInfo): boolean {
  return g.touch || (g.speicherGb ?? 8) <= 4;
}

/** Anteil an den Maximal-Obergrenzen: gemeldeter Speicher / 8 GB, auf Touch-Geräten davon ein Viertel. */
export function speicherAnteil(g: GeraetInfo): number {
  return (angenommenGb(g) / 8) * (g.touch ? 0.25 : 1);
}

const mib = (bytes: number): number => Math.floor(bytes / MIB) * MIB;
const runde = (n: number, auf: number): number => Math.round(n / auf) * auf;

// Sparsam: Desktop wie Touch-Standard, aber ohne Dateigrenze (große Meshes bleiben ladbar); Touch noch einmal halbiert.
const SPARSAM_DESKTOP: Grenzen = {
  punkte: 500_000, punkteMax: 5_000_000, punktVerfeinerung: 1.5, meshBytes: 256 * MIB, panoBytes: 64 * MIB, meshMipsVerwerfen: 1,
  meshDateiBytes: Number.POSITIVE_INFINITY, meshMobil: true, schattenKarte: 2048, kachelFehlerPx: 16, kachelBytes: 256 * MIB,
  kachelObjekte: 8000, pixelVerhaeltnis: 1, edl: false,
};
const SPARSAM_TOUCH: Grenzen = {
  punkte: 250_000, punkteMax: 5_000_000, punktVerfeinerung: 1.5, meshBytes: 128 * MIB, panoBytes: 32 * MIB, meshMipsVerwerfen: 2,
  meshDateiBytes: 64 * MIB, meshMobil: true, schattenKarte: 1024, kachelFehlerPx: 24, kachelBytes: 128 * MIB,
  kachelObjekte: 8000, pixelVerhaeltnis: 1, edl: false,
};
// Hoch: doppelte bis dreifache Standardbudgets, halber Bildfehler; Touch dazwischen (Mobilstufe bleibt).
const HOCH_DESKTOP: Grenzen = {
  punkte: 3_000_000, punkteMax: 10_000_000, punktVerfeinerung: 0.75, meshBytes: GIB, panoBytes: 512 * MIB, meshMipsVerwerfen: 0,
  meshDateiBytes: Number.POSITIVE_INFINITY, meshMobil: false, schattenKarte: 4096, kachelFehlerPx: 4, kachelBytes: GIB,
  kachelObjekte: 16_000, pixelVerhaeltnis: 1.5, edl: true,
};
const HOCH_TOUCH: Grenzen = {
  punkte: 1_000_000, punkteMax: 5_000_000, punktVerfeinerung: 1, meshBytes: 384 * MIB, panoBytes: 128 * MIB, meshMipsVerwerfen: 1,
  meshDateiBytes: 192 * MIB, meshMobil: true, schattenKarte: 2048, kachelFehlerPx: 12, kachelBytes: 384 * MIB,
  kachelObjekte: 8000, pixelVerhaeltnis: 1, edl: true,
};

/** Maximal: Obergrenzen bei 8 GB gemeldetem Speicher (Desktop), skaliert mit speicherAnteil, nie unter Hoch.
 *  Mesh und Kacheln teilen sich das Volumen (je 1,25 GiB statt je voll), damit die Summe aller Budgets
 *  (maximalSumme) unter GESAMT_ANTEIL des Speichers bleibt. */
function maximal(g: GeraetInfo): Grenzen {
  const a = speicherAnteil(g);
  const hoch = g.touch ? HOCH_TOUCH : HOCH_DESKTOP;
  const voll = a >= 1;
  const punkte = Math.max(hoch.punkte, runde(20_000_000 * a, 100_000));
  const meshBytes = Math.max(hoch.meshBytes, mib(1.25 * GIB * a));
  const kachelBytes = Math.max(hoch.kachelBytes, mib(1.25 * GIB * a));
  return {
    punkte,
    punkteMax: Math.max(hoch.punkteMax, punkte * 2),
    // Giro3D: unter 1 verfeinert die Wolke früher (mehr Knoten); 0,5 nur bei vollem Speicher.
    punktVerfeinerung: voll ? 0.5 : 0.75,
    meshBytes,
    panoBytes: Math.max(hoch.panoBytes, mib(768 * MIB * a)),
    meshMipsVerwerfen: 0,
    // GLB-Vollstufe nur bis zum Grafikbudget: Maximal verwirft keine Mipmaps, entpackt ist ein Mesh also mindestens so
    // groß wie seine Datei — eine größere Datei scheiterte nach dem Laden ohnehin an meshBytes (meshLayer.ts).
    meshDateiBytes: meshBytes,
    meshMobil: false,
    // Wunschgröße; sonne.ts begrenzt auf MAX_TEXTURE_SIZE des Renderers.
    schattenKarte: g.touch ? 4096 : 8192,
    kachelFehlerPx: g.touch ? 8 : voll ? 2 : 4,
    kachelBytes,
    // Objektgrenze des Kachel-LRU (Renderer-Vorgabe 8000 je 512 MiB) mit dem Speicher mitziehen, sonst greift sie zuerst.
    kachelObjekte: Math.max(hoch.kachelObjekte, Math.round((8000 * kachelBytes) / (512 * MIB))),
    pixelVerhaeltnis: 2,
    edl: true,
  };
}

/** Budgets der Stufe. Standard gibt `standard.touch` bzw. `standard.desktop` unverändert zurück (dasselbe Objekt). */
export function grenzenFuer(stufe: Stufe, g: GeraetInfo, standard: { desktop: Grenzen; touch: Grenzen }): Grenzen {
  switch (stufe) {
    case 'standard': return g.touch ? standard.touch : standard.desktop;
    case 'sparsam': return g.touch ? SPARSAM_TOUCH : SPARSAM_DESKTOP;
    case 'hoch': return g.touch ? HOCH_TOUCH : HOCH_DESKTOP;
    case 'maximal': return maximal(g);
  }
}

/** Budget der Splat-Ebene (Gaussian Splat, splatLayer.ts). */
export interface SplatGrenzen {
  /** Nicht gepagte Dateien (PLY/SPZ): Rohdatei + dekodierte Puffer höchstens so groß (sonst nicht geladen). */
  dateiBytes: number;
  /** Nicht gepagte Dateien: höchstens so viele Gaussians. */
  maxAnzahl: number;
  /** RAD: Plätze des Spark-Pagers (Vielfaches von 65 536; eine Seite = eine Schicht der Array-Textur). Spark legt sie
   *  beim ersten RAD-Laden vollständig an, nicht nach Bedarf (PAGER_BYTES_JE_PLATZ). */
  seitenPlaetze: number;
  /** Spark `lodSplatCount`: Ziel-Anzahl gleichzeitig gezeichneter LoD-Gaussians. */
  lodAnzahl: number;
  /** Spark `lodRenderScale`: kleinste Bildschirmgröße eines LoD-Gaussians in Pixeln (größer = gröber). */
  lodPixel: number;
  /** Spark `numLodFetchers`: gleichzeitig geladene und dekodierte RAD-Chunks (Spark-Vorgabe 3). Ein Abruf belegt
   *  seinen Platz bis zum Ende der Dekodierung; Spark dekodiert in höchstens 4 Workern. */
  abrufe: number;
}

export const SPLAT_SEITE = 65_536;
/** Höchstens so viele Pager-Seiten: WebGL2 garantiert 256 Schichten einer Array-Textur (MAX_ARRAY_TEXTURE_LAYERS). */
export const SPLAT_SEITEN_MAX = 256;

// Parallele RAD-Abrufe (Spark numLodFetchers, Vorgabe 3). Spark gibt einen Platz erst nach Abruf und Dekodierung frei
// (fetchDecodeChunk). Gemessen über HTTP/1.1 gegen einen lokalen Server (docs/public/qualitaetsstufe.md): mit 3 Plätzen
// war nur in rund 40 % der Ladezeit überhaupt ein Abruf unterwegs; 6 Plätze verkürzten das Laden deutlich, 8 und 12 nur
// noch in Hoch und wenig (3,6 → 3,3 s), in Maximal nicht. Warum, ist nicht untersucht; über HTTP/2 nicht gemessen.
// Schwache Geräte bleiben bei der Vorgabe: je Platz ein dekodierter Chunk im Speicher.
const ABRUFE_STARK = 6;
const ABRUFE_SCHWACH = 3;

const SPLAT: Readonly<Record<Stufe, { schwach: SplatGrenzen; stark: SplatGrenzen }>> = {
  sparsam: {
    schwach: { dateiBytes: 32 * MIB, maxAnzahl: 500_000, seitenPlaetze: SPLAT_SEITE, lodAnzahl: 50_000, lodPixel: 3, abrufe: ABRUFE_SCHWACH },
    stark: { dateiBytes: 128 * MIB, maxAnzahl: 1_000_000, seitenPlaetze: 8 * SPLAT_SEITE, lodAnzahl: 250_000, lodPixel: 1.5, abrufe: ABRUFE_STARK },
  },
  // Die Werte, die splatLayer.ts bis zur Qualitätsstufe fest hatte; neu sind nur die gemessenen abrufe.
  standard: {
    schwach: { dateiBytes: 64 * MIB, maxAnzahl: 1_000_000, seitenPlaetze: 131_072, lodAnzahl: 100_000, lodPixel: 2, abrufe: ABRUFE_SCHWACH },
    stark: { dateiBytes: 256 * MIB, maxAnzahl: 1_000_000, seitenPlaetze: 1_048_576, lodAnzahl: 500_000, lodPixel: 1, abrufe: ABRUFE_STARK },
  },
  hoch: {
    schwach: { dateiBytes: 128 * MIB, maxAnzahl: 1_000_000, seitenPlaetze: 4 * SPLAT_SEITE, lodAnzahl: 200_000, lodPixel: 1.5, abrufe: ABRUFE_SCHWACH },
    stark: { dateiBytes: 512 * MIB, maxAnzahl: 2_000_000, seitenPlaetze: 64 * SPLAT_SEITE, lodAnzahl: 1_500_000, lodPixel: 1, abrufe: ABRUFE_STARK },
  },
  // Stark: 128 Seiten (8,4 Mio. Plätze, angelegt ≈ 1,5 GiB CPU + GPU zusammen) bei 8 GB, mit speicherAnteil kleiner,
  // nie unter Hoch (splatGrenzen). Spark-Vorgabe am Desktop wären 256 Seiten — mit SH-Texturen 3 GiB, zu viel neben den
  // übrigen Maximal-Budgets.
  maximal: {
    schwach: { dateiBytes: 256 * MIB, maxAnzahl: 2_000_000, seitenPlaetze: 16 * SPLAT_SEITE, lodAnzahl: 500_000, lodPixel: 1, abrufe: ABRUFE_SCHWACH },
    stark: { dateiBytes: 2 * GIB, maxAnzahl: 8_000_000, seitenPlaetze: 128 * SPLAT_SEITE, lodAnzahl: 5_000_000, lodPixel: 1, abrufe: ABRUFE_STARK },
  },
};

/** Budget der Splat-Ebene. `anteil` (speicherAnteil) verkleinert nur den Pager von Maximal am starken Gerät, nie unter
 *  Hoch; alle Pager bleiben unter SPLAT_SEITEN_MAX. */
export function splatGrenzen(stufe: Stufe, schwach: boolean, anteil = 1): SplatGrenzen {
  const g = SPLAT[stufe][schwach ? 'schwach' : 'stark'];
  if (stufe !== 'maximal' || schwach) return g;
  const hoch = SPLAT.hoch.stark.seitenPlaetze / SPLAT_SEITE;
  const seiten = Math.max(hoch, Math.min(g.seitenPlaetze / SPLAT_SEITE, Math.floor((g.seitenPlaetze / SPLAT_SEITE) * anteil)));
  const seitenPlaetze = seiten * SPLAT_SEITE;
  // Nie mehr LoD-Gaussians als Pager-Plätze.
  return seitenPlaetze === g.seitenPlaetze ? g : { ...g, seitenPlaetze, lodAnzahl: Math.min(g.lodAnzahl, seitenPlaetze) };
}

// Schätzwerte für die Summe der Maximal-Budgets (Bytes):
// Spark SplatPager mit pagedExtSplats: je Platz zwei RGBA32UI-Texturen (16 B) plus bis zu vier SH-Texturen (16 B), jede
// als Uint32Array im Hauptspeicher UND als Textur auf der Grafikkarte angelegt → 6 × 16 B × 2.
export const PAGER_BYTES_JE_PLATZ = 6 * 16 * 2;
// Punktwolke: Position float32×3 + ein Attribut (4 B) auf der Grafikkarte, gezählt bis zur Reglergrenze punkteMax.
export const PUNKT_BYTES = 16;
// Schattenkarte: RGBA8 (gepackte Tiefe) + Tiefenpuffer ≈ 8 B je Texel (geraet.ts: 4096² ≈ 128 MiB).
export const SCHATTEN_BYTES_JE_TEXEL = 8;
/** Höchstens dieser Anteil des angenommenen Speichers für alle Maximal-Budgets zusammen; der Rest gehört Browser,
 *  Betriebssystem und den nicht einstellbaren Zwischenspeichern (Giro3D-Punktcache). */
export const GESAMT_ANTEIL = 0.75;

/** Angenommener Gerätespeicher in GB (wie speicherAnteil: fehlt der Wert, Desktop 8, Touch 4; höchstens 8). */
export function angenommenGb(g: GeraetInfo): number {
  return Math.min(8, Math.max(0.25, g.speicherGb ?? (g.touch ? 4 : 8)));
}

/** Summe aller Maximal-Budgets dieses Geräts in Bytes: Mesh, Kacheln, Panoramen, Schattenkarte, Splat-Pager, Punkte. */
export function maximalSumme(g: GeraetInfo): number {
  const m = maximal(g);
  const s = splatGrenzen('maximal', istSchwach(g), speicherAnteil(g));
  return m.meshBytes + m.kachelBytes + m.panoBytes + m.schattenKarte ** 2 * SCHATTEN_BYTES_JE_TEXEL
    + s.seitenPlaetze * PAGER_BYTES_JE_PLATZ + m.punkteMax * PUNKT_BYTES;
}

/** Wirksames Pixelverhältnis: höchstens das des Bildschirms und die Stufe, und die Zeichenfläche (größte Bildschirmkante
 *  in CSS-Pixeln × Verhältnis) bleibt unter MAX_RENDERBUFFER_SIZE und MAX_VIEWPORT_DIMS. Nie unter 1. */
export function pixelVerhaeltnis(stufeMax: number, dpr: number, bildschirmKantePx: number, glMaxPx: number | undefined): number {
  let pr = Math.min(stufeMax, Number.isFinite(dpr) && dpr > 0 ? dpr : 1);
  if (glMaxPx !== undefined && bildschirmKantePx > 0) pr = Math.min(pr, glMaxPx / bildschirmKantePx);
  return Math.max(1, pr);
}

/** Schattenkarte innerhalb von MAX_TEXTURE_SIZE (Zweierpotenz bleibt erhalten, wenn beide Zweierpotenzen sind). */
export function schattenKante(wunsch: number, maxTextur: number | undefined): number {
  return maxTextur && maxTextur > 0 ? Math.min(wunsch, maxTextur) : wunsch;
}

export const WARNUNG_SCHWACH = 'Qualität Maximal auf diesem Gerät: Der Browser kann den Tab wegen Speichermangels schließen. '
  + 'Bei Problemen Standard wählen.';
export const WARNUNG_UNBEKANNT = 'Qualität Maximal: Der Browser meldet keinen Arbeitsspeicher, Maximal rechnet mit 8 GB. '
  + 'Bei Problemen Standard wählen.';

/** Hinweis zu Maximal: schwaches Gerät oder Budgets über GESAMT_ANTEIL des Speichers → Speichermangel-Warnung;
 *  sonst, wenn der Browser keinen Speicher meldet (Firefox, Safari), der Hinweis auf die Annahme; sonst null. */
export function maximalWarnung(g: GeraetInfo): string | null {
  if (istSchwach(g) || maximalSumme(g) > GESAMT_ANTEIL * angenommenGb(g) * GIB) return WARNUNG_SCHWACH;
  return g.speicherGb === undefined ? WARNUNG_UNBEKANNT : null;
}
