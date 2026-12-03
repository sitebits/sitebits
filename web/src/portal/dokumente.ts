// Seite /dokumente?p=<id>: Dokumentablage eines Projekts (experimentell) — Pläne und Zeichnungen als Liste mit
// Titel, Name, Art, Größe, Datum und wer abgelegt hat. Jede Datei nur als Download (kein Vorschaubild, kein
// Einbetten; der Server liefert ohnehin `attachment` mit CSP sandbox). Ablegen und Entfernen nur für Projektleitung
// und Admin laut Erlaubnisliste (rechte.ts); der Server prüft jede Anfrage selbst. Nur createElement/textContent
// (strenge CSP). Reine Teile: dokumenteModell.ts, Netzwerk: dokumenteApi.ts.
import { anfrage, PlattformFehler, projektPfad } from '../plattformApi';
import type { ProjektInfo } from '../plattformApi';
import { dokumentEntfernen, dokumenteLesen, dokumentHochladen } from './dokumenteApi';
import {
  ACCEPT, anzahlText, artText, datumText, dateiPruefen, dokumentUrl, downloadLabel, entfernenLabel, groesseText,
  HINWEIS_UNVERAENDERT, TITEL_MAX, titelPruefen, vonText,
} from './dokumenteModell';
import type { Dokument } from './dokumenteModell';
import { rechteImPortal } from './rechte';

const NICHT_GEFUNDEN = 'Projekt nicht gefunden.';
/** Vorgabe, bis die Liste die Grenze des Servers nennt. */
const MAX_VORGABE = 200 * 1024 * 1024;

function el<K extends keyof HTMLElementTagNameMap>(tag: K, klasse?: string, text?: string): HTMLElementTagNameMap[K] {
  const e = document.createElement(tag);
  if (klasse) e.className = klasse;
  if (text !== undefined) e.textContent = text;
  return e;
}

const fehlerText = (e: unknown, sonst: string): string =>
  e instanceof PlattformFehler && e.status === 404 ? NICHT_GEFUNDEN : e instanceof Error ? e.message : sonst;
/** Fehler einer Aktion: immer der Text des Servers (404 heißt hier „Dokument schon entfernt“, nicht „kein Projekt“). */
const aktionText = (e: unknown, sonst: string): string => (e instanceof Error ? e.message : sonst);

function feld(id: string, text: string, eingabe: HTMLInputElement, hinweis?: HTMLElement): HTMLDivElement {
  const f = el('div', 'sv-feld');
  const label = el('label', undefined, text);
  label.htmlFor = id;
  eingabe.id = id;
  f.append(label, eingabe);
  if (hinweis) {
    hinweis.id = `${id}-hinweis`;
    eingabe.setAttribute('aria-describedby', hinweis.id);
    f.append(hinweis);
  }
  return f;
}

export async function zeigeDokumente(root: HTMLElement, pid: string): Promise<void> {
  root.replaceChildren();
  const seite = el('div', 'sv-seite sv-dokumente');
  const kopf = el('header', 'sv-kopf');
  const zurueck = el('a', undefined, '← Projekte');
  zurueck.href = '/';
  const titel = el('h1', 'sv-kopf-titel', 'Dokumente');
  titel.tabIndex = -1;
  kopf.append(zurueck, titel);
  const fehler = el('p', 'sv-fehler');
  fehler.setAttribute('role', 'alert');
  fehler.hidden = true;
  const inhalt = el('div', 'sv-dokumente-inhalt');
  seite.append(kopf, fehler, inhalt);
  root.append(seite);
  const zeigeFehler = (t: string): void => {
    fehler.textContent = t;
    fehler.hidden = false;
    inhalt.replaceChildren();
  };

  if (!pid) return zeigeFehler(NICHT_GEFUNDEN);
  let info: ProjektInfo;
  try {
    info = await anfrage<ProjektInfo>('GET', projektPfad(pid));
  } catch (e) {
    return zeigeFehler(fehlerText(e, 'Das Projekt konnte nicht geladen werden.'));
  }
  titel.textContent = `Dokumente – ${info.titel}`;
  const verwalten = rechteImPortal(info.rolle).dokumenteVerwalten;

  const hinweisExperimentell = el('p', 'sv-hinweis',
    'Neu und noch im Test: Pläne und Zeichnungen zum Projekt, jede Datei zum Herunterladen.');
  const anzahl = el('p', 'sv-status');
  anzahl.setAttribute('role', 'status');
  const liste = el('ul', 'sv-dokumente-liste');
  liste.setAttribute('aria-label', 'Dokumente');
  let maxBytes = MAX_VORGABE;
  // Fehler beim Ablegen oder Entfernen erscheinen hier (am Formular), nicht als Seitenfehler.
  const formFehler = el('p', 'sv-fehler');
  formFehler.setAttribute('role', 'alert');
  formFehler.hidden = true;
  const grenzeText = (): string => `PDF, DXF, DWG, PNG oder JPEG, höchstens ${groesseText(maxBytes)}. ${HINWEIS_UNVERAENDERT}`;
  let grenze: HTMLParagraphElement | null = null;

  let lauf = 0;
  const laden = async (): Promise<boolean> => {
    const n = ++lauf;
    try {
      const d = await dokumenteLesen(pid);
      if (n !== lauf) return true;
      maxBytes = d.maxBytes > 0 ? d.maxBytes : MAX_VORGABE;
      liste.replaceChildren(...d.dokumente.map(zeile));
      anzahl.textContent = anzahlText(d.dokumente.length);
      if (grenze) grenze.textContent = grenzeText();
      return true;
    } catch (e) {
      if (n === lauf) zeigeFehler(fehlerText(e, 'Die Dokumente konnten nicht geladen werden.'));
      return false;
    }
  };

  const zeile = (d: Dokument, i: number): HTMLLIElement => {
    const li = el('li', 'sv-dokument-zeile');
    const artikel = el('article');
    const h = el('h2', 'sv-dokument-titel', d.titel);
    h.id = `sv-dok-${i}-titel`;
    artikel.setAttribute('aria-labelledby', h.id);
    const angaben = el('dl', 'sv-dokument-angaben');
    const paar = (name: string, wert: string): void => {
      const p = el('div');
      p.append(el('dt', undefined, name), el('dd', undefined, wert));
      angaben.append(p);
    };
    if (d.dateiname) paar('Name', d.dateiname);
    paar('Art', artText(d.typ));
    paar('Größe', groesseText(d.groesse));
    paar('Datum', datumText(d.erstelltAm));
    paar('Hochgeladen von', vonText(d));
    const aktionen = el('div', 'sv-dokument-aktionen');
    // Nur Download: same-origin mit `download`, der Server schickt `attachment` — nichts wird hier angezeigt.
    const herunterladen = el('a', undefined, 'Herunterladen');
    herunterladen.href = dokumentUrl(pid, d.id);
    herunterladen.setAttribute('download', '');
    herunterladen.setAttribute('aria-label', downloadLabel(d));
    aktionen.append(herunterladen);
    if (verwalten) {
      const weg = el('button', undefined, 'Entfernen');
      weg.type = 'button';
      weg.setAttribute('aria-label', entfernenLabel(d));
      weg.addEventListener('click', () => {
        if (!window.confirm(`„${d.titel}“ entfernen? Alle Projektbeteiligten verlieren den Zugriff; der Verlauf behält den Eintrag.`)) return;
        weg.disabled = true;
        formFehler.hidden = true;
        dokumentEntfernen(pid, d.id).then(
          async () => {
            if (await laden()) {
              anzahl.textContent = `„${d.titel}“ entfernt. ${anzahl.textContent ?? ''}`.trim();
              titel.focus();
            }
          },
          (e: unknown) => {
            weg.disabled = false;
            formFehler.textContent = aktionText(e, 'Entfernen fehlgeschlagen.');
            formFehler.hidden = false;
          },
        );
      });
      aktionen.append(weg);
    }
    artikel.append(h, angaben, aktionen);
    li.append(artikel);
    return li;
  };

  inhalt.append(hinweisExperimentell);
  if (verwalten) {
    const form = el('form', 'sv-dokument-ablegen');
    form.setAttribute('aria-labelledby', 'sv-dok-ablegen-titel');
    const ueberschrift = el('h2', undefined, 'Dokument ablegen');
    ueberschrift.id = 'sv-dok-ablegen-titel';
    const datei = el('input');
    datei.type = 'file';
    datei.accept = ACCEPT;
    datei.required = true;
    grenze = el('p', 'sv-hinweis', grenzeText());
    const titelEingabe = el('input');
    titelEingabe.maxLength = TITEL_MAX;
    titelEingabe.autocomplete = 'off';
    const senden = el('button', undefined, 'Hochladen');
    senden.type = 'submit';
    const fortschritt = el('p', 'sv-status');
    fortschritt.setAttribute('role', 'status');
    form.append(
      ueberschrift,
      feld('sv-dok-datei', 'Datei', datei, grenze),
      feld('sv-dok-titel', 'Titel (optional, sonst „Dokument“ mit Kennung)', titelEingabe),
      senden, fortschritt, formFehler,
    );
    form.addEventListener('submit', (ev) => {
      ev.preventDefault();
      formFehler.hidden = true;
      const f = datei.files?.[0] ?? null;
      const dateiProblem = dateiPruefen(f, maxBytes);
      const titelProblem = titelPruefen(titelEingabe.value);
      if (dateiProblem || titelProblem || !f) {
        formFehler.textContent = dateiProblem ?? titelProblem ?? '';
        formFehler.hidden = false;
        (dateiProblem ? datei : titelEingabe).focus();
        return;
      }
      senden.disabled = true;
      fortschritt.textContent = `„${f.name}“ wird hochgeladen …`;
      dokumentHochladen(pid, f, { name: f.name, titel: titelEingabe.value, maxBytes }).then(
        async (d) => {
          form.reset();
          senden.disabled = false;
          fortschritt.textContent = '';
          if (await laden()) anzahl.textContent = `„${d.titel}“ abgelegt. ${anzahl.textContent ?? ''}`.trim();
        },
        (e: unknown) => {
          senden.disabled = false;
          fortschritt.textContent = '';
          formFehler.textContent = aktionText(e, 'Hochladen fehlgeschlagen.');
          formFehler.hidden = false;
          datei.focus();
        },
      );
    });
    inhalt.append(form);
  }
  inhalt.append(anzahl, liste);
  await laden();
}
