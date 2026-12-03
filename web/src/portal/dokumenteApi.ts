// Dokumentablage je Projekt (experimentell) am Server: Liste lesen, Datei ablegen, Dokument entfernen.
// Liste und Entfernen über `anfrage` (CSRF-Header, deutscher Servertext). Das Ablegen sendet die Datei als rohen
// Körper wie anhangHochladen (fadenApi.ts), aber ohne Zeitgrenze (bis 200 MB) und immer als
// application/octet-stream: Browser melden DXF/DWG je nach System mit wechselnden Typen; der Server bestimmt den
// Typ ohnehin aus der Signatur der Kopfbytes. Austauschbares fetch (Vitest, environment: node).
import { anfrage, KEINE_VERBINDUNG, PlattformFehler, projektPfad, UNERWARTET } from '../plattformApi';
import { dokumentUrl, zuGrossVomProxy, type Dokument, type DokumentListe } from './dokumenteModell';

const liste = (pid: string): string => `${projektPfad(pid)}/dokumente`;

export const dokumenteLesen = (pid: string, f: typeof fetch = fetch): Promise<DokumentListe> =>
  anfrage<DokumentListe>('GET', liste(pid), undefined, f);

export const dokumentEntfernen = (pid: string, did: string, f: typeof fetch = fetch): Promise<void> =>
  anfrage<void>('DELETE', dokumentUrl(pid, did), undefined, f);

export interface Ablegen {
  /** Titel (leer: der Server setzt neutral „Dokument <id8>“, nie den Dateinamen). */
  titel?: string;
  /** Anzeigename der Datei; der Server bereinigt ihn und verwendet ihn nie als Pfad. */
  name: string;
  /** Grenze laut Liste, nur für den Text bei einem 413 des Proxys (Caddy-Grenze fehlt oder Datei zu groß). */
  maxBytes: number;
}

/** Datei ablegen; Fehler als PlattformFehler mit dem Text des Servers (Status 0 = keine Verbindung). */
export async function dokumentHochladen(pid: string, datei: Blob, a: Ablegen, f: typeof fetch = fetch): Promise<Dokument> {
  const q = new URLSearchParams({ name: a.name });
  const titel = a.titel?.trim();
  if (titel) q.set('titel', titel);
  let r: Response;
  try {
    r = await f(`${liste(pid)}?${q.toString()}`, {
      method: 'POST', credentials: 'same-origin', body: datei,
      headers: { 'X-Scanview': '1', 'Content-Type': 'application/octet-stream' },
    });
  } catch {
    throw new PlattformFehler(0, KEINE_VERBINDUNG);
  }
  let daten: unknown = null;
  try { daten = await r.json(); } catch { /* kein JSON, z. B. 413 vom Proxy */ }
  if (!r.ok) {
    const fehler = daten !== null && typeof daten === 'object' ? (daten as { fehler?: unknown }).fehler : undefined;
    const text = typeof fehler === 'string'
      ? fehler
      : r.status === 413 ? zuGrossVomProxy(a.maxBytes, datei.size) : `Hochladen fehlgeschlagen (HTTP ${r.status}).`;
    throw new PlattformFehler(r.status, text);
  }
  const d = daten !== null && typeof daten === 'object' ? (daten as { dokument?: unknown }).dokument : undefined;
  if (d === null || typeof d !== 'object') throw new PlattformFehler(0, UNERWARTET);
  return d as Dokument;
}
