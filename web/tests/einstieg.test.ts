import { afterEach, expect, it, vi } from 'vitest';

const zustand = vi.hoisted(() => ({ ereignisse: [] as string[] }));
function vorbereiten(): void {
  vi.resetModules(); zustand.ereignisse = [];
  vi.doMock('../src/start', () => { zustand.ereignisse.push('start'); return {}; });
}
afterEach(() => vi.unstubAllGlobals());

it.each(['/data/probe/', '/data/probe', '/data/gruppe/probe/'])('Bild vor weiteren Einstiegsmodulen: %s', async (paket) => {
  vorbereiten();
  const link: Record<string, string> = {};
  vi.stubGlobal('location', { search: `?p=${encodeURIComponent(paket)}`, href: 'https://example.test/ansicht' });
  vi.stubGlobal('document', { createElement: () => link, head: { append: () => zustand.ereignisse.push('bild') } });
  await import('../src/einstieg');
  await vi.waitFor(() => expect(zustand.ereignisse).toEqual(['bild', 'start']));
  expect(link).toMatchObject({ rel: 'preload', as: 'image', fetchPriority: 'high',
    href: `https://example.test${paket.replace(/\/$/, '')}/vorschau.webp` });
});

it('ohne gewählten Paketpfad kein spekulativer Abruf vor der Moduserkennung', async () => {
  vorbereiten();
  const createElement = vi.fn();
  vi.stubGlobal('location', { search: '', href: 'https://example.test/ansicht' });
  vi.stubGlobal('document', { createElement });
  await import('../src/einstieg');
  await vi.waitFor(() => expect(zustand.ereignisse).toEqual(['start']));
  expect(createElement).not.toHaveBeenCalled();
});
