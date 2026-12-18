import { afterEach, expect, it, vi } from 'vitest';
import { attachMinimap } from '../src/minimap';

afterEach(() => vi.unstubAllGlobals());

it('lädt die große Draufsicht nur auf Wunsch; Fehler erlaubt einen erneuten Versuch', () => {
  const klicks: (() => void)[] = [];
  const canvas = { style: {}, getContext: () => null, addEventListener: vi.fn() };
  const button = { disabled: false, remove: vi.fn(), addEventListener: (_: string, f: () => void) => klicks.push(f) };
  vi.stubGlobal('document', { createElement: (tag: string) => tag === 'canvas' ? canvas : button });
  vi.stubGlobal('window', { devicePixelRatio: 1 });
  const bilder: { src: string; onload?: () => void; onerror?: () => void }[] = [];
  vi.stubGlobal('Image', class { src = ''; constructor() { bilder.push(this); } });
  const host = { append: vi.fn(), appendChild: vi.fn() };
  attachMinimap(host as unknown as HTMLElement, 'https://example.test/data/probe/', {
    topview: { url: 'topview.png', widthPx: 20, heightPx: 20, pixelSizeM: 1, upperLeftWorld: [0, 20], pixelAnchor: 'edge', zMaxWorld: 10 },
  }, [[0, 0, 0], [20, 20, 10]], [], vi.fn());
  expect(bilder).toHaveLength(0); // Negativkontrolle: Aufbau allein darf kein Image anlegen.
  klicks[0]!(); klicks[0]!();
  expect(bilder).toHaveLength(1);
  expect(bilder[0]!.src).toBe('https://example.test/data/probe/topview.png');
  expect(button.disabled).toBe(true);
  bilder[0]!.onerror!();
  expect(button.disabled).toBe(false);
  klicks[0]!(); bilder[1]!.onload!();
  expect(button.remove).toHaveBeenCalledOnce();
});

it('ohne topview nur Umriss und Standpunkte, kein Ladebutton und kein Bildabruf', () => {
  vi.stubGlobal('document', { createElement: () => ({ style: {}, getContext: () => null, addEventListener: vi.fn() }) });
  vi.stubGlobal('window', { devicePixelRatio: 1 });
  const image = vi.fn(); vi.stubGlobal('Image', image);
  const host = { append: vi.fn(), appendChild: vi.fn() };
  attachMinimap(host as unknown as HTMLElement, 'https://example.test/data/probe/', {}, [[0, 0, 0], [20, 20, 10]], [], vi.fn());
  expect(image).not.toHaveBeenCalled(); expect(host.append).not.toHaveBeenCalled();
});
