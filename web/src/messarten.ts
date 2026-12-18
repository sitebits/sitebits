/** Gemeinsamer Katalog: Reihenfolge, Punktgrenzen und Linkkürzel bleiben additiv erweiterbar. */
export const MESSARTEN = {
  distance: { titel: 'Strecke', punkte: [2, 2], code: 'd' },
  polyline: { titel: 'Polylinie', punkte: [2, Infinity], code: 'p' },
  area: { titel: 'Fläche', punkte: [3, Infinity], code: 'a' },
  height: { titel: 'Höhe', punkte: [2, 2], code: 'h' },
  angle: { titel: 'Winkel', punkte: [3, 3], code: 'w' },
} as const;
export type MeasureKind = keyof typeof MESSARTEN;
export const MESSART_LISTE = Object.keys(MESSARTEN) as MeasureKind[];
export const MEASURE_LABEL = Object.fromEntries(MESSART_LISTE.map(k => [k, MESSARTEN[k].titel])) as Record<MeasureKind, string>;
export const POINT_RANGE = Object.fromEntries(MESSART_LISTE.map(k => [k, MESSARTEN[k].punkte])) as Record<MeasureKind, readonly [number, number]>;
