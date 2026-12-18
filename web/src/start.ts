// Kleiner Einstieg ohne three/Giro3D: Vorschaubild und Projekt laden parallel zum 3D-Code.
import { sofortbild, messhaken } from './ersterEindruck';
import { loadManifest, resolveUrl } from './manifest';
import { erkenneModus, gastFetch } from './platform';
import { standardPaketPfad } from './standardpaket';

const msg = document.getElementById('msg')!;
const gewaehlt = new URLSearchParams(location.search).get('p');
const pkg = gewaehlt ?? standardPaketPfad(import.meta.env.VITE_STANDARDPAKET);
const base = new URL(pkg, location.href).toString();
const eindruck = sofortbild({ url: gewaehlt ? resolveUrl(base, 'vorschau.webp') : undefined,
  view: document.getElementById('view')!, meldung: msg, bild: new Image() });
messhaken(window as Window & { __scanview?: object }, { ersterEindruck: eindruck.marken });
msg.textContent = 'Lade Projekt …';

async function starten(): Promise<void> {
  // Fehler sofort behandeln, auch wenn die Sitzung/Projektdatei noch unterwegs ist.
  const viewerCode = import('./main').then((modul) => ({ modul }), (fehler: unknown) => ({ fehler }));
  const modus = await erkenneModus();
  if (modus.art === 'weiterleiten') { eindruck.abbrechen(); location.replace(modus.ziel); return; }
  if (!gewaehlt) eindruck.laden(resolveUrl(base, 'vorschau.webp'));
  const gast = modus.art === 'einzeln' ? modus.gast : undefined;
  const p = await loadManifest(base, gast ? gastFetch() : undefined);
  eindruck.projekt(p.title);
  const code = await viewerCode;
  if ('fehler' in code) throw code.fehler;
  await code.modul.start({ modus, base, p, eindruck });
}

void starten().catch((e: unknown) => {
  eindruck.abbrechen();
  msg.textContent = e instanceof Error ? e.message : String(e);
});
