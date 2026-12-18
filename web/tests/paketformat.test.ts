import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';
import { ManifestError, parseManifest } from '../src/manifest';
import v1 from './fixtures/manifest-v1.json';
import v2 from './fixtures/manifest-v2-migrated.json';
import design from './fixtures/manifest-v2-planmodell.json';
import { lesefelder } from './paketformatFelder';

const wurzel = new URL('../../', import.meta.url);
const doku = readFileSync(new URL('docs/public/paketformat.md', wurzel), 'utf8');
const block = /<!-- leser-felder -->\s*```json\n([\s\S]*?)\n```/.exec(doku);
if (!block) throw new Error('Maschinenlesbare Feldtabelle fehlt');
const inventar = JSON.parse(block[1]!) as { typescript: Record<string, Record<string, string[]>> };

// Nur numerische Listen-/Vektorindizes; benannte Felder über FACES werden aufgelöst.
const ausnahmen: Record<string, Record<string, string>> = {
  'web/src/manifest.ts': {
    'parseInitialView:(iv.target as Vec3)[i]': 'Numerischer Vektorindex beim Positionsvergleich.',
    'parseV2:(l.boundsWorld as Vec3[])[1]![i]': 'Numerischer Vektorindex beim Vergleich der Grenzen.',
  },
  'web/src/stations.ts': {
    'parsePanorama:levels[i - 1]': 'Vorherige Stufe in der numerisch indizierten Liste.',
    'parsePanorama:images[i as number]': 'Geprüfter Bildindex aus faceImages, kein Feldname.',
  },
  'web/src/images.ts': {
    'parseImage:levels[k - 1]': 'Vorherige Stufe in der numerisch indizierten Liste.',
  },
};

const wertelisten: Record<string, string> = {
  'splats.format': 'layers.2.format',
  'splats.shDegree': 'layers.2.shDegree',
  'splats.lodMethod': 'layers.2.lodMethod',
  'mesh-tiles.format': 'layers.3.format',
  'mesh.previewColor': 'layers.1.previewColor',
  'provenance.kind': 'layers.1.provenance.kind',
  'conversion.mode': 'conversion.mode',
  'accuracy.absolute.status': 'layers.1.provenance.accuracy.absolute.status',
  'accuracy.scale.status': 'layers.1.provenance.accuracy.scale.status',
  'frame.unit': 'frame.unit',
  'topview.pixelAnchor': 'topview.pixelAnchor',
};

function geschlosseneWerte(text: string): Record<string, string[]> {
  const tabelle = /<!-- geschlossene-wertelisten -->([\s\S]*?)<!-- \/geschlossene-wertelisten -->/.exec(text)?.[1];
  if (!tabelle) throw new Error('Wertelistendokumentation fehlt');
  return Object.fromEntries([...tabelle.matchAll(/^\| `([^`]+)`[^|]*\| ([^|]+)\|/gm)]
    .map((zeile): [string, string[]] => [zeile[1]!, [...zeile[2]!.matchAll(/`([^`]+)`/g)].map(w => w[1]!)]));
}

function paketMitWert(pfad: string, wert: string | number): unknown {
  const provenance = { kind: 'scan', interpolated: false, scaleVerified: false, scaleSource: 'unbekannt' };
  const boundsWorld = [[0, 0, 0], [1, 1, 1]];
  const paket = structuredClone({ ...v2, layers: [v2.layers[0], {
    id: 'netz', kind: 'mesh', format: 'gltf', url: 'netz.glb', previewUrl: 'vorschau.glb',
    triangleCount: 1, positionStepM: 0.001, boundsWorld, previewColor: 'texture',
    provenance: { ...provenance, accuracy: {
      absolute: { status: 'none', n: 1, rmse: { x: 0, y: 0, z: 0 }, max: { xy: 0, z: 0 } },
      scale: { status: 'none', maxErrorPct: 0 },
    } },
  }, {
    id: 'splat', kind: 'splats', format: 'rad', url: 'modell.rad', chunkCount: 1,
    lodMethod: 'bhatt-lod', shDegree: 0, splatCount: 1, sizeBytes: 1, boundsWorld,
    frameCheck: { ok: true, samples: 1000, p50M: 0, p95M: 0 },
  }, {
    id: 'kacheln', kind: 'mesh-tiles', format: '3dtiles', url: 'tileset.json',
    triangleCount: 1, positionStepM: 0.001, boundsWorld, provenance,
    crs: 'EPSG:25833', heightSystem: 'DHHN2016',
  }] });
  const segmente = pfad.split('.');
  let objekt = paket as unknown as Record<string, unknown>;
  for (const segment of segmente.slice(0, -1)) objekt = objekt[segment] as Record<string, unknown>;
  objekt[segmente.at(-1)!] = wert;
  return paket;
}

describe('Paketformat-Dokumentation', () => {
  it('erfasst auch verschachtelte Zugriffe, optionale Ketten und Destrukturierung', () => {
    const felder = lesefelder('function parseTest(m) { const { title: titel } = m; return m.frame?.crs.wkt; }');
    expect(felder['parseTest:m']).toEqual(['frame', 'title']);
    expect(felder['parseTest:m.frame']).toEqual(['crs']);
    expect(felder['parseTest:m.frame.crs']).toEqual(['wkt']);
  });
  it.each(['const innen = () => raw.neu;', 'function innen() { return raw.neu; }',
    'const innen = function() { return raw.neu; };'])('ordnet verschachtelte Funktionen dem Leser zu: %s', innen => {
    const alt = lesefelder('function parseTest(raw) { return raw.alt; }');
    const neu = lesefelder(`function parseTest(raw) { ${innen} return raw.alt; }`);
    expect(neu['parseTest:raw']).toEqual(['alt', 'neu']);
    expect(neu).not.toEqual(alt);
  });
  it('löst konstante Wertelisten auf und meldet Änderungen daran', () => {
    const quelle = "const FACES = ['px', 'nx'] as const; function parseTest(dirs) { for (const name of FACES) dirs[name]; }";
    expect(lesefelder(quelle)).toEqual({ 'parseTest:dirs': ['nx', 'px'] });
    expect(lesefelder(quelle.replace("'nx'", "'ny'"))).not.toEqual(lesefelder(quelle));
    expect(() => lesefelder(quelle.replace('of FACES', 'of unbekannt'))).toThrow('Unaufgelöste');
  });
  it('verlangt begründete und verwendete Ausnahmen für dynamische Schlüssel', () => {
    const quelle = 'function parseTest(raw, key) { return raw[key]; }';
    expect(() => lesefelder(quelle)).toThrow('parseTest:raw[key]');
    expect(() => lesefelder(quelle, { 'parseTest:raw[key]': '' })).toThrow('Unaufgelöste');
    const erlaubt = { 'parseTest:raw[key]': 'Synthetische Ausnahme zum Test des Wächters.' };
    expect(lesefelder(quelle, erlaubt)).toEqual({});
    expect(() => lesefelder('function parseTest(raw) { return raw.feld; }', erlaubt)).toThrow('Ungenutzte');
  });
  it('dokumentiert alle geprüften geschlossenen Wertelisten; fehlende Zeile fällt auf', () => {
    const werte = geschlosseneWerte(doku);
    expect(Object.keys(werte).sort()).toEqual(Object.keys(wertelisten).sort());
    const ohneZeile = doku.replace(/^\| `splats.format`.*\n/m, '');
    expect(Object.keys(geschlosseneWerte(ohneZeile)).sort()).not.toEqual(Object.keys(wertelisten).sort());
  });
  for (const [name, pfad] of Object.entries(wertelisten)) {
    it(`${name}: dokumentierte Werte laden, neuer Wert verhindert das ganze Paket`, () => {
      const werte = geschlosseneWerte(doku)[name];
      expect(werte?.length).toBeGreaterThan(0);
      for (const wert of werte!) {
        const paket = paketMitWert(pfad, name === 'splats.shDegree' ? Number(wert) : wert);
        expect(parseManifest(paket).layers).toHaveLength(4);
      }
      expect(() => parseManifest(paketMitWert(pfad, name === 'splats.shDegree' ? 4 : 'neu')))
        .toThrow(ManifestError);
    });
  }
  for (const [pfad, felder] of Object.entries(inventar.typescript)) {
    const quelle = readFileSync(new URL(pfad, wurzel), 'utf8');
    it(`${pfad}: dokumentierte Felder entsprechen dem Leser`, () => {
      expect(lesefelder(quelle, ausnahmen[pfad])).toEqual(felder);
    });
    it(`${pfad}: neue und entfernte Parserfelder ohne Doku fallen auf`, () => {
      const neu = quelle + '\nfunction parseNegativ(raw: unknown) { return raw.undokumentiert; }';
      expect(lesefelder(neu, ausnahmen[pfad])).not.toEqual(felder);
      // Einen wirklich vorhandenen Zugriff umbenennen; keine Änderung an der Produktionsdatei.
      const key = Object.keys(felder)[0]!;
      const feld = felder[key]![0]!;
      expect(lesefelder(quelle.replaceAll(`.${feld}`, '.undokumentiert'), ausnahmen[pfad])).not.toEqual(felder);
    });
    for (const key of Object.keys(ausnahmen[pfad] ?? {})) {
      it(`${pfad}: fehlende Ausnahme ${key} fällt auf`, () => {
        const weniger = { ...ausnahmen[pfad] };
        delete weniger[key];
        expect(() => lesefelder(quelle, weniger)).toThrow('Unaufgelöste');
      });
    }
  }
  it('Doku-Beispiel und historische synthetische Fixtures werden tatsächlich gelesen', () => {
    const beispiel = JSON.parse(/```json\n([\s\S]*?)\n```/.exec(doku)![1]!) as { frame: Record<string, unknown> };
    for (const roh of [beispiel, v1, v2, design]) expect(parseManifest(roh).layers.length).toBeGreaterThan(0);
    expect(() => parseManifest({ ...beispiel, frame: { ...beispiel.frame, unit: 'feet' } })).toThrow();
    expect(parseManifest(v1).frame).toEqual(parseManifest(v2).frame);
  });
});
