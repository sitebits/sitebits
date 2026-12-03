import { describe, expect, it } from 'vitest';
import { DeskriptorFehler, kachelVorlage, leseDeskriptor, MAX_BLAETTER, nichtFreigegeben, stufen } from '../src/plan/deskriptor';
import { blattAnzahl, planHref, planLinks } from '../src/plan/link';
import { kennzeichnung, laengeText, leiste } from '../src/plan/massstab';
import { leseHash, projektAusSuche, schreibeHash } from '../src/plan/zustand';
import { parseViews2d } from '../src/manifest';
import { planLink } from '../src/portal/karten';

// Synthetisches Blatt wie vom Import (scanview_import/ansicht2d.py) für ein 400 × 200-Bild geschrieben.
const blatt = (extra: Record<string, unknown> = {}, tiles: Record<string, unknown> = {}): Record<string, unknown> => ({
  id: 'eg', title: 'Grundriss EG', kind: 'plan', path: 'ansichten2d/eg/',
  tiles: { scheme: 'xyz-pixel', url: 'ansichten2d/eg/{z}/{x}/{y}.webp', format: 'webp', tileSizePx: 256, levels: 2, resolutions: [2, 1], count: 3, sizeBytes: 30, ...tiles },
  widthPx: 400, heightPx: 200, pxPerM: 100, scale: { denominator: 100, dpi: 254 },
  source: { format: 'PNG', sizeBytes: 1, sha256: 'a'.repeat(64) }, georef: null, ...extra,
});
const deskriptor = (views: unknown[]): unknown => ({ formatVersion: 1, views });

describe('leseDeskriptor', () => {
  it('übernimmt ein gültiges Blatt', () => {
    const d = leseDeskriptor(deskriptor([blatt()]));
    expect(d.verworfen).toBe(0);
    expect(d.blaetter).toEqual([{
      id: 'eg', titel: 'Grundriss EG', art: 'plan', breitePx: 400, hoehePx: 200, aufloesungen: [2, 1], format: 'webp',
      pxProM: 100, massstab: { n: 100, dpi: 254 }, georeferenziert: false,
    }]);
  });

  it('wirft bei falschem Format der Datei', () => {
    for (const roh of [null, [], 'x', { formatVersion: 2, views: [] }, { formatVersion: 1 }, { formatVersion: 1, views: {} }, { formatVersion: '1', views: [] }])
      expect(() => leseDeskriptor(roh), JSON.stringify(roh)).toThrow(DeskriptorFehler);
  });

  it('verwirft ungültige Blätter einzeln', () => {
    const schlecht: unknown[] = [
      'kein Objekt', null, [],
      blatt({ id: '../x' }), blatt({ id: 'EG' }), blatt({ id: 'a'.repeat(65) }), blatt({ id: 'a,b' }),
      blatt({ title: '' }), blatt({ title: '   ' }), blatt({ title: 5 }), blatt({ title: 'x'.repeat(201) }),
      blatt({ kind: 'karte' }),
      blatt({ widthPx: 0 }), blatt({ widthPx: 1.5 }), blatt({ widthPx: true }), blatt({ heightPx: -1 }), blatt({ widthPx: Number.MAX_VALUE }),
      blatt({ tiles: null }), blatt({}, { scheme: 'iiif' }), blatt({}, { tileSizePx: 512 }), blatt({}, { format: 'svg' }), blatt({}, { format: 'html' }),
      blatt({}, { levels: 3, resolutions: [4, 2, 1] }),      // passt nicht zur Bildgröße
      blatt({}, { resolutions: [1, 2] }),                    // falsche Reihenfolge
      blatt({}, { resolutions: [2] }),                       // falsche Länge
      blatt({}, { resolutions: [2, 0.5] }),
      blatt({}, { resolutions: 'x' }),
      blatt({ pxPerM: -1 }), blatt({ pxPerM: Number.POSITIVE_INFINITY }), blatt({ pxPerM: '100' }),
      blatt({ scale: { denominator: 0, dpi: 300 } }), blatt({ scale: { denominator: 100 } }), blatt({ scale: 'gross' }),
      blatt({}, { count: 0 }), blatt({}, { count: undefined }), blatt({}, { count: 2.5 }), // wie der Server (ansichten2d.py)
    ];
    const d = leseDeskriptor(deskriptor([blatt(), ...schlecht, blatt()]));
    expect(d.blaetter.map((b) => b.id)).toEqual(['eg']);
    expect(d.verworfen).toBe(schlecht.length + 1); // + Duplikat
  });

  it('baut die Kachel-URL selbst und ignoriert die URL aus der Datei', () => {
    const d = leseDeskriptor(deskriptor([blatt({}, { url: 'https://fremd.example.org/{z}/{x}/{y}.webp', format: 'png' })]));
    expect(kachelVorlage('/data/p1/', d.blaetter[0]!)).toBe('/data/p1/ansichten2d/eg/{z}/{x}/{y}.png');
  });

  it('Orthofotos aus dem eigenen Ordner (hinter der Freigabe), unabhängig von path/url in der Datei', () => {
    const d = leseDeskriptor(deskriptor([blatt({ id: 'luft', kind: 'orthophoto', path: 'ansichten2d/luft/' }, { url: 'ansichten2d/luft/{z}/{x}/{y}.webp' })]));
    expect(kachelVorlage('/data/p1/', d.blaetter[0]!)).toBe('/data/p1/orthofotos/luft/{z}/{x}/{y}.webp');
  });

  it('kennzeichnet nur Orthofotos ohne Freigabe als gesperrt', () => {
    const [plan, ortho] = leseDeskriptor(deskriptor([blatt(), blatt({ id: 'luft', kind: 'orthophoto' })])).blaetter;
    expect(nichtFreigegeben(ortho!, false)).toBe(true);
    expect(nichtFreigegeben(ortho!, true)).toBe(false);
    expect(nichtFreigegeben(ortho!, undefined)).toBe(false); // unbekannt: Server sperrt die Kacheln ohnehin
    expect(nichtFreigegeben(plan!, false)).toBe(false);      // Pläne nie
  });

  it('leitet px/m aus Maßstab und dpi ab, wenn pxPerM fehlt; ohne beides kein Maßstab', () => {
    const d = leseDeskriptor(deskriptor([blatt({ pxPerM: null }), blatt({ id: 'og', pxPerM: null, scale: null })]));
    expect(d.blaetter[0]!.pxProM).toBeCloseTo(254 / 0.0254 / 100, 9);
    expect(d.blaetter[1]!.pxProM).toBeNull();
    expect(d.blaetter[1]!.massstab).toBeNull();
  });

  it('begrenzt die Zahl der Blätter', () => {
    const viele = Array.from({ length: MAX_BLAETTER + 3 }, (_, i) => blatt({ id: `b${i}` }));
    const d = leseDeskriptor(deskriptor(viele));
    expect(d.blaetter).toHaveLength(MAX_BLAETTER);
    expect(d.verworfen).toBe(3);
  });

  it('rechnet die Stufen wie der Import', () => {
    expect([stufen(1, 1), stufen(256, 256), stufen(257, 3), stufen(513, 257), stufen(400, 200), stufen(8192, 8192)]).toEqual([1, 1, 2, 3, 2, 6]);
  });
});

describe('Hash-Zustand', () => {
  it('liest und schreibt Blatt, Mitte und Zoom (Rundreise)', () => {
    const h = schreibeHash({ blatt: 'eg', mitte: [123.456, 78.04], zoom: 2.3456 });
    expect(h).toBe('#b=eg&x=123.5&y=78&z=2.35');
    expect(leseHash(h)).toEqual({ blatt: 'eg', mitte: [123.5, 78], zoom: 2.35 });
  });

  it('leerer Zustand ergibt leeren Hash', () => {
    expect(schreibeHash({})).toBe('');
    expect(leseHash('')).toEqual({});
    expect(schreibeHash({ mitte: [-0.01, 0], zoom: -0.001 })).toBe('#x=0&y=0&z=0');
  });

  it('verwirft ungültige Teile einzeln', () => {
    expect(leseHash('#b=../x&x=1&y=2&z=3')).toEqual({ mitte: [1, 2], zoom: 3 });
    expect(leseHash('#b=eg&x=1&z=3')).toEqual({ blatt: 'eg', zoom: 3 });          // y fehlt → keine Mitte
    expect(leseHash('#b=eg&x=1e3&y=2&z=Infinity')).toEqual({ blatt: 'eg' });
    expect(leseHash('#b=eg&x=0x10&y=2')).toEqual({ blatt: 'eg' });
    expect(leseHash(`#x=${2 ** 31}&y=0&z=99`)).toEqual({});
    expect(leseHash('#b=%3Cscript%3E')).toEqual({});
  });

  it('Projekt-ID nur nach der Regel des Servers', () => {
    expect(projektAusSuche('?p=projekt-1')).toBe('projekt-1');
    for (const s of ['', '?p=', '?p=../x', '?p=Projekt', '?p=/data/x/', `?p=${'a'.repeat(65)}`, '?p=-x'])
      expect(projektAusSuche(s), s).toBeNull();
  });

  it('Link der Projektkarte kodiert die ID', () => {
    expect(planLink('projekt-1')).toBe('/plan?p=projekt-1');
  });
});

describe('Maßstabsleiste', () => {
  it('wählt runde Längen bis zur Höchstbreite', () => {
    // 100 px/m, 1 Bildpixel je Schirmpixel → 1 cm je Schirmpixel, 150 px = 1,5 m → 1 m, 100 px.
    expect(leiste(1, 100)).toEqual({ laengeM: 1, breitePx: 100, text: '1 m' });
    expect(leiste(4, 100)).toEqual({ laengeM: 5, breitePx: 125, text: '5 m' });
    expect(leiste(0.125, 100)).toEqual({ laengeM: 0.1, breitePx: 80, text: '10 cm' });
    expect(leiste(1000, 1)!.text).toBe('100 km');
    expect(leiste(1, 1e5)!.text).toBe('1 mm');
    expect(leiste(3, 100)!.laengeM).toBe(2);
  });

  it('ohne gültige Eingaben keine Leiste', () => {
    for (const [r, p] of [[0, 100], [1, 0], [Number.NaN, 1], [1, Number.POSITIVE_INFINITY], [-1, 100]] as const) expect(leiste(r, p)).toBeNull();
  });

  it('Kennzeichnung „Modellmaß, vorläufig“ ohne Georeferenz', () => {
    const [mit, ohne, nur] = leseDeskriptor(deskriptor([blatt(), blatt({ id: 'og', pxPerM: null, scale: null }), blatt({ id: 'ug', scale: null })])).blaetter;
    expect(kennzeichnung(mit!)).toBe('Modellmaß, vorläufig (aus Planmaßstab 1:100 bei 254 dpi)');
    expect(kennzeichnung(nur!)).toBe('Modellmaß, vorläufig (aus dem beim Import angegebenen Wert)');
    expect(kennzeichnung(ohne!)).toBeNull();
    expect(kennzeichnung({ ...mit!, georeferenziert: true })).toBeNull();
    expect(laengeText(2500)).toBe('2,5 km');
  });
});

describe('views2d-Hinweis im Manifest', () => {
  it('nur mit fester URL und positiver Anzahl', () => {
    expect(parseViews2d({ url: 'ansichten2d.json', count: 2 })).toBe(2);
    for (const v of [undefined, null, 'x', {}, { url: 'ansichten2d.json', count: 0 }, { url: 'ansichten2d.json', count: 1.5 }, { url: '../x.json', count: 1 }, { url: 'ansichten2d.json', count: '1' }])
      expect(parseViews2d(v), JSON.stringify(v)).toBeUndefined();
  });
});

describe('Link „2D-Ansichten“ (Viewer-Menü und Projektkarte, eine Regel)', () => {
  const gueltig = deskriptor([blatt(), blatt({ id: 'luft', kind: 'orthophoto' })]);
  const href = '/plan?p=projekt-1';

  it('zeigt den Link mit Hinweis und gültigem Deskriptor, Anzahl aus dem Deskriptor', () => {
    expect(planLinks({ plattform: true, projektId: 'projekt-1', hinweis: 7, deskriptor: gueltig }))
      .toEqual([{ text: '2D-Ansichten (2)', href }]);
    expect(planHref('projekt-1')).toBe(href);
    expect(planLink('projekt-1')).toBe(planHref('projekt-1'));
  });

  it('kein Link außerhalb der Plattform, ohne Hinweis oder ohne gültiges Blatt', () => {
    const fall = (o: Partial<Parameters<typeof planLinks>[0]>): unknown =>
      planLinks({ plattform: true, projektId: 'projekt-1', hinweis: 1, deskriptor: gueltig, ...o });
    expect(fall({ plattform: false })).toEqual([]);
    expect(fall({ hinweis: undefined })).toEqual([]);
    for (const d of [null, undefined, 'x', [], { formatVersion: 2, views: [blatt()] }, deskriptor([]), deskriptor([blatt({ kind: 'karte' })]), deskriptor([blatt({}, { count: 0 })])])
      expect(fall({ deskriptor: d }), JSON.stringify(d)).toEqual([]);
  });

  it('zählt nur gültige, eindeutige Blätter', () => {
    expect(blattAnzahl(deskriptor([blatt(), blatt(), blatt({ id: '../x' })]))).toBe(1);
    expect(blattAnzahl({ formatVersion: 1 })).toBe(0);
  });
});
