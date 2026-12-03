// Dokumentablage je Projekt (experimentell): reine Teile der Seite /dokumente — Texte für Art, Größe, Datum
// und Herkunft, Prüfung der Dateiauswahl vor dem Senden, Adresse des Downloads. Der Server prüft alles selbst
// (Typ aus der Signatur, Größe, Quote, Rolle); das hier erspart nur einen sinnlosen Upload. Reine Logik (Vitest).
import { projektPfad } from '../plattformApi';

/** Ein Dokument laut `GET …/dokumente` (Feldnamen wie die API). */
export interface Dokument {
  id: string;
  titel: string;
  /** Bereinigter Anzeigename aus dem Upload; fehlt bei der Kommandozeile ohne Namen. */
  dateiname: string | null;
  typ: string;
  medientyp: string;
  groesse: number;
  sha256: string;
  /** null: abgelegt über die Kommandozeile des Betreibers. */
  erstelltVon: number | null;
  /** null: Kommandozeile oder Konto inzwischen entfernt. */
  erstelltVonName: string | null;
  /** Unix-Sekunden. */
  erstelltAm: number;
}

export interface DokumentListe {
  dokumente: Dokument[];
  /** Größte Datei je Dokument in Bytes (Server). */
  maxBytes: number;
}

/** Feste Typtabelle wie der Server (dokumente.TYPEN): Typ → Anzeige. Andere Typen gibt es nicht. */
const ART: Record<string, string> = {
  pdf: 'PDF',
  dxf: 'DXF-Zeichnung',
  dwg: 'DWG-Zeichnung',
  png: 'PNG-Bild',
  jpg: 'JPEG-Bild',
};

/** Dateiendungen für die Auswahl im Browser (`accept`); der Server bestimmt den Typ trotzdem aus dem Inhalt. */
export const ENDUNGEN = ['.pdf', '.dxf', '.dwg', '.png', '.jpg', '.jpeg'] as const;
export const ACCEPT = ENDUNGEN.join(',');
export const TITEL_MAX = 200;

export const NUR_TYPEN = 'Erlaubt sind PDF, DXF, DWG, PNG und JPEG.';
export const LEER = 'Die Datei ist leer.';
export const KEINE_DATEI = 'Bitte eine Datei auswählen.';
export const TITEL_UNGUELTIG = `Titel: höchstens ${TITEL_MAX} Zeichen, ohne Steuerzeichen.`;
export const HINWEIS_UNVERAENDERT =
  'Die Datei wird unverändert gespeichert und ist für alle Projektbeteiligten herunterladbar. Metadaten bleiben ' +
  'erhalten, zum Beispiel GPS-Koordinaten in Fotos – bei Bedarf vorher entfernen.';

/** Anzeige der Art; Unbekanntes (neuer Server) bleibt als Großbuchstaben stehen, ohne Bedeutung zu erfinden. */
export const artText = (typ: string): string => (Object.hasOwn(ART, typ) ? ART[typ]! : typ.toUpperCase());

const zahl = (n: number): string => new Intl.NumberFormat('de-DE', { maximumFractionDigits: 1 }).format(n);

/** Größe in Byte, KB oder MB (Basis 1024, wie die Grenzen des Servers: „200 MB“ = 200 × 1024²). */
export function groesseText(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes < 0) return '–';
  if (bytes < 1024) return `${bytes} Byte`;
  if (bytes < 1024 * 1024) return `${zahl(bytes / 1024)} KB`;
  if (bytes < 1024 ** 3) return `${zahl(bytes / 1024 ** 2)} MB`;
  return `${zahl(bytes / 1024 ** 3)} GB`;
}

/** Datum und Uhrzeit (Europe/Berlin), z. B. „01.12.2026, 14:05“. */
export function datumText(sekunden: number): string {
  return new Intl.DateTimeFormat('de-DE', { dateStyle: 'medium', timeStyle: 'short', timeZone: 'Europe/Berlin' })
    .format(new Date(sekunden * 1000));
}

/** Wer abgelegt hat: Name, sonst die Kommandozeile des Betreibers oder ein entferntes Konto. */
export function vonText(d: Pick<Dokument, 'erstelltVon' | 'erstelltVonName'>): string {
  if (d.erstelltVonName) return d.erstelltVonName;
  return d.erstelltVon === null ? 'Betreiber (Kommandozeile)' : 'Konto entfernt';
}

/** Adresse der Datei; der Server liefert sie immer als Download (`attachment`). */
export const dokumentUrl = (pid: string, did: string): string =>
  `${projektPfad(pid)}/dokumente/${encodeURIComponent(did)}`;

/** Name des Download-Links für Hilfstechnik: Titel, Art und Größe, damit gleichlautende Links unterscheidbar sind. */
export const downloadLabel = (d: Pick<Dokument, 'titel' | 'typ' | 'groesse'>): string =>
  `„${d.titel}“ herunterladen (${artText(d.typ)}, ${groesseText(d.groesse)})`;

export const entfernenLabel = (d: Pick<Dokument, 'titel'>): string => `„${d.titel}“ entfernen`;

export const anzahlText = (n: number): string =>
  n === 0 ? 'Noch keine Dokumente abgelegt.' : n === 1 ? '1 Dokument.' : `${n} Dokumente.`;

/** Dateiauswahl vor dem Senden prüfen; Fehlertext oder null. */
export function dateiPruefen(datei: { name: string; size: number } | null | undefined, maxBytes: number): string | null {
  if (!datei) return KEINE_DATEI;
  const name = datei.name.toLowerCase();
  if (!ENDUNGEN.some((e) => name.endsWith(e))) return NUR_TYPEN;
  if (datei.size === 0) return LEER;
  if (datei.size > maxBytes) return `Höchstens ${groesseText(maxBytes)} je Dokument.`;
  return null;
}

/** Titel wie der Server (Leerraum zusammengefasst, druckbar, höchstens 200 Zeichen); leer = der Server setzt „Dokument <id8>“. */
export function titelPruefen(roh: string): string | null {
  const t = roh.split(/\s+/).filter(Boolean).join(' ');
  const steuerzeichen = [...t].some((c) => {
    const n = c.codePointAt(0) ?? 0;
    return n < 0x20 || (n >= 0x7f && n <= 0x9f);
  });
  if (t.length > TITEL_MAX || steuerzeichen) return TITEL_UNGUELTIG;
  return null;
}

/**
 * Text für ein 413 ohne JSON-Körper: das kommt vom vorgeschalteten Proxy (Caddy), nicht vom Webdienst. Liegt die Datei
 * innerhalb der Grenze des Servers, fehlt auf dem Host der Caddy-Zweig der Dokumentablage (Handschritt beim Update):
 * dann ein klarer Betreiberhinweis statt „zu groß“. Nur bei einer größeren Datei der Text zur Grenze.
 */
export const CADDY_GRENZE_FEHLT =
  'Caddy-Grenze nicht ausgerollt – Betreiberhinweis: Auf diesem Server fehlt die Einrichtung der Dokumentablage im ' +
  'vorgeschalteten Caddy (Zweig für Dokumente bis 201 MiB). Die Datei ist nicht zu groß; bitte dem Betreiber melden.';

export const zuGrossVomProxy = (maxBytes: number, dateiBytes?: number): string =>
  dateiBytes !== undefined && dateiBytes <= maxBytes
    ? CADDY_GRENZE_FEHLT
    : `Der Server hat die Datei als zu groß abgelehnt. Erlaubt sind bis zu ${groesseText(maxBytes)} je Dokument.`;
