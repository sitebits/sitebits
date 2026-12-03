import '../spleenStart';
// Portal-Einstieg: reine Routing-Verdrahtung nach location.pathname, DOM-Aufbau liegt in
// seiten.ts, Netzwerk in api.ts, Titel/Fußzeile/Instanz-Angaben in rahmen.ts.
import { ApiFehler, projekte, sitzung, type Sitzung } from './api';
import { zeigeBarrierefreiheit } from './barrierefreiheit';
import { bestaetigeAusHash, BESTAETIGEN_PRAEFIX, zeigeAbmelden } from './benachrichtigung';
import { zeigeZuPruefen } from './zuPruefen';
import { zeigeBefunde } from './befunde';
import { zeigeDokumente } from './dokumente';
import { baueFusszeile, ladeInstanz, OHNE_INSTANZ, seitenTitel, type Instanz } from './rahmen';
import { zeigeAnmelden, zeigeEinladung, zeigeStart } from './seiten';
import { zeigeProjektEinstellungen } from './projektEinstellungen';
import { zeigeMaengelliste } from './maengelliste';
import { zeigeTeilen } from './teilen';
import { zeigeVerlauf } from './verlauf';
import { zeigeUploads } from './uploads';
import { zeigeVerwaltung } from './verwaltung';
import { zielPfad } from './weiter';

async function fusszeile(instanzP: Promise<Instanz | null>, nutzer: Sitzung | null): Promise<void> {
  const fuss = document.getElementById('sv-fuss');
  if (!fuss) return;
  const instanz = (await instanzP) ?? OHNE_INSTANZ;
  baueFusszeile(fuss, {
    kontakt: instanz.kontakt, quelltextUrl: nutzer?.quelltextUrl ?? null, angemeldet: nutzer !== null,
    impressum: instanz.impressum, datenschutz: instanz.datenschutz,
  });
}

// Einladungslink hat die Form /einladung#t=<token> — der Token steht bewusst im Fragment, damit er
// nie im Server-/Proxy-Log landet (der Browser schickt Fragmente nie mit). token_urlsafe(32)
// erzeugt ausschließlich [A-Za-z0-9_-]; alles andere ist keine gültige Einladung.
function tokenAusHash(hash: string): string {
  return /^#t=([A-Za-z0-9_-]+)$/.exec(hash)?.[1] ?? '';
}

const MAIL_MERKER = 'sv-mail-bestaetigen';

function zuAnmelden(): void {
  // Bestätigungslink ohne Sitzung: das Fragment überlebt die Anmeldung nicht (und gehört nicht in
  // die Adresse der Anmeldeseite) — kurz im Tab merken, nach der Anmeldung auf der Startseite einlösen.
  if (location.hash.startsWith(BESTAETIGEN_PRAEFIX)) {
    try { sessionStorage.setItem(MAIL_MERKER, location.hash); } catch { /* ohne Speicher: Link erneut öffnen */ }
  }
  const weiter = encodeURIComponent(zielPfad(location.pathname + location.search, location.origin));
  location.href = `/anmelden?weiter=${weiter}`;
}

async function start(): Promise<void> {
  const root = document.getElementById('portal');
  if (!root) return;

  document.title = seitenTitel(location.pathname);
  // Öffentlich, ohne Anmeldung (wer an der Anmeldung scheitert, muss Barrieren melden können) — parallel zum Seitenaufbau.
  const instanzP = ladeInstanz();

  if (location.pathname === '/barrierefreiheit') {
    // Öffentlich: kein zuAnmelden(); angemeldet gibt es zusätzlich Quelltext-Link und Abmelden.
    const n = await sitzung();
    zeigeBarrierefreiheit(root, await instanzP);
    await fusszeile(instanzP, n);
    return;
  }

  if (location.pathname === '/einladung') {
    // Kein Fragment (z. B. nach Neuladen, s. u. replaceState) → null: eigene Meldung in seiten.ts.
    const token = location.hash === '' ? null : tokenAusHash(location.hash);
    history.replaceState(null, '', location.pathname + location.search);
    zeigeEinladung(root, token);
    await fusszeile(instanzP, null);
    return;
  }

  if (location.pathname === '/abmelden') {
    // E-Mails abbestellen (F8): Token im Fragment, ohne Anmeldung.
    zeigeAbmelden(root, location.hash);
    await fusszeile(instanzP, null);
    return;
  }

  if (location.pathname === '/teilen') {
    // Nur-Lese-Link (F28): Token im Fragment, ohne Anmeldung; die Seite nimmt das Fragment selbst weg.
    zeigeTeilen(root, location.hash);
    await fusszeile(instanzP, null);
    return;
  }

  if (location.pathname === '/anmelden') {
    zeigeAnmelden(root);
    await fusszeile(instanzP, null);
    return;
  }

  if (location.pathname === '/verlauf' || location.pathname === '/maengelliste') {
    const n = await sitzung();
    if (!n) {
      zuAnmelden();
      return;
    }
    const zeigen = location.pathname === '/maengelliste' ? zeigeMaengelliste : zeigeVerlauf;
    await zeigen(root, new URLSearchParams(location.search).get('p') ?? '');
    await fusszeile(instanzP, n);
    return;
  }

  if (location.pathname === '/zu-pruefen') {
    const n = await sitzung();
    if (!n) { zuAnmelden(); return; }
    await zeigeZuPruefen(root, new URLSearchParams(location.search).get('p') ?? '');
    await fusszeile(instanzP, n);
    return;
  }

  if (location.pathname === '/befunde') {
    const n = await sitzung();
    if (!n) {
      zuAnmelden();
      return;
    }
    const q = new URLSearchParams(location.search);
    await zeigeBefunde(root, q.get('p') ?? '', n.id ?? null, q.get('b'));
    await fusszeile(instanzP, n);
    return;
  }

  if (location.pathname === '/dokumente') {
    const n = await sitzung();
    if (!n) {
      zuAnmelden();
      return;
    }
    await zeigeDokumente(root, new URLSearchParams(location.search).get('p') ?? '');
    await fusszeile(instanzP, n);
    return;
  }

  if (location.pathname === '/projekt-einstellungen') {
    const n = await sitzung();
    if (!n) {
      zuAnmelden();
      return;
    }
    await zeigeProjektEinstellungen(root, new URLSearchParams(location.search).get('p') ?? '');
    await fusszeile(instanzP, n);
    return;
  }

  if (location.pathname === '/verwaltung') {
    const n = await sitzung();
    if (!n) {
      zuAnmelden();
      return;
    }
    await zeigeVerwaltung(root, n);
    await fusszeile(instanzP, n);
    return;
  }

  if (location.pathname === '/uploads') {
    const n = await sitzung();
    if (!n) {
      zuAnmelden();
      return;
    }
    await zeigeUploads(root, { importAn: n.importAn === true });
    await fusszeile(instanzP, n);
    return;
  }

  if (location.pathname === '/plan') {
    // Hier landet /plan nur, wenn der Webserver den eigenen Zweig der 2D-Ansicht (scanview.caddy, handle /plan)
    // noch nicht kennt und auf das Portal zurückfällt: klar sagen statt still die Projektliste zu zeigen.
    const n = await sitzung();
    if (!n) { zuAnmelden(); return; }
    zeigePlanFehlt(root);
    await fusszeile(instanzP, n);
    return;
  }

  const nutzer = await sitzung();
  if (!nutzer) {
    zuAnmelden();
    return;
  }

  try {
    const liste = await projekte();
    zeigeStart(root, nutzer, liste);
    await mailBestaetigen(root);
    // Bestätigungslink in einem schon offenen Portal-Tab: nur das Fragment ändert sich, kein Neuladen.
    window.addEventListener('hashchange', () => {
      if (location.hash.startsWith(BESTAETIGEN_PRAEFIX)) void mailBestaetigen(root);
    });
    await fusszeile(instanzP, nutzer);
  } catch (e) {
    if (e instanceof ApiFehler && e.status === 401) {
      zuAnmelden();
      return;
    }
    // Kopf-/Fußzeile (Abmelden, „?“) sollen auch dann bedienbar bleiben, wenn nur das Laden der
    // Projekte fehlschlägt — deshalb die normale Startseite mit leerer Liste aufbauen und danach
    // gezielt den Kartenbereich durch die Fehlermeldung ersetzen, statt die ganze Seite wegzuwerfen.
    zeigeStart(root, nutzer, []);
    const raster = root.querySelector('.sv-karten-raster');
    if (raster) {
      raster.replaceChildren();
      const fehlerEl = document.createElement('p');
      fehlerEl.className = 'sv-fehler';
      fehlerEl.textContent = e instanceof ApiFehler ? e.message : 'Die Projekte konnten nicht geladen werden.';
      raster.appendChild(fehlerEl);
    }
    // Die Suche filtert nur die (hier leere) Liste aus zeigeStart und würde die Fehlermeldung beim
    // ersten Tastendruck mit „Keine Projekte gefunden.“ überschreiben — deshalb deaktiviert, solange
    // gar keine Projekte geladen werden konnten.
    const suche = root.querySelector<HTMLInputElement>('.sv-suche');
    if (suche) suche.disabled = true;
    await fusszeile(instanzP, nutzer);
  }
}

/** /plan ohne eigenen Webserver-Zweig (Übergang nach einem Update, bevor der Betreiber scanview.caddy erneuert). */
function zeigePlanFehlt(root: HTMLElement): void {
  root.replaceChildren();
  const kopf = document.createElement('header');
  kopf.className = 'sv-kopf';
  const h1 = document.createElement('h1');
  h1.className = 'sv-kopf-titel';
  h1.textContent = '2D-Ansichten';
  const zurueck = document.createElement('a');
  zurueck.href = '/';
  zurueck.className = 'sv-kopf-link';
  zurueck.textContent = '← Projekte';
  kopf.append(h1, zurueck);
  const p = document.createElement('p');
  p.className = 'sv-fehler';
  p.setAttribute('role', 'alert');
  p.textContent = 'Die 2D-Ansicht kann nicht angezeigt werden: Der Webserver liefert die Seite /plan noch nicht aus.';
  // Betreiberhinweis: Wer das sieht, gibt ihn an den Betrieb weiter; die Schritte stehen in betrieb.md („Betreiberhinweis 2D-Ansicht /plan“).
  const hinweis = document.createElement('div');
  hinweis.className = 'sv-hinweis';
  const titel = document.createElement('p');
  titel.textContent = 'Für den Betrieb: Nach dem Update fehlt der Caddy-Zweig handle /plan. Einmalig von Hand:';
  const schritte = document.createElement('ol');
  for (const t of [
    'Neue scanview.caddy aus diesem Release nach /etc/caddy/ übernehmen (benannte Instanz: mit instanz_rendern.py neu rendern).',
    'caddy validate mit der Umgebung des Caddy-Dienstes, danach systemctl reload caddy.',
    'Prüfen mit deploy/platform/test/caddy-pruefen.sh, Prüfpunkt 6e (eigene CSP mit worker-src \'none\').',
  ]) {
    const li = document.createElement('li');
    li.textContent = t;
    schritte.append(li);
  }
  hinweis.append(titel, schritte);
  root.append(kopf, p, hinweis);
}

async function mailBestaetigen(root: HTMLElement): Promise<void> {
  let gemerkt: string | null = null;
  try {
    gemerkt = sessionStorage.getItem(MAIL_MERKER);
    sessionStorage.removeItem(MAIL_MERKER);
  } catch { /* kein Speicher */ }
  if (!location.hash.startsWith(BESTAETIGEN_PRAEFIX) && gemerkt) history.replaceState(null, '', `/${gemerkt}`);
  const status = document.createElement('p');
  status.className = 'sv-status';
  status.setAttribute('role', 'status');
  await bestaetigeAusHash((t) => {
    status.textContent = t;
    root.querySelector('.sv-kopf')?.after(status);
  });
}

void start();
