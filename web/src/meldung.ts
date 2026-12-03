// Meldungszeile (#msg) für alle Module an einer Stelle: vorübergehende Meldungen (Messwerkzeug, Warnungen), danach die
// Grundzeile, und der dauerhafte Ladestand dahinter. Ein Ladestand überschreibt keine stehende Meldung, gleich wer sie
// gesetzt hat; vorher schrieb das Messwerkzeug selbst in #msg und wurde von der Detailzeile des Gaussian Splat verdrängt.

/** Standarddauer einer vorübergehenden Meldung [ms]. */
export const MELDUNG_MS = 4000;

export interface Meldungen {
  /** Sofort und ohne Rückfall (Ladeanzeige beim Start, bleibende Fehler, Grundmeldung); mit Ansage. Beendet eine
   *  stehende vorübergehende Meldung. */
  setze(text: string): void;
  /** Vorübergehende Meldung mit Ansage; nach `ms` wieder die Grundzeile, sofern niemand sie inzwischen ersetzt hat. */
  kurz(text: string, ms?: number): void;
  /** Dauerzeile (Ladestand): nur, solange keine vorübergehende Meldung steht; sonst bringt deren Ablauf die Grundzeile
   *  mit dem neuen Stand. Ansage nur auf Wunsch (die Detailzeile ändert sich alle paar hundert Millisekunden). */
  stand(text: string, ansagen?: boolean): void;
  /** Eine vorübergehende Meldung steht. */
  readonly aktiv: boolean;
}

export interface Uhr {
  setTimeout(f: () => void, ms: number): unknown;
}

export function erstelleMeldungen(o: {
  el: { textContent: string | null };
  ansage: (text: string) => void;
  /** Grundzeile nach einer vorübergehenden Meldung (Grundmeldung samt Ladestand); bei jedem Ablauf neu gefragt. */
  grundzeile: () => string;
  uhr?: Uhr;
}): Meldungen {
  const uhr = o.uhr ?? window;
  let nr = 0;
  let aktiv = false;
  return {
    get aktiv() { return aktiv; },
    setze(text) {
      nr++; aktiv = false;
      o.el.textContent = text;
      if (text) o.ansage(text);
    },
    kurz(text, ms = MELDUNG_MS) {
      o.el.textContent = text;
      o.ansage(text);
      aktiv = true;
      const meine = ++nr;
      uhr.setTimeout(() => {
        if (meine !== nr) return;
        aktiv = false;
        if (o.el.textContent === text) o.el.textContent = o.grundzeile();
      }, ms);
    },
    stand(text, ansagen = false) {
      if (aktiv) return;
      o.el.textContent = text;
      if (ansagen && text) o.ansage(text);
    },
  };
}
