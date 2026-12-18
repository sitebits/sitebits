import { afterEach, describe, expect, it, vi } from 'vitest';
import { alleLoeschenErlaubt, alleLoeschenFrage, attachMeasureList } from '../src/measureList';
import type { MeasureTool } from '../src/measure';
import { MeasureStore } from '../src/measureStore';

describe('„Alle löschen“', () => {
  it('Einzelmodus bzw. nicht gemeinsam: keine Rückfrage', () => {
    const fragen: string[] = [];
    expect(alleLoeschenErlaubt(3, false, (t) => (fragen.push(t), false))).toBe(true);
    expect(fragen).toEqual([]);
  });
  it('Plattformmodus (Bearbeiter): Rückfrage mit Anzahl, Abbrechen löscht nicht', () => {
    const fragen: string[] = [];
    expect(alleLoeschenErlaubt(4, true, (t) => (fragen.push(t), false))).toBe(false);
    expect(alleLoeschenErlaubt(4, true, () => true)).toBe(true);
    expect(fragen).toEqual(['Löscht alle 4 Messungen des Projekts – für alle Beteiligten. Wirklich löschen?']);
    expect(alleLoeschenFrage(4)).toBe(fragen[0]);
  });
  it('nichts zu löschen: keine Rückfrage', () => {
    expect(alleLoeschenErlaubt(0, true, () => false)).toBe(true);
  });
});

// Minimaler DOM-Adapter für Node (wie fadenAnsicht.test.ts): geprüft wird der vom Produktionscode aufgebaute Baum.
class Knoten {
  children: (Knoten | string)[] = [];
  hidden = false;
  className = '';
  type = '';
  title = '';
  href = '';
  download = '';
  disabled = false;
  geklickt = false;
  private handler: Record<string, () => void> = {};
  click(): void { this.geklickt = true; this.handler.click?.(); }
  constructor(readonly tag: string) { }
  setAttribute(): void { }
  addEventListener(art: string, fn: () => void): void { this.handler[art] = fn; }
  append(...xs: (Knoten | string)[]): void { this.children.push(...xs); }
  replaceChildren(...xs: (Knoten | string)[]): void { this.children = xs; }
  set textContent(s: string) { this.children = [s]; }
  get textContent(): string { return this.children.map(c => typeof c === 'string' ? c : c.textContent).join(''); }
  find(tag: string): Knoten[] { return [...(this.tag === tag ? [this] : []), ...this.children.flatMap(c => typeof c === 'string' ? [] : c.find(tag))]; }
}

describe('Panel „Messungen“', () => {
  afterEach(() => vi.unstubAllGlobals());
  it('ohne eigene Überschrift: der Rahmen trägt den Titel, im Inhalt kein strong-Knoten', () => {
    vi.stubGlobal('document', { createElement: (tag: string) => new Knoten(tag) });
    const root = new Knoten('div');
    attachMeasureList({
      root: root as unknown as HTMLElement,
      store: { list: () => [] } as unknown as MeasureStore,
      tool: { selection: () => null } as unknown as MeasureTool,
      manifest: { projectId: 'p', revision: 1 },
      onChange: () => undefined,
      onToggle: () => undefined,
      notify: () => undefined,
    });
    expect(root.find('strong')).toEqual([]);
    expect(root.find('p').map((p) => p.textContent)).toEqual(['Noch keine Messungen']); // Inhalt ist aufgebaut
    expect(root.children.some((c) => typeof c !== 'string' && c.textContent === 'Messungen')).toBe(false);
  });
});


describe('GeoJSON-Download im Viewer', () => {
  afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks(); });
  function aufbau(geojsonUrl?: string) {
    const knoten: Knoten[] = [];
    vi.stubGlobal('document', { createElement: (tag: string) => {
      const k = new Knoten(tag); knoten.push(k); return k;
    } });
    const blobs: Blob[] = [];
    vi.spyOn(URL, 'createObjectURL').mockImplementation(b => { blobs.push(b as Blob); return 'blob:download'; });
    vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => undefined);
    const notify = vi.fn();
    const root = new Knoten('div');
    attachMeasureList({ root: root as unknown as HTMLElement, geojsonUrl,
      store: new MeasureStore(), tool: { selection: () => null } as unknown as MeasureTool,
      manifest: { projectId: 'p', revision: 1 }, onChange: () => undefined, onToggle: () => undefined, notify });
    const button = root.find('button').find(b => b.textContent === 'GeoJSON')!;
    return { button, blobs, knoten, notify };
  }
  it('ohne Serverfreigabe lokaler Datei-Download ohne Anfrage', async () => {
    const fetch = vi.fn(); vi.stubGlobal('fetch', fetch);
    const t = aufbau(); t.button.click();
    expect(fetch).not.toHaveBeenCalled();
    expect(JSON.parse(await t.blobs[0]!.text())).toMatchObject({ type: 'FeatureCollection', features: [] });
    expect(t.knoten.find(k => k.tag === 'a')).toMatchObject({ href: 'blob:download', download: 'measurements-p-r1.geojson', geklickt: true });
  });
  it('freigegeben: Antwort als Datei, keine Navigation auf den API-Pfad', async () => {
    const daten = { type: 'FeatureCollection', features: [{ id: 'server' }] };
    const fetch = vi.fn().mockResolvedValue(new Response(JSON.stringify(daten)));
    vi.stubGlobal('fetch', fetch);
    const t = aufbau('/api/v1/projekte/p/export.geojson'); t.button.click();
    await vi.waitFor(() => expect(t.blobs).toHaveLength(1));
    expect(JSON.parse(await t.blobs[0]!.text())).toEqual(daten);
    expect(fetch).toHaveBeenCalledWith('/api/v1/projekte/p/export.geojson', expect.objectContaining({ credentials: 'same-origin' }));
    expect(t.knoten.find(k => k.tag === 'a')).toMatchObject({ href: 'blob:download', download: 'measurements-p-r1.geojson', geklickt: true });
    expect(t.notify).not.toHaveBeenCalled();
  });
  it.each([401,403,500])('HTTP %s meldet Fehler im Viewer und hält die Seite offen', async status => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify({ fehler: 'Nicht erlaubt' }), { status })));
    const t = aufbau('/api/v1/projekte/p/export.geojson'); t.button.click();
    await vi.waitFor(() => expect(t.notify).toHaveBeenCalledWith('GeoJSON-Export fehlgeschlagen: Nicht erlaubt'));
    expect(t.blobs).toEqual([]); expect(t.knoten.filter(k => k.tag === 'a')).toEqual([]);
    expect(t.button.disabled).toBe(false);
  });
  it('Netzausfall meldet Fehler im Viewer', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('offline')));
    const t = aufbau('/api/v1/projekte/p/export.geojson'); t.button.click();
    await vi.waitFor(() => expect(t.notify).toHaveBeenCalledWith(expect.stringContaining('Keine Verbindung')));
    expect(t.blobs).toEqual([]); expect(t.button.disabled).toBe(false);
  });
});
