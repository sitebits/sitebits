// Zustand der 2D-Ansicht im Hash (Deep-Link): `#b=<blatt>&x=<px>&y=<px>&z=<zoom>`. x/y sind Bildpixel
// (y nach unten, wie im Bild), z die Zoomstufe der Kartenansicht. Reines Modul (Vitest). Alles, was nicht
// passt, fällt einzeln weg: ein ungültiger Hash öffnet das erste Blatt ganz, statt die Seite zu brechen.

export interface PlanZustand {
  blatt?: string;
  mitte?: [number, number];
  zoom?: number;
}

const ID_RE = /^[a-z0-9][a-z0-9_-]{0,63}$/;
/** Großzügige Grenze: 2^30 Pixel Bildfläche, lange Kante also < 2^30. */
const MAX_PX = 2 ** 30;
const MAX_ZOOM = 40;

function zahl(s: string | null, min: number, max: number): number | undefined {
  if (s === null || !/^-?\d+(\.\d+)?$/.test(s)) return undefined;
  const n = Number(s);
  return Number.isFinite(n) && n >= min && n <= max ? n : undefined;
}

export function leseHash(hash: string): PlanZustand {
  const q = new URLSearchParams(hash.replace(/^#/, ''));
  const z: PlanZustand = {};
  const b = q.get('b');
  if (b !== null && ID_RE.test(b)) z.blatt = b;
  const x = zahl(q.get('x'), -MAX_PX, MAX_PX);
  const y = zahl(q.get('y'), -MAX_PX, MAX_PX);
  if (x !== undefined && y !== undefined) z.mitte = [x, y];
  const zoom = zahl(q.get('z'), -MAX_ZOOM, MAX_ZOOM);
  if (zoom !== undefined) z.zoom = zoom;
  return z;
}

const rund = (n: number, stellen: number): string => {
  const s = n.toFixed(stellen).replace(/\.?0+$/, '');
  return s === '-0' ? '0' : s;
};

export function schreibeHash(z: PlanZustand): string {
  const teile: string[] = [];
  if (z.blatt !== undefined) teile.push(`b=${encodeURIComponent(z.blatt)}`);
  if (z.mitte) teile.push(`x=${rund(z.mitte[0], 1)}`, `y=${rund(z.mitte[1], 1)}`);
  if (z.zoom !== undefined) teile.push(`z=${rund(z.zoom, 2)}`);
  return teile.length ? `#${teile.join('&')}` : '';
}

/** Projekt-ID aus `?p=<id>` (Regel wie katalog.PROJECT_ID_RE des Servers), sonst null. */
export function projektAusSuche(suche: string): string | null {
  const p = new URLSearchParams(suche).get('p');
  return p !== null && /^[a-z0-9][a-z0-9-]{0,63}$/.test(p) ? p : null;
}
