import { MESSART_LISTE, MEASURE_LABEL } from './messarten';
import { CanvasTexture, DoubleSide, Group, Matrix4, Mesh, MeshBasicMaterial, PlaneGeometry, Ray, Vector3 } from 'three';

export type XrMenueAktion = 'messen' | 'befunde' | 'rueckgaengig' | 'abbrechen' | 'fertig' | `messen:${string}` | `befund:${string}` | 'verlassen' | 'start' | 'massstab' | 'ebenen' | 'stationen' | 'haupt' | 'vorige' | 'naechste' | 'panorama' | `ebene:${string}` | `station:${string}`;
/** Ungemessene Startwerte: 32 cm bei 55 cm ≈ 32°, 7-cm-Trefferhöhe ≈ 7°.
 * Seitenwechsel begrenzen die Fläche; Schrift 2,8 cm ≈ 2,9°, lange Stationsnamen werden gekürzt.
 */
export const MENUE_BREITE_M = 0.32;
export const MENUE_KNOPF_M = 0.07;
export const MENUE_ABSTAND_M = 0.09;
export const MENUE_SPALTENLUECKE_M = 0.03;
export const STATIONEN_PRO_SEITE = 6;
export interface XrMenueEintrag { aktion: XrMenueAktion; text: string; x?: number; y?: number; breite?: number }
const STANDARD: XrMenueEintrag[] = [{ aktion: 'verlassen', text: 'VR verlassen' }, { aktion: 'start', text: 'Zurück zum Start' }];

function kurzerText(text: string): string {
  const zeichen = typeof Intl.Segmenter === 'function'
    ? Array.from(new Intl.Segmenter('de', { granularity: 'grapheme' }).segment(text), (s) => s.segment)
    : Array.from(text);
  return zeichen.length > 18 ? `${zeichen.slice(0, 17).join('')}…` : text;
}

export function stationsMenue(stationen: readonly { id: string; name: string }[], seite: number): XrMenueEintrag[] {
  const beginn = Math.max(0, Math.min(seite, Math.ceil(stationen.length / STATIONEN_PRO_SEITE) - 1)) * STATIONEN_PRO_SEITE;
  const spalte = MENUE_BREITE_M + MENUE_SPALTENLUECKE_M;
  // Zwei Spalten: sechs Stationen plus Navigation bleiben bei 43 cm Höhe.
  const liste: XrMenueEintrag[] = stationen.slice(beginn, beginn + STATIONEN_PRO_SEITE).map((s, i) => ({
    aktion: `station:${s.id}`, text: s.name || s.id, x: (i % 2 - 0.5) * spalte, y: 1.5 * MENUE_ABSTAND_M - Math.floor(i / 2) * MENUE_ABSTAND_M,
  }));
  if (beginn > 0) liste.push({ aktion: 'vorige', text: '← Vorige', x: -spalte / 2, y: -1.5 * MENUE_ABSTAND_M });
  if (beginn + STATIONEN_PRO_SEITE < stationen.length) liste.push({ aktion: 'naechste', text: 'Weitere →', x: spalte / 2, y: -1.5 * MENUE_ABSTAND_M });
  liste.push({ aktion: 'haupt', text: 'Zurück', y: -2.5 * MENUE_ABSTAND_M });
  return liste;
}

/** Zeichnen und Treffen benutzen dieselbe Liste; Rückseite und Zwischenraum treffen nicht. */
export function menueTreffer(strahl: Ray, matrix: Matrix4, eintraege = STANDARD): XrMenueAktion | null {
  const lokal = strahl.clone().applyMatrix4(matrix.clone().invert());
  if (lokal.direction.z >= -1e-8 || lokal.origin.z <= 0) return null;
  const punkt = lokal.at(-lokal.origin.z / lokal.direction.z, new Vector3());
  for (const [i, e] of eintraege.entries()) {
    if (Math.abs(punkt.x - (e.x ?? 0)) <= (e.breite ?? MENUE_BREITE_M) / 2 &&
      Math.abs(punkt.y - (e.y ?? (0.5 - i) * MENUE_ABSTAND_M)) <= MENUE_KNOPF_M / 2) return e.aktion;
  }
  return null;
}

export function erstelleXrMenue() {
  const gruppe = new Group(); gruppe.name = 'scanview-xr-menue';
  let eintraege: XrMenueEintrag[] = [], signatur = '', beendet = false;
  const ressourcen: { dispose(): void }[] = [];
  const leeren = (): void => { gruppe.clear(); ressourcen.splice(0).forEach((r) => r.dispose()); };
  const aktualisieren = (neu: XrMenueEintrag[]): void => {
    if (beendet || JSON.stringify(neu) === signatur) return;
    signatur = JSON.stringify(neu); eintraege = neu; leeren();
    for (const [i, e] of eintraege.entries()) {
      const canvas = document.createElement('canvas'); canvas.width = 1024; canvas.height = 224;
      const ctx = canvas.getContext('2d');
      if (!ctx) throw new Error('VR-Menü benötigt Canvas-Text');
      ctx.fillStyle = '#14253a'; ctx.fillRect(0, 0, canvas.width, canvas.height);
      ctx.strokeStyle = '#b2ddff'; ctx.lineWidth = 8; ctx.strokeRect(4, 4, 1016, 216);
      ctx.font = 'bold 88px sans-serif'; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
      ctx.fillStyle = '#ffffff'; ctx.fillText(kurzerText(e.text), 512, 112, 960);
      const textur = new CanvasTexture(canvas);
      const geometrie = new PlaneGeometry(e.breite ?? MENUE_BREITE_M, MENUE_KNOPF_M);
      const material = new MeshBasicMaterial({ map: textur, side: DoubleSide, depthTest: false, depthWrite: false });
      const knopf = new Mesh(geometrie, material); knopf.name = e.aktion;
      knopf.position.set(e.x ?? 0, e.y ?? (0.5 - i) * MENUE_ABSTAND_M, 0);
      knopf.renderOrder = 10000; gruppe.add(knopf); ressourcen.push(textur, geometrie, material);
    }
  };
  aktualisieren(STANDARD);
  return { gruppe, aktualisieren, treffer: (strahl: Ray) => menueTreffer(strahl, gruppe.matrixWorld, eintraege),
    ende() { if (beendet) return; beendet = true; gruppe.removeFromParent(); leeren(); } };
}

/** Gleiche Raumknöpfe für alle vier Messarten und den Entwurf. */
export function messMenue(): XrMenueEintrag[] {
  return [
    ...MESSART_LISTE.map(k => ({ aktion: `messen:${k}`, text: MEASURE_LABEL[k] })),
    { aktion: 'rueckgaengig', text: 'Punkt zurück' }, { aktion: 'fertig', text: 'Fertig' },
    { aktion: 'abbrechen', text: 'Abbrechen' }, { aktion: 'haupt', text: 'Zurück' },
  ].map((e, i) => ({ ...e, aktion: e.aktion as XrMenueAktion,
    x: (i % 2 - 0.5) * (MENUE_BREITE_M + MENUE_SPALTENLUECKE_M), y: (1.5 - Math.floor(i / 2)) * MENUE_ABSTAND_M }));
}
