// Absichtlich winzig: kein Manifestparser, keine Moduserkennung, keine 3D-Abhängigkeiten.
// Der Browser beginnt den Bildabruf, bevor er die weiteren Einstiegsmodule lädt/ausführt.
export {};
const paket = new URLSearchParams(location.search).get('p');
if (paket) {
  const vorladen = document.createElement('link');
  vorladen.rel = 'preload';
  vorladen.as = 'image';
  vorladen.fetchPriority = 'high';
  vorladen.href = new URL('vorschau.webp', new URL(paket.endsWith('/') ? paket : `${paket}/`, location.href)).href;
  document.head.append(vorladen);
}
void import('./start').catch((e: unknown) => {
  document.getElementById('msg')!.textContent = e instanceof Error ? e.message : String(e);
});
