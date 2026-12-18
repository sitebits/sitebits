import { describe, expect, it, vi } from 'vitest';
import { readFileSync } from 'node:fs';
import { runInNewContext } from 'node:vm';
import ts from 'typescript';
import { beobachteStartEbenen, messhaken, sofortbild } from '../src/ersterEindruck';

function aufbau(url: string | undefined = '/data/probe/vorschau.webp', reduziert = false) {
  let aufloesen!: () => void;
  let ablehnen!: () => void;
  const decode = new Promise<void>((ja, nein) => { aufloesen = ja; ablehnen = nein; });
  const klassen = new Set<string>();
  const bild = { hidden: false, alt: '', src: '', fetchPriority: '', isConnected: false, className: '',
    classList: { add: (k: string) => klassen.add(k) }, decode: vi.fn(() => decode),
    remove: vi.fn(() => { bild.isConnected = false; }) };
  const view = { setAttribute: vi.fn(), append: vi.fn(() => { bild.isConnected = true; }) };
  const meldung = { textContent: 'Lade Projekt …', classList: { add: vi.fn(), remove: vi.fn() } };
  const frames: FrameRequestCallback[] = [];
  const spaeter = vi.fn<(cb: () => void, ms: number) => void>();
  let jetzt = 100;
  const api = sofortbild({ url, view: view as unknown as HTMLElement,
    meldung: meldung as unknown as HTMLElement, bild: bild as unknown as HTMLImageElement }, {
    jetzt: () => jetzt, frame: cb => frames.push(cb), reduziert: () => reduziert, spaeter,
  });
  return { api, bild, view, meldung, klassen, spaeter,
    decodieren: async () => { aufloesen(); await decode; },
    fehler: async () => { ablehnen(); await decode.catch(() => undefined); await Promise.resolve(); },
    frame: (t: number) => { jetzt = t; const wartend = frames.splice(0); wartend.forEach(cb => cb(t)); },
  };
}

describe('Sofortbild', () => {
  // Den echten exportierten Startabschluss isolieren: die GPU/UI-Initialisierung wird ersetzt,
  // der Startabschluss aus main.ts und das Sofortbild laufen unverändert (kein WebGL in Node).
  function startMit(startViewer: () => Promise<void>, vorzeitigesAusblenden = false) {
    const quelle = ts.createSourceFile('main.ts', readFileSync(new URL('../src/main.ts', import.meta.url), 'utf8'), ts.ScriptTarget.Latest, true);
    const start = quelle.statements.find((s): s is ts.FunctionDeclaration => ts.isFunctionDeclaration(s) && s.name?.text === 'start');
    if (!start) throw new Error('Exportierter Startabschluss fehlt');
    let text = start.getText(quelle).replace(/^export /, '');
    if (vorzeitigesAusblenden) text = text.replace('o.eindruck.startAbgeschlossen();', 'o.eindruck.ausblenden();');
    const js = ts.transpileModule(text, { compilerOptions: { target: ts.ScriptTarget.ES2022 } }).outputText;
    return runInNewContext(`${js}\nstart`, { startViewer }) as (o: { eindruck: ReturnType<typeof sofortbild> }) => Promise<void>;
  }

  it('main.start erhält das Sofortbild bis zum späteren Objektbild samt Überblendung', async () => {
    const s = aufbau(); await s.decodieren(); s.frame(200); s.frame(216);
    await startMit(() => Promise.resolve())({ eindruck: s.api });
    expect(s.bild.isConnected).toBe(true);
    expect(s.api.marken.erstesBildMs).toBeNull();
    expect(s.view.setAttribute).toHaveBeenLastCalledWith('aria-busy', 'true');
    expect(s.spaeter).toHaveBeenCalledWith(expect.any(Function), 30_000);
    s.frame(500); s.api.erstesBild();
    expect(s.api.marken.erstesBildMs).toBe(500);
    expect(s.klassen.has('sv-sofortbild-fertig')).toBe(true);
    expect(s.bild.isConnected).toBe(true);
    s.spaeter.mock.calls.find(([, ms]) => ms === 240)![0]();
    expect(s.bild.isConnected).toBe(false);
  });

  it('Negativkontrolle: vorzeitiges Ausblenden am Startende verletzt die Bleibeprüfung', async () => {
    const s = aufbau(); await s.decodieren(); s.frame(200); s.frame(216);
    await startMit(() => Promise.resolve(), true)({ eindruck: s.api });
    expect(() => expect(s.bild.isConnected).toBe(true)).toThrow();
    expect(s.api.marken.erstesBildMs).toBeNull();
  });

  it('Startfehler entfernt das Sofortbild ohne Erfolgsmessung', async () => {
    const s = aufbau(); await s.decodieren(); s.frame(200); s.frame(216);
    const problem = new Error('Chunk-Import gescheitert');
    await expect(startMit(() => Promise.reject(problem))({ eindruck: s.api })).rejects.toBe(problem);
    expect(s.bild.isConnected).toBe(false);
    expect(s.api.marken.erstesBildMs).toBeNull();
    expect(s.spaeter).not.toHaveBeenCalled();
  });

  it('Obergrenze beginnt erst nach Startende und lässt ein späteres echtes Bild messbar', async () => {
    const s = aufbau(); await s.decodieren(); s.frame(200); s.frame(216);
    let fertig!: () => void;
    const lauf = startMit(() => new Promise<void>(ja => { fertig = ja; }))({ eindruck: s.api });
    expect(s.spaeter).not.toHaveBeenCalled();
    fertig(); await lauf;
    s.api.startAbgeschlossen();
    expect(s.spaeter).toHaveBeenCalledTimes(1);
    expect(s.spaeter.mock.calls[0]![1]).toBe(30_000);
    s.frame(30_216); s.spaeter.mock.calls[0]![0]();
    expect(s.bild.isConnected).toBe(false);
    expect(s.api.marken.erstesBildMs).toBeNull();
    expect(s.view.setAttribute).toHaveBeenLastCalledWith('aria-busy', 'false');
    s.frame(31_000); s.api.erstesBild();
    expect(s.api.marken.erstesBildMs).toBe(31_000);
  });

  it.each([false, true])('Startende und Obergrenze kürzen keine laufende Überblendung (Bild vor Startende=%s)', async (vorher) => {
    const s = aufbau(); await s.decodieren(); s.frame(200); s.frame(216);
    if (vorher) s.api.erstesBild();
    await startMit(() => Promise.resolve())({ eindruck: s.api });
    if (!vorher) {
      s.api.erstesBild();
      s.spaeter.mock.calls.find(([, ms]) => ms === 30_000)![0]();
    }
    expect(s.bild.isConnected).toBe(true);
    expect(s.klassen.has('sv-sofortbild-fertig')).toBe(true);
    s.spaeter.mock.calls.find(([, ms]) => ms === 240)![0]();
    expect(s.bild.isConnected).toBe(false);
  });

  it.each(['vor-decode', 'vor-frame', 'nach-einhängen'] as const)('Rückfall ohne Objektbild: %s', async (wann) => {
    const s = aufbau();
    if (wann !== 'vor-decode') await s.decodieren();
    if (wann === 'nach-einhängen') { s.frame(200); s.frame(216); }
    s.meldung.textContent = 'Mesh nicht ladbar';
    s.api.ausblenden();
    await s.decodieren(); s.api.projekt('Testmodell'); s.frame(300); s.frame(316);
    expect(s.bild.isConnected).toBe(false);
    expect(s.api.marken.erstesBildMs).toBeNull();
    expect(s.view.setAttribute).toHaveBeenLastCalledWith('aria-busy', 'false');
    expect(s.meldung.textContent).toBe('Mesh nicht ladbar');
    // Gegenprobe: ein späteres echtes Bild muss weiter messbar bleiben.
    s.api.erstesBild();
    expect(s.api.marken.erstesBildMs).toBe(316);
    expect(s.spaeter).not.toHaveBeenCalled();
  });
  it('zeigt das autorisierte Bild vor Sitzung/Manifest, misst nach dem Paint und ergänzt den Titel', async () => {
    const s = aufbau();
    expect(s.bild.src).toBe('/data/probe/vorschau.webp');
    expect(s.bild.fetchPriority).toBe('high');
    expect(s.view.setAttribute).toHaveBeenLastCalledWith('aria-busy', 'true');
    s.frame(150);
    expect(s.view.append).not.toHaveBeenCalled(); // Ohne decode ist kein Bild sichtbar.
    await s.decodieren();
    s.frame(200);
    expect(s.bild.alt).toBe('Projektvorschau');
    expect(s.bild.hidden).toBe(false);
    expect(s.api.marken.vorschauMs).toBeNull();
    s.frame(216);
    expect(s.api.marken.vorschauMs).toBe(216);
    s.api.projekt('Testmodell');
    s.frame(240);
    expect(s.bild.alt).toBe('Ansicht: Testmodell');
    expect(s.bild.hidden).toBe(false);
    s.frame(256);
    expect(s.api.marken).toEqual({ vorschauMs: 216, erstesBildMs: null });
    s.api.erstesBild();
    expect(s.api.marken.erstesBildMs).toBe(256);
    expect(s.meldung.textContent).toBe('');
    expect(s.view.setAttribute).toHaveBeenLastCalledWith('aria-busy', 'false');
    expect(s.klassen.has('sv-sofortbild-fertig')).toBe(true);
    expect(s.bild.isConnected).toBe(true);
    expect(s.spaeter).toHaveBeenCalledWith(expect.any(Function), 240);
    s.spaeter.mock.calls[0]![0]();
    expect(s.bild.isConnected).toBe(false);
    s.frame(800); s.api.erstesBild();
    expect(s.api.marken.erstesBildMs).toBe(256); // Keine spätere Überschreibung.
  });

  it('später bekannter Paketpfad startet genau einen Abruf; nach Abbruch keinen', () => {
    const s = aufbau('');
    expect(s.bild.decode).not.toHaveBeenCalled();
    s.api.laden('/data/probe/vorschau.webp');
    s.api.laden('/data/anderes/vorschau.webp');
    expect(s.bild.src).toBe('/data/probe/vorschau.webp');
    expect(s.bild.decode).toHaveBeenCalledOnce();
    const t = aufbau(''); t.api.abbrechen(); t.api.laden('/bild.webp');
    expect(t.bild.decode).not.toHaveBeenCalled();
  });

  it('erstes Bild löscht keinen inzwischen gesetzten Fehler oder Messhinweis', () => {
    const s = aufbau(''); s.meldung.textContent = 'Messpunkt nicht gefunden';
    s.api.erstesBild(); expect(s.meldung.textContent).toBe('Messpunkt nicht gefunden');
  });

  it('Manifest allein zeigt kein noch undekodiertes Bild', async () => {
    const s = aufbau(); s.api.projekt('Testmodell'); s.frame(200);
    expect(s.view.append).not.toHaveBeenCalled();
    await s.decodieren(); s.frame(300); s.frame(316);
    expect(s.api.marken.vorschauMs).toBe(316);
  });

  it('reduced motion entfernt sofort, ohne Überblendung oder Timer', async () => {
    const s = aufbau('/bild.webp', true); s.api.projekt('Testmodell');
    await s.decodieren(); s.frame(200); s.frame(216); s.api.erstesBild();
    expect(s.bild.isConnected).toBe(false);
    expect(s.klassen.has('sv-sofortbild-fertig')).toBe(false);
    expect(s.spaeter).not.toHaveBeenCalled();
  });

  it('ohne Bild kein Abruf und kein Vorschaumesswert, echtes Bild wird trotzdem gemessen', () => {
    const s = aufbau(''); s.api.projekt('Testmodell'); s.frame(200); s.api.erstesBild();
    expect(s.bild.decode).not.toHaveBeenCalled();
    expect(s.view.append).not.toHaveBeenCalled();
    expect(s.api.marken).toEqual({ vorschauMs: null, erstesBildMs: 200 });
  });

  it('404/Decode-Fehler bleibt still, aria-busy gilt weiter bis zum echten Bild', async () => {
    const s = aufbau(); s.api.projekt('Testmodell'); await s.fehler(); s.frame(200);
    expect(s.view.append).not.toHaveBeenCalled();
    expect(s.api.marken).toEqual({ vorschauMs: null, erstesBildMs: null });
    expect(s.view.setAttribute).toHaveBeenLastCalledWith('aria-busy', 'true');
    s.api.erstesBild();
    expect(s.api.marken.erstesBildMs).toBe(200);
  });

  it.each(['vor-decode', 'vor-frame', 'nach-einhängen'] as const)('schnelleres 3D verhindert spätes Aufblitzen: %s', async (wann) => {
    const s = aufbau(); s.api.projekt('Testmodell');
    if (wann !== 'vor-decode') await s.decodieren();
    if (wann === 'nach-einhängen') s.frame(200);
    s.api.erstesBild();
    await s.decodieren(); s.frame(300); s.frame(316);
    expect(s.bild.isConnected).toBe(false);
    expect(s.api.marken.vorschauMs).toBeNull();
    expect(s.spaeter).not.toHaveBeenCalled();
  });

  it('Abbruch/ungültiges Projekt hinterlässt weder Bild noch Erfolgsmessung', async () => {
    const s = aufbau(); s.api.abbrechen(); s.api.projekt('Testmodell');
    await s.decodieren(); s.frame(200); s.api.erstesBild();
    expect(s.view.append).not.toHaveBeenCalled();
    expect(s.api.marken).toEqual({ vorschauMs: null, erstesBildMs: null });
    expect(s.view.setAttribute).toHaveBeenLastCalledWith('aria-busy', 'false');
  });

  it('Messhaken ergänzt und erhält denselben live aktualisierten Markenbehälter', () => {
    const ziel: { __scanview?: object } = {};
    const s = aufbau(''); messhaken(ziel, { ersterEindruck: s.api.marken });
    const referenz = ziel.__scanview;
    messhaken(ziel, { viewer: 'bereit' }); s.api.erstesBild();
    expect(ziel.__scanview).toBe(referenz);
    expect(ziel.__scanview).toEqual({ ersterEindruck: { vorschauMs: null, erstesBildMs: 100 }, viewer: 'bereit' });
    let stufe = 'none';
    messhaken(ziel, { get mesh() { return stufe; } });
    stufe = 'preview';
    expect(ziel.__scanview).toHaveProperty('mesh', 'preview');
  });
});


describe('Sofortbild folgt den räumlichen Ebenen', () => {
  it.each(['pointcloud', 'mesh', 'mesh-tiles', 'splats'])('%s bleibt beim Start möglich; letzte ausgeblendete Ebene entfernt das Bild', async kind => {
    const s = aufbau(); await s.decodieren(); s.frame(200); s.frame(216);
    const e = { id: 'objekt', title: 'Objekt', kind, supported: true, visible: true, opacity: 1 };
    let aendern!: () => void;
    beobachteStartEbenen({ entries: () => [e], onChange: cb => { aendern = cb; } }, s.api);
    expect(s.bild.isConnected).toBe(true);
    e.visible = false; aendern();
    expect(s.bild.isConnected).toBe(false);
    expect(s.api.marken.erstesBildMs).toBeNull();
  });

  it.each(['panoramas', 'images', 'unbekannt'])('%s allein ist kein kommendes Objektbild', async kind => {
    const s = aufbau(); await s.decodieren(); s.frame(200); s.frame(216);
    beobachteStartEbenen({ entries: () => [{ id: 'andere', title: 'Andere', kind, supported: true, visible: true, opacity: 1 }],
      onChange: vi.fn() }, s.api);
    expect(s.bild.isConnected).toBe(false);
    expect(s.api.marken.erstesBildMs).toBeNull();
  });

  it('Fehler einer Ebene lässt die andere laden; erst der letzte Ausfall entfernt das Bild', async () => {
    const s = aufbau(); await s.decodieren(); s.frame(200); s.frame(216);
    const ebenen = ['mesh', 'splats'].map(kind => ({ id: kind, title: kind, kind, supported: true, visible: true, opacity: 1 }));
    let aendern!: () => void;
    beobachteStartEbenen({ entries: () => ebenen, onChange: cb => { aendern = cb; } }, s.api);
    ebenen[0]!.supported = false; aendern();
    expect(s.bild.isConnected).toBe(true);
    ebenen[1]!.supported = false; aendern();
    expect(s.bild.isConnected).toBe(false);
    expect(s.api.marken.erstesBildMs).toBeNull();
  });

  it('leere oder vollständig transparente Ebenen entfernen ohne Erfolgsmessung', async () => {
    for (const ebenen of [[], [{ id: 'mesh', title: 'Mesh', kind: 'mesh', supported: true, visible: true, opacity: 0 }]]) {
      const s = aufbau(); await s.decodieren(); s.frame(200); s.frame(216);
      beobachteStartEbenen({ entries: () => ebenen, onChange: vi.fn() }, s.api);
      expect(s.bild.isConnected).toBe(false);
      expect(s.api.marken.erstesBildMs).toBeNull();
    }
  });
});
