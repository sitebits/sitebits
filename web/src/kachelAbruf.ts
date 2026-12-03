// Abrufe einer ausgeblendeten Kachelebene abbrechen (tilesLayer.ts). Ohne Giro3D-Import, damit Vitest es prüfen kann.

/** Ladezustände einer Kachel in 3d-tiles-renderer 0.4.28 (`constants.js`; das Paket kommt nur über Giro3D, darum hier
 *  abgeschrieben, e2e/kacheln.spec.ts prüft die Wirkung): angefordert, im Abruf, im Dekodieren. */
const KACHEL_WARTET = 1, KACHEL_LAEDT = 2, KACHEL_DEKODIERT = 3;
export type KachelKnoten = { internal: { loadingState: number } };
/** Ausschnitt des Renderers für das Abbrechen (Typ-Duck für Tests). */
export interface KachelAbruf {
  traverse(vorher: (k: KachelKnoten) => boolean, nachher: null): void;
  lruCache: { remove(k: KachelKnoten): boolean };
}

/** Bricht alle angeforderten, laufenden und dekodierenden Kacheln dieses Renderers ab; geladene bleiben. Das Entfernen
 *  aus dem LRU-Speicher ruft den Abbau des Renderers auf: Abruf abbrechen (AbortSignal), aus Abruf- und
 *  Dekodierwarteschlange nehmen, Zustand zurück auf „nicht geladen“. Beim nächsten update() fordert er neu an.
 *  Giro3D teilt LRU-Speicher und Warteschlangen zwischen Kachelebenen; der Baum gehört nur diesem Renderer. */
export function kachelAbrufeAbbrechen(tiles: KachelAbruf): number {
  const offen: KachelKnoten[] = [];
  tiles.traverse((k) => {
    const z = k.internal.loadingState;
    if (z === KACHEL_WARTET || z === KACHEL_LAEDT || z === KACHEL_DEKODIERT) offen.push(k);
    return false;
  }, null);
  for (const k of offen) tiles.lruCache.remove(k);
  return offen.length;
}

/**
 * Ladeanzeige einer Kachelebene über das Ein- und Ausblenden hinweg. Der Renderer weiß erst nach seinem nächsten
 * update(), was er nachladen muss (beim Ausblenden abgebrochene Abrufe fordert er dann neu an), und sein loadProgress
 * steht bis dahin auf „fertig“; während der Anmeldung bei Giro3D (Wurzel) zählt er gar nichts. Darum gilt die Ebene
 * vom Einblenden bis zum ersten update() danach als ladend, wenn sie noch nichts zeigt oder beim Ausblenden Abrufe
 * abgebrochen wurden, und während der Anmeldung immer.
 */
export class KachelLadestand {
  private wartetAufUpdate = false;
  private anmeldung = false;
  /** Ebene wurde gerade (wieder) sichtbar geschaltet; `ausstehend`: zeigt noch nichts oder hat abgebrochene Abrufe. */
  eingeblendet(ausstehend: boolean): void { this.wartetAufUpdate = ausstehend; }
  /** Anmeldung bei Giro3D läuft bzw. ist vorbei (gelungen oder gescheitert). */
  anmeldungLaeuft(an: boolean): void { this.anmeldung = an; }
  /** Renderer hat ein update() beendet (Ereignis update-after): ab jetzt zählt sein eigener Stand. */
  aktualisiert(): void { this.wartetAufUpdate = false; }
  /** Lädt die Ebene? `rendererLaedt` = Giro3D `loading` (loadProgress < 1). Ausgeblendet lädt sie nie. */
  laedt(sichtbar: boolean, rendererLaedt: boolean): boolean {
    return sichtbar && (rendererLaedt || this.wartetAufUpdate || this.anmeldung);
  }
}
