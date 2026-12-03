import { describe, expect, it } from 'vitest';
import { dokumentEntfernen, dokumenteLesen, dokumentHochladen } from '../src/portal/dokumenteApi';
import {
  anzahlText, artText, datumText, dateiPruefen, dokumentUrl, downloadLabel, entfernenLabel, groesseText,
  CADDY_GRENZE_FEHLT, KEINE_DATEI, LEER, NUR_TYPEN, TITEL_MAX, TITEL_UNGUELTIG, titelPruefen, vonText, zuGrossVomProxy,
  type Dokument,
} from '../src/portal/dokumenteModell';
import { KEINE_VERBINDUNG, PlattformFehler, UNERWARTET } from '../src/plattformApi';

const MB = 1024 * 1024;
const dok = (teil: Partial<Dokument> = {}): Dokument => ({
  id: '0123456789abcdef0123456789abcdef', titel: 'Grundriss EG', dateiname: 'grundriss-eg.pdf', typ: 'pdf',
  medientyp: 'application/pdf', groesse: 1536 * 1024, sha256: 'a'.repeat(64), erstelltVon: 3, erstelltVonName: 'Anna',
  erstelltAm: 1_764_597_600, ...teil,
});

interface Aufruf { url: string; init: RequestInit }
function fakeFetch(antwort: () => Response | Promise<Response>): { f: typeof fetch; aufrufe: Aufruf[] } {
  const aufrufe: Aufruf[] = [];
  const f = ((url: string, init: RequestInit) => {
    aufrufe.push({ url, init });
    return Promise.resolve(antwort());
  }) as unknown as typeof fetch;
  return { f, aufrufe };
}
const json = (status: number, daten: unknown): Response =>
  new Response(JSON.stringify(daten), { status, headers: { 'Content-Type': 'application/json' } });

describe('Dokumente: Anzeige', () => {
  it('Art aus der festen Typtabelle, Unbekanntes bleibt sichtbar', () => {
    expect(['pdf', 'dxf', 'dwg', 'png', 'jpg'].map(artText)).toEqual(['PDF', 'DXF-Zeichnung', 'DWG-Zeichnung', 'PNG-Bild', 'JPEG-Bild']);
    expect(artText('ifc')).toBe('IFC');
    expect(artText('constructor')).toBe('CONSTRUCTOR');
  });
  it('Größe mit Basis 1024, deutsches Komma', () => {
    expect(groesseText(0)).toBe('0 Byte');
    expect(groesseText(1023)).toBe('1023 Byte');
    expect(groesseText(1536)).toBe('1,5 KB');
    expect(groesseText(200 * MB)).toBe('200 MB');
    expect(groesseText(5 * 1024 * MB)).toBe('5 GB');
    expect(groesseText(-1)).toBe('–');
    expect(groesseText(Number.NaN)).toBe('–');
  });
  it('Datum in Europe/Berlin', () => {
    // 2025-12-01T14:00:00Z = 15:00 in Berlin (Winterzeit)
    expect(datumText(Date.UTC(2025, 11, 1, 14, 0) / 1000)).toBe('01.12.2025, 15:00');
  });
  it('Herkunft: Name, sonst Kommandozeile oder entferntes Konto', () => {
    expect(vonText(dok())).toBe('Anna');
    expect(vonText(dok({ erstelltVon: null, erstelltVonName: null }))).toBe('Betreiber (Kommandozeile)');
    expect(vonText(dok({ erstelltVon: 9, erstelltVonName: null }))).toBe('Konto entfernt');
  });
  it('Download-Adresse und unterscheidbare Namen für Hilfstechnik', () => {
    expect(dokumentUrl('p 1', 'ab/cd')).toBe('/api/v1/projekte/p%201/dokumente/ab%2Fcd');
    expect(downloadLabel(dok())).toBe('„Grundriss EG“ herunterladen (PDF, 1,5 MB)');
    expect(downloadLabel(dok({ typ: 'dwg', groesse: 2048 }))).toBe('„Grundriss EG“ herunterladen (DWG-Zeichnung, 2 KB)');
    expect(entfernenLabel(dok())).toBe('„Grundriss EG“ entfernen');
  });
  it('Anzahl', () => {
    expect(anzahlText(0)).toBe('Noch keine Dokumente abgelegt.');
    expect(anzahlText(1)).toBe('1 Dokument.');
    expect(anzahlText(4)).toBe('4 Dokumente.');
  });
});

describe('Dokumente: Prüfung vor dem Senden', () => {
  it('Datei: vorhanden, erlaubte Endung, nicht leer, nicht größer als der Server erlaubt', () => {
    expect(dateiPruefen(null, 200 * MB)).toBe(KEINE_DATEI);
    expect(dateiPruefen({ name: 'plan.PDF', size: 10 }, 200 * MB)).toBeNull();
    expect(dateiPruefen({ name: 'foto.jpeg', size: 10 }, 200 * MB)).toBeNull();
    expect(dateiPruefen({ name: 'schnitt.dwg', size: 200 * MB }, 200 * MB)).toBeNull();
    expect(dateiPruefen({ name: 'schnitt.dwg', size: 200 * MB + 1 }, 200 * MB)).toBe('Höchstens 200 MB je Dokument.');
    expect(dateiPruefen({ name: 'plan.pdf', size: 0 }, 200 * MB)).toBe(LEER);
    expect(dateiPruefen({ name: 'seite.html', size: 10 }, 200 * MB)).toBe(NUR_TYPEN);
    expect(dateiPruefen({ name: 'bild.svg', size: 10 }, 200 * MB)).toBe(NUR_TYPEN);
    expect(dateiPruefen({ name: 'pdf', size: 10 }, 200 * MB)).toBe(NUR_TYPEN);
    // Grenze kommt vom Server (maxBytes der Liste), nicht fest eingebaut
    expect(dateiPruefen({ name: 'plan.pdf', size: 2 * MB }, MB)).toBe('Höchstens 1 MB je Dokument.');
  });
  it('Titel: leer erlaubt (dann neutral vom Server), sonst druckbar und höchstens 200 Zeichen', () => {
    expect(titelPruefen('')).toBeNull();
    expect(titelPruefen('  Grundriss   EG ')).toBeNull();
    expect(titelPruefen('x'.repeat(TITEL_MAX))).toBeNull();
    expect(titelPruefen('x'.repeat(TITEL_MAX + 1))).toBe(TITEL_UNGUELTIG);
    expect(titelPruefen('Plan\u0007')).toBe(TITEL_UNGUELTIG);
    expect(titelPruefen('Plan\u0085')).toBe(TITEL_UNGUELTIG);
  });
});

describe('Dokumente: Server', () => {
  it('Liste über GET, Entfernen über DELETE mit CSRF-Kopf', async () => {
    const liste = fakeFetch(() => json(200, { dokumente: [dok()], maxBytes: 200 * MB }));
    const d = await dokumenteLesen('p1', liste.f);
    expect(d.dokumente[0]?.titel).toBe('Grundriss EG');
    expect(liste.aufrufe[0]?.url).toBe('/api/v1/projekte/p1/dokumente');
    expect(liste.aufrufe[0]?.init.method).toBe('GET');
    const weg = fakeFetch(() => new Response(null, { status: 204 }));
    await dokumentEntfernen('p1', 'abc', weg.f);
    expect(weg.aufrufe[0]?.url).toBe('/api/v1/projekte/p1/dokumente/abc');
    expect(weg.aufrufe[0]?.init.method).toBe('DELETE');
    expect((weg.aufrufe[0]?.init.headers as Record<string, string>)['X-Scanview']).toBe('1');
  });
  it('Ablegen: roher Körper, immer octet-stream (Typ bestimmt der Server), Name und Titel als Abfrage', async () => {
    const { f, aufrufe } = fakeFetch(() => json(201, { dokument: dok({ typ: 'dxf' }) }));
    const datei = new Blob(['0\nSECTION\n'], { type: 'image/x-dxf' });
    const d = await dokumentHochladen('p1', datei, { name: 'schnitt a.dxf', titel: '  Schnitt A ', maxBytes: 200 * MB }, f);
    expect(d.typ).toBe('dxf');
    const a = aufrufe[0]!;
    expect(a.url).toBe('/api/v1/projekte/p1/dokumente?name=schnitt+a.dxf&titel=Schnitt+A');
    expect(a.init.method).toBe('POST');
    expect(a.init.body).toBe(datei);
    expect(a.init.credentials).toBe('same-origin');
    expect(a.init.headers).toEqual({ 'X-Scanview': '1', 'Content-Type': 'application/octet-stream' });
    // ohne Zeitgrenze: große Dateien brauchen länger als die 15 s von `anfrage`
    expect(a.init.signal).toBeUndefined();
  });
  it('Ablegen ohne Titel: nur der Name', async () => {
    const { f, aufrufe } = fakeFetch(() => json(201, { dokument: dok() }));
    await dokumentHochladen('p1', new Blob(['%PDF-1.7']), { name: 'plan.pdf', titel: '   ', maxBytes: 200 * MB }, f);
    expect(aufrufe[0]?.url).toBe('/api/v1/projekte/p1/dokumente?name=plan.pdf');
  });
  it('Fehler: Text des Servers, 413 ohne JSON vom Proxy mit eigenem Hinweis, keine Verbindung', async () => {
    const opt = { name: 'plan.pdf', maxBytes: 200 * MB };
    const blob = new Blob(['%PDF-1.7']);
    const nein = fakeFetch(() => json(403, { fehler: 'Dokumente legen nur Projektleitung und Admins ab oder entfernen sie.' }));
    await expect(dokumentHochladen('p1', blob, opt, nein.f)).rejects.toMatchObject({ status: 403, message: 'Dokumente legen nur Projektleitung und Admins ab oder entfernen sie.' });
    const proxy = fakeFetch(() => new Response('', { status: 413 }));
    // Leeres 413 bei einer Datei unter der Grenze: der Caddy-Zweig fehlt auf dem Host (Betreiberhinweis).
    await expect(dokumentHochladen('p1', blob, opt, proxy.f)).rejects.toMatchObject({ status: 413, message: CADDY_GRENZE_FEHLT });
    expect(CADDY_GRENZE_FEHLT).toContain('Caddy-Grenze nicht ausgerollt');
    expect(CADDY_GRENZE_FEHLT).toContain('Betreiberhinweis');
    // Eine wirklich zu große Datei behält den Text zur Grenze.
    const gross = { name: 'plan.pdf', maxBytes: 4 };
    await expect(dokumentHochladen('p1', new Blob(['%PDF-1.7']), gross, proxy.f)).rejects.toMatchObject({ status: 413, message: zuGrossVomProxy(4, 8) });
    expect(zuGrossVomProxy(200 * MB, 201 * MB)).toContain('200 MB');
    expect(zuGrossVomProxy(200 * MB)).toContain('200 MB');
    const kaputt = fakeFetch(() => new Response('<html>', { status: 502 }));
    await expect(dokumentHochladen('p1', blob, opt, kaputt.f)).rejects.toMatchObject({ status: 502, message: 'Hochladen fehlgeschlagen (HTTP 502).' });
    const weg = (() => Promise.reject(new TypeError('offline'))) as unknown as typeof fetch;
    await expect(dokumentHochladen('p1', blob, opt, weg)).rejects.toMatchObject({ status: 0, message: KEINE_VERBINDUNG });
    const leer = fakeFetch(() => json(201, {}));
    const e = await dokumentHochladen('p1', blob, opt, leer.f).catch((x: unknown) => x);
    expect(e).toBeInstanceOf(PlattformFehler);
    expect((e as PlattformFehler).message).toBe(UNERWARTET);
  });
});
