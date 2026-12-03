import { describe, expect, it } from 'vitest';
import { erstelleMeldungen, MELDUNG_MS } from '../src/meldung';

/** Uhr zum Vorspulen: gibt Rückrufe in Zeitfolge aus. */
function testUhr(): { setTimeout(f: () => void, ms: number): unknown; vor(ms: number): void } {
  let jetzt = 0;
  const wartend: { t: number; f: () => void }[] = [];
  return {
    setTimeout(f, ms) { wartend.push({ t: jetzt + ms, f }); return wartend.length; },
    vor(ms) {
      const ende = jetzt + ms;
      for (;;) {
        wartend.sort((a, b) => a.t - b.t);
        const n = wartend[0];
        if (!n || n.t > ende) break;
        wartend.shift(); jetzt = n.t; n.f();
      }
      jetzt = ende;
    },
  };
}

function aufbau(): { el: { textContent: string | null }; angesagt: string[]; uhr: ReturnType<typeof testUhr>; detail: { text: string };
  m: ReturnType<typeof erstelleMeldungen> } {
  const el = { textContent: '' as string | null };
  const angesagt: string[] = [];
  const uhr = testUhr();
  const detail = { text: 'Splat 3/10 Chunks' };
  const m = erstelleMeldungen({ el, ansage: (t) => angesagt.push(t), grundzeile: () => `CRS · ${detail.text}`, uhr });
  return { el, angesagt, uhr, detail, m };
}

describe('Meldungszeile', () => {
  it('Messhinweis bleibt stehen, während der Ladestand weiterläuft; danach Grundzeile mit neuem Stand', () => {
    const { el, uhr, detail, m } = aufbau();
    m.stand('CRS · Splat 3/10 Chunks');
    m.kurz('Erst die Rückfrage beantworten', 2000);
    uhr.vor(500);
    detail.text = 'Splat 5/10 Chunks';
    m.stand('CRS · Splat 5/10 Chunks');
    expect(el.textContent).toBe('Erst die Rückfrage beantworten');
    expect(m.aktiv).toBe(true);
    uhr.vor(1500);
    expect(el.textContent).toBe('CRS · Splat 5/10 Chunks');
    expect(m.aktiv).toBe(false);
    m.stand('CRS · Splat 6/10 Chunks');
    expect(el.textContent).toBe('CRS · Splat 6/10 Chunks');
  });

  it('jüngere Meldung verlängert: der Ablauf der älteren setzt nichts zurück', () => {
    const { el, uhr, m } = aufbau();
    m.kurz('erste', 2000);
    uhr.vor(1000);
    m.kurz('zweite', MELDUNG_MS);
    uhr.vor(1500);
    m.stand('Ladestand');
    expect(el.textContent).toBe('zweite');
    uhr.vor(MELDUNG_MS);
    expect(el.textContent).toBe('CRS · Splat 3/10 Chunks');
  });

  it('setze beendet die stehende Meldung; deren Ablauf überschreibt den neuen Text nicht', () => {
    const { el, uhr, m } = aufbau();
    m.kurz('Hinweis', 2000);
    m.setze('Fang ein');
    expect(m.aktiv).toBe(false);
    m.stand('Ladestand');
    expect(el.textContent).toBe('Ladestand');
    m.setze('Fang aus');
    uhr.vor(2000);
    expect(el.textContent).toBe('Fang aus');
  });

  it('Ansage: kurze Meldungen und setze immer, Ladestand nur auf Wunsch, leerer Text nie', () => {
    const { angesagt, m } = aufbau();
    m.kurz('Hinweis');
    m.setze('');
    m.stand('Detail 1/3');
    m.stand('Lade Gaussian Splat …', true);
    expect(angesagt).toEqual(['Hinweis', 'Lade Gaussian Splat …']);
  });
});
