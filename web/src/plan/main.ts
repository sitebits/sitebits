// Einstieg der 2D-Ansicht (/plan?p=<projekt>, experimentell): Orthofotos und Pläne eines Pakets als
// Kachelbild. Eigener Einstieg mit eigener, strenger CSP (scanview.caddy, handle /plan) und eigenem
// Bundle-Chunk für OpenLayers — der 3D-Viewer (three/Giro3D) wird hier nicht geladen. Nur
// createElement/textContent. Daten kommen wie im Viewer über /data/<id>/ (forward_auth prüft jede Datei;
// Gäste eines Nur-Lese-Links bekommen ansichten2d/ nie, teilen.py). Orthofotos liegen hinter der Freigabe wie
// Fotos (F20): Darf die Rolle sie nicht laden (`orthofotos_sichtbar: false` aus GET /projekte/{pid}), steht das
// Blatt als „noch nicht freigegeben“ in der Liste und die Karte bleibt leer.
import { baueFusszeile, ladeInstanz, OHNE_INSTANZ, seitenTitel } from '../portal/rahmen';
import { sitzung, type Sitzung } from '../portal/api';
import { zielPfad } from '../portal/weiter';
import { anfrage, projektPfad } from '../plattformApi';
import { artText, DESKRIPTOR, DeskriptorFehler, kachelVorlage, leseDeskriptor, nichtFreigegeben, type Blatt } from './deskriptor';
import { kennzeichnung, leiste } from './massstab';
import { leseHash, projektAusSuche, schreibeHash } from './zustand';
import { erzeugeKarte, type Karte } from './karte';

function el<K extends keyof HTMLElementTagNameMap>(tag: K, klasse?: string, text?: string): HTMLElementTagNameMap[K] {
  const e = document.createElement(tag);
  if (klasse) e.className = klasse;
  if (text !== undefined) e.textContent = text;
  return e;
}

function link(text: string, href: string, klasse?: string): HTMLAnchorElement {
  const a = el('a', klasse, text);
  a.href = href;
  return a;
}

const wenigBewegung = (): boolean => globalThis.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false;

function zuAnmelden(): void {
  const weiter = encodeURIComponent(zielPfad(location.pathname + location.search + location.hash, location.origin));
  location.href = `/anmelden?weiter=${weiter}`;
}

type Laden = { art: 'ok'; blaetter: Blatt[]; verworfen: number } | { art: 'leer' } | { art: 'anmelden' } | { art: 'fehler'; text: string };

async function ladeBlaetter(basis: string): Promise<Laden> {
  let antwort: Response;
  try {
    antwort = await fetch(`${basis}${DESKRIPTOR}`, { credentials: 'same-origin', cache: 'no-store' });
  } catch {
    return { art: 'fehler', text: 'Keine Verbindung zum Server.' };
  }
  if (antwort.status === 401) return { art: 'anmelden' };
  // 404 heißt „gibt es nicht“ oder „kein Zugriff“ — der Server unterscheidet das absichtlich nicht.
  if (antwort.status === 404) return { art: 'leer' };
  if (!antwort.ok) return { art: 'fehler', text: `Die 2D-Ansichten konnten nicht geladen werden (Fehler ${antwort.status}).` };
  try {
    const d = leseDeskriptor(await antwort.json());
    return d.blaetter.length ? { art: 'ok', ...d } : { art: 'leer' };
  } catch (e) {
    return { art: 'fehler', text: e instanceof DeskriptorFehler ? e.message : 'Die 2D-Ansichten sind beschädigt (kein gültiges JSON).' };
  }
}

function seite(root: HTMLElement, pid: string | null, titel: string): { inhalt: HTMLElement; h1: HTMLHeadingElement } {
  root.replaceChildren();
  const kopf = el('header', 'sv-kopf');
  const h1 = el('h1', 'sv-kopf-titel', titel);
  const links = el('div', 'sv-kopf-aktionen');
  links.append(link('← Projekte', '/', 'sv-kopf-link'));
  if (pid) links.append(link('3D-Ansicht', `/ansicht?p=/data/${pid}/`, 'sv-kopf-link'));
  kopf.append(h1, links);
  const inhalt = el('div', 'sv-plan-inhalt');
  root.append(kopf, inhalt);
  return { inhalt, h1 };
}

function meldung(inhalt: HTMLElement, text: string, fehler: boolean): void {
  const p = el('p', fehler ? 'sv-fehler' : 'sv-plan-leer', text);
  if (fehler) p.setAttribute('role', 'alert');
  inhalt.append(p);
}

function baueAnsicht(inhalt: HTMLElement, pid: string, blaetter: Blatt[], verworfen: number, orthofotosSichtbar: boolean | undefined): void {
  const basis = `/data/${pid}/`;
  const status = el('p', 'sv-nur-sr');
  status.setAttribute('role', 'status');
  status.setAttribute('aria-live', 'polite');

  // Blattauswahl: echte Liste von Knöpfen; das gewählte Blatt trägt aria-current.
  const nav = el('nav', 'sv-plan-blaetter');
  nav.setAttribute('aria-labelledby', 'sv-plan-blaetter-titel');
  const navTitel = el('h2', undefined, `Blätter (${blaetter.length})`);
  navTitel.id = 'sv-plan-blaetter-titel';
  const liste = el('ul');
  nav.append(navTitel, liste);
  if (verworfen > 0) nav.append(el('p', 'sv-hinweis', `${verworfen} Blatt/Blätter mit ungültigen Angaben ausgelassen.`));

  const bereich = el('section', 'sv-plan-bereich');
  bereich.setAttribute('aria-labelledby', 'sv-plan-blatt-titel');
  const blattTitel = el('h2', 'sv-plan-blatt-titel');
  blattTitel.id = 'sv-plan-blatt-titel';
  const leiste_ = el('div', 'sv-plan-werkzeuge');
  leiste_.setAttribute('role', 'group');
  leiste_.setAttribute('aria-label', 'Zoom');
  const knopf = (text: string, f: () => void): HTMLButtonElement => {
    const b = el('button', undefined, text);
    b.type = 'button';
    b.addEventListener('click', f);
    leiste_.append(b);
    return b;
  };
  const kartenEl = el('div', 'sv-plan-karte');
  kartenEl.tabIndex = 0;
  kartenEl.setAttribute('role', 'region');
  kartenEl.setAttribute('aria-describedby', 'sv-plan-tasten');
  const tasten = el('p', 'sv-hinweis', 'Karte mit Tab fokussieren: Pfeiltasten verschieben, Plus und Minus zoomen. Mit der Maus ziehen und mit dem Mausrad zoomen.');
  tasten.id = 'sv-plan-tasten';

  const massstab = el('div', 'sv-plan-massstab');
  const balken = el('div', 'sv-plan-balken');
  balken.setAttribute('aria-hidden', 'true');
  const massText = el('span', 'sv-plan-masstext');
  const massHinweis = el('p', 'sv-plan-kennzeichnung');
  massstab.append(balken, massText);

  const karte: Karte = erzeugeKarte(kartenEl, wenigBewegung);
  knopf('Vergrößern', () => karte.zoomen(1));
  knopf('Verkleinern', () => karte.zoomen(-1));
  knopf('Ganzes Blatt', () => karte.ganzesBlatt());

  const gesperrtHinweis = el('p', 'sv-plan-leer', 'Dieses Orthofoto ist noch nicht freigegeben. Bearbeiter, Projektleitung und Admins sehen es; für alle anderen gibt es ein Admin in den Projekt-Einstellungen frei.');
  gesperrtHinweis.hidden = true;

  bereich.append(blattTitel, leiste_, kartenEl, massstab, massHinweis, gesperrtHinweis, tasten);
  inhalt.append(nav, bereich, status);

  let aktuell: Blatt = blaetter[0]!;
  let fehlerGemeldet = false;
  const knoepfe = new Map<string, HTMLButtonElement>();

  const zeigeMassstab = (aufloesung: number): void => {
    const l = aktuell.pxProM !== null ? leiste(aufloesung, aktuell.pxProM) : null;
    if (!l) {
      balken.hidden = true;
      massText.textContent = 'Kein Maßstab hinterlegt';
      return;
    }
    balken.hidden = false;
    // Breite per CSSOM (style-src 'self' verbietet nur Inline-Style-Attribute, nicht diese Zuweisung).
    balken.style.width = `${l.breitePx}px`;
    massText.textContent = `Maßstab: ${l.text}`;
  };
  karte.beiAenderung((a) => zeigeMassstab(a.aufloesung));
  karte.beiBewegungsende((a) => {
    history.replaceState(null, '', location.pathname + location.search + schreibeHash({ blatt: aktuell.id, mitte: a.mitte, zoom: a.zoom }));
  });
  karte.beiKachelfehler(() => {
    if (fehlerGemeldet) return;
    fehlerGemeldet = true;
    status.textContent = 'Einige Kacheln dieses Blatts konnten nicht geladen werden.';
  });

  const waehle = (b: Blatt, start?: { mitte?: [number, number]; zoom?: number }, ansagen = true): void => {
    aktuell = b;
    fehlerGemeldet = false;
    for (const [id, k] of knoepfe) {
      if (id === b.id) k.setAttribute('aria-current', 'true');
      else k.removeAttribute('aria-current');
    }
    blattTitel.textContent = `${b.titel} (${artText(b.art)})`;
    const gesperrt = nichtFreigegeben(b, orthofotosSichtbar);
    gesperrtHinweis.hidden = !gesperrt;
    for (const e of [leiste_, kartenEl, massstab, tasten]) e.hidden = gesperrt;
    if (gesperrt) {
      massHinweis.hidden = true;
      if (ansagen) status.textContent = `Orthofoto „${b.titel}“ ist noch nicht freigegeben.`;
      return;
    }
    kartenEl.setAttribute('aria-label', `${artText(b.art)} „${b.titel}“, ${b.breitePx} × ${b.hoehePx} Pixel`);
    const k = kennzeichnung(b);
    massHinweis.textContent = k ?? '';
    massHinweis.hidden = k === null;
    karte.zeige(b, kachelVorlage(basis, b), start);
    if (ansagen) status.textContent = `Blatt „${b.titel}“ angezeigt.`;
  };

  for (const b of blaetter) {
    const li = el('li');
    const k = el('button', undefined, b.titel);
    k.type = 'button';
    k.append(el('span', 'sv-plan-art', ` · ${artText(b.art)}${nichtFreigegeben(b, orthofotosSichtbar) ? ', noch nicht freigegeben' : ''}`));
    k.addEventListener('click', () => {
      if (b.id === aktuell.id) return;
      waehle(b);
      history.replaceState(null, '', location.pathname + location.search + schreibeHash({ blatt: b.id }));
    });
    knoepfe.set(b.id, k);
    li.append(k);
    liste.append(li);
  }

  const z = leseHash(location.hash);
  const start = blaetter.find((b) => b.id === z.blatt);
  // Ohne Deep-Link das erste sichtbare Blatt (ein nicht freigegebenes Orthofoto nur, wenn es nichts anderes gibt).
  const erstes = blaetter.find((b) => !nichtFreigegeben(b, orthofotosSichtbar)) ?? blaetter[0]!;
  waehle(start ?? erstes, start ? { mitte: z.mitte, zoom: z.zoom } : undefined, false);
  addEventListener('hashchange', () => {
    const n = leseHash(location.hash);
    const b = blaetter.find((x) => x.id === n.blatt);
    if (b) waehle(b, { mitte: n.mitte, zoom: n.zoom });
  });
}

async function fusszeile(nutzer: Sitzung | null): Promise<void> {
  const fuss = document.getElementById('sv-fuss');
  if (!fuss) return;
  const instanz = (await ladeInstanz()) ?? OHNE_INSTANZ;
  baueFusszeile(fuss, {
    kontakt: instanz.kontakt, quelltextUrl: nutzer?.quelltextUrl ?? null, angemeldet: nutzer !== null,
    impressum: instanz.impressum, datenschutz: instanz.datenschutz,
  });
}

async function start(): Promise<void> {
  const root = document.getElementById('plan');
  if (!root) return;
  document.title = seitenTitel('/plan');
  const nutzer = await sitzung();
  if (!nutzer) { zuAnmelden(); return; }
  void fusszeile(nutzer);
  const pid = projektAusSuche(location.search);
  if (!pid) {
    meldung(seite(root, null, '2D-Ansichten').inhalt, 'Kein gültiges Projekt angegeben. Bitte die 2D-Ansicht über die Projektkarte öffnen.', true);
    return;
  }
  const { inhalt, h1 } = seite(root, pid, '2D-Ansichten');
  // Projekttitel für die Überschrift und Freigabestand der Orthofotos; scheitert das, bleibt der allgemeine Titel
  // stehen und Orthofotos gelten als unbekannt (der Server sperrt nicht freigegebene Kacheln ohnehin).
  const projektP = anfrage<{ titel?: unknown; orthofotos_sichtbar?: unknown }>('GET', projektPfad(pid)).catch(() => null);
  void projektP.then((p) => {
    if (p && typeof p.titel === 'string' && p.titel) {
      h1.textContent = `2D-Ansichten: ${p.titel}`;
      document.title = `2D-Ansichten: ${p.titel} – siteBits`;
    }
  });
  const r = await ladeBlaetter(`/data/${pid}/`);
  if (r.art === 'anmelden') { zuAnmelden(); return; }
  if (r.art === 'leer') { meldung(inhalt, 'Für dieses Projekt gibt es keine 2D-Ansichten, oder Sie haben keinen Zugriff darauf.', false); return; }
  if (r.art === 'fehler') { meldung(inhalt, r.text, true); return; }
  const projekt = await projektP;
  const sichtbar = typeof projekt?.orthofotos_sichtbar === 'boolean' ? projekt.orthofotos_sichtbar : undefined;
  baueAnsicht(inhalt, pid, r.blaetter, r.verworfen, sichtbar);
}

void start();
