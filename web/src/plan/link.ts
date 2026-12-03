// Link „2D-Ansichten“ (experimentell): eine Regel für das Menü „Fenster“ des 3D-Viewers und die Projektkarte des
// Portals. Gezeigt wird er nur mit gültigem Hinweis `views2d` in project.json und einem gültigen Deskriptor
// (`leseDeskriptor`, dieselbe Prüfung wie die Seite /plan) mit mindestens einem Blatt. Der Server wendet dieselbe
// Regel für den Schalter `ansichten2d` der Projektkarte an (server/src/scanview_server/ansichten2d.py,
// `link_zeigen`). Reines Modul ohne DOM und ohne Netz (Vitest).
import { leseDeskriptor } from './deskriptor';

export interface PlanLink {
  text: string;
  href: string;
}

/** Adresse der Seite /plan für ein Projekt. */
export function planHref(projektId: string): string {
  return `/plan?p=${encodeURIComponent(projektId)}`;
}

/** Anzahl gültiger Blätter im Deskriptor; 0, wenn er fehlt (null) oder kein gültiges formatVersion-1-Objekt ist. */
export function blattAnzahl(deskriptor: unknown): number {
  if (deskriptor === null || deskriptor === undefined) return 0;
  try {
    return leseDeskriptor(deskriptor).blaetter.length;
  } catch {
    return 0;
  }
}

/** Link-Menüpunkte des Viewers: nur im Plattformmodus (Gäste bekommen den Hinweis nie), mit Hinweis und ≥ 1 Blatt. */
export function planLinks(o: { plattform: boolean; projektId: string; hinweis: number | undefined; deskriptor: unknown }): PlanLink[] {
  if (!o.plattform || o.hinweis === undefined) return [];
  const n = blattAnzahl(o.deskriptor);
  return n > 0 ? [{ text: `2D-Ansichten (${n})`, href: planHref(o.projektId) }] : [];
}
