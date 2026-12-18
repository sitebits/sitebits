import { beobachteObjektBild } from './objektBild';
import { Vector3 } from 'three';
// Spark wird erst bei vorhandenem Gaussian Splat importiert: WASM/CSP-Fehler bleiben lokal behandelbar.
import type Instance from '@giro3d/giro3d/core/Instance.js';
import type { MeshHandle } from './layers';
import type { SplatsLayer, Vec3 } from './manifest';
import { resolveUrl } from './manifest';
import { geraeteSpeicherGb, istTouch, QUALITAET } from './geraet';
import { istSchwach, speicherAnteil, splatGrenzen } from './qualitaet';
import type { SplatGrenzen } from './qualitaet';
import { SPLAT_VOLLSTAENDIG, splatFertig, splatFortschrittText, splatStand } from './splatFortschritt';

export interface SplatHandle extends MeshHandle { dispose(): void }

/** Takt der Detailanzeige (splatFortschritt.ts); reines Lesen von Spark-Zählern. */
const FORTSCHRITT_MS = 500;

/** Budget je Qualitätsstufe (qualitaet.ts); ohne Angabe gilt Standard, die bisherigen festen Werte. */
export function splatBudget(layer: Pick<SplatsLayer, 'splatCount' | 'sizeBytes'> & { shDegree?: number; format?: string; chunkCount?: number },
  weak: boolean, g: SplatGrenzen = splatGrenzen('standard', weak)): boolean {
  if (layer.format === 'rad') return Number.isSafeInteger(layer.chunkCount) && (layer.chunkCount ?? 0) > 0;
  // Rohdatei + dekodierte CPU/GPU/Sortierpuffer, konservativ 192 Byte/Gaussian + 48 je SH-Grad einschließlich LOD-Puffer.
  return layer.splatCount <= g.maxAnzahl && layer.sizeBytes + layer.splatCount * (192 + (layer.shDegree ?? 3) * 48) <= g.dateiBytes;
}

type SplatOptionen = { instance: Instance; layer: SplatsLayer;
  erstesBild?: () => void; sichtbar?: boolean;
  xrVersuch?: boolean; originWorld: Vec3; pkgBase: string; notify: (text: string) => void; loading?: (active: boolean) => void;
  /** RAD: Detailstand für diese Ansicht als dauerhafte Zeile (splatFortschritt.ts); null = nichts anzeigen. */
  fortschritt?: (text: string | null) => void };

/** Bediengriff vor Spark/Netz: Schalter gelten sofort und werden beim Eintreffen übernommen. */
export function createSplatLayer(o: SplatOptionen): SplatHandle & { readonly bereit: Promise<void> } {
  let geladen: SplatHandle | undefined;
  let fehlgeschlagen = false; let beendet = false;
  let sichtbar = o.sichtbar ?? true; let deckkraft = 1;
  const listeners: (() => void)[] = [];
  const bereit = ladeSplatLayer({ ...o,
    notify: (text) => { if (!beendet) o.notify(text); },
    loading: (an) => { if (!beendet) o.loading?.(an); },
    fortschritt: (text) => { if (!beendet) o.fortschritt?.(text); },
  }).then((h) => {
    geladen = h;
    if (beendet) { h.dispose(); return; }
    h.setVisible(sichtbar); h.setOpacity(deckkraft);
    listeners.forEach((cb) => cb());
  }, () => {
    fehlgeschlagen = true; o.loading?.(false);
    if (beendet) return;
    o.notify('Gaussian Splat nicht ladbar – Grafikspeicher oder Sicherheitsrichtlinie prüfen.');
    listeners.forEach((cb) => cb());
  });
  return {
    id: o.layer.id, bereit,
    get disabled() { return beendet || fehlgeschlagen || (geladen?.disabled ?? false); },
    setVisible(on) { sichtbar = on; geladen?.setVisible(on); },
    setOpacity(x) { deckkraft = x; geladen?.setOpacity(x); },
    onChange(cb) { listeners.push(cb); },
    dispose() {
      if (beendet) return;
      beendet = true; geladen?.dispose();
      listeners.forEach((cb) => cb()); listeners.length = 0;
      o.loading?.(false); o.fortschritt?.(null);
    },
  };
}

async function ladeSplatLayer(o: SplatOptionen): Promise<SplatHandle> {
  const { instance, layer, notify } = o;
  // Schwach wie bisher: Touch oder ≤ 4 GB gemeldeter Speicher, beim Anlegen der Ebene abgefragt (qualitaet.ts istSchwach).
  const geraet = { touch: istTouch(), speicherGb: geraeteSpeicherGb() };
  const weak = istSchwach(geraet);
  const g = splatGrenzen(QUALITAET.stufe, weak, speicherAnteil(geraet));
  if (!instance.renderer.capabilities.isWebGL2 || !splatBudget(layer, weak, g)) {
    notify('Gaussian Splat überschreitet das Gerätebudget – bitte Punktwolke oder Mesh nutzen.');
    return { id: layer.id, disabled: true, setVisible: () => undefined,
      setOpacity: () => undefined, dispose: () => undefined };
  }
  // CSP-Prüfung vor Spark: dessen Modul startet sonst eine ungebundene WASM-Promise.
  await WebAssembly.compile(new Uint8Array([0, 97, 115, 109, 1, 0, 0, 0]));
  const { SparkRenderer, SplatMesh, SplatFileType } = await import('@sparkjsdev/spark');
  // Pager: eine Seite (65 536 Plätze) je Schicht einer Array-Textur; jede Stufe bleibt bei höchstens 256 Seiten, der
  // WebGL2-Garantie für MAX_ARRAY_TEXTURE_LAYERS (qualitaet.ts SPLAT_SEITEN_MAX). Spark legt den Pager voll an.
  const maxPagedSplats = g.seitenPlaetze;
  const xrVersuch = o.xrVersuch ?? false;
  const spark = new SparkRenderer({ renderer: instance.renderer, onDirty: () => instance.notifyChange(),
    // spark.module.js:12435: nur der Kovarianzpfad nutzt die inverse Rig-Skala (renderToViewBasis).
    covSplats: xrVersuch, enableLod: true, pagedExtSplats: true, maxPagedSplats, lodSplatCount: g.lodAnzahl, lodRenderScale: g.lodPixel,
    numLodFetchers: g.abrufe });
  let bezugBeenden: (() => void) | undefined;
  let mesh: InstanceType<typeof SplatMesh> | undefined;
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 30_000);
  let erstesBildBeenden: (() => void) | undefined;
  let firstFrame: (() => void) | undefined;
  let firstFrameTimer: ReturnType<typeof setTimeout> | undefined;
  let armFirstFrame: (() => void) | undefined;
  let fortschrittTimer: ReturnType<typeof setInterval> | undefined;
  /** RAD: Detailtakt beim nächsten Bild wieder anwerfen bzw. beim Ausblenden anhalten. */
  let wecken: (() => void) | undefined;
  let verbergen: (() => void) | undefined;
  try {
    o.loading?.(true);
    notify('Lade Gaussian Splat …');
    if (layer.format === 'rad') {
      mesh = new SplatMesh({ url: resolveUrl(o.pkgBase, layer.url), paged: true,
        raycastable: false, enableLod: true });
      const timeout = new Promise<never>((_, reject) => controller.signal.addEventListener('abort',
        () => reject(new Error('RAD-Ladezeit überschritten')), { once: true }));
      const metadata = await Promise.race([mesh.paged!.getRadMeta(), timeout]);
      if (!metadata.meta.lodTree || metadata.meta.chunks.length !== layer.chunkCount ||
          metadata.meta.count < layer.splatCount || metadata.meta.maxSh !== layer.shDegree)
        throw new Error('RAD-Metadaten widersprechen Manifest');
      mesh.paged!.setMaxSh(layer.shDegree);
      // Auch die Initialisierung (erster Chunk) unter dieselbe Frist, sonst hängt die Ladeanzeige.
      await Promise.race([mesh.initialized, timeout]);
    } else {
      const response = await fetch(resolveUrl(o.pkgBase, layer.url), { signal: controller.signal });
      if (!response.ok || !response.body) throw new Error('Splat-Datei nicht erreichbar');
      const reader = response.body.getReader();
      // Vorallokation aus geprüftem Manifest; niemals unbeschränkt arrayBuffer() lesen.
      const bytes = new Uint8Array(layer.sizeBytes);
      let received = 0;
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        if (received + value.length > bytes.length) { await reader.cancel(); throw new Error('Splat-Datei größer als Manifest'); }
        bytes.set(value, received); received += value.length;
      }
      if (received !== bytes.length) throw new Error('Splat-Datei unvollständig');
      mesh = new SplatMesh({ fileBytes: bytes, fileType: layer.format === 'spz' ? SplatFileType.SPZ : SplatFileType.PLY, maxSplats: layer.splatCount,
        raycastable: false, extSplats: true, nonLod: true, enableLod: true, lod: true, lodAbove: 100_000 });
      if (controller.signal.aborted) throw new Error('Splat-Ladezeit überschritten');
      const timeout = new Promise<never>((_, reject) => controller.signal.addEventListener('abort',
        () => reject(new Error('Splat-Ladezeit überschritten')), { once: true }));
      await Promise.race([mesh.initialized, timeout]);
      // Keep source buffers (nonLod) to validate the file count independently of LoD parents.
      if (mesh.extSplats?.getNumSplats() !== layer.splatCount) throw new Error('Gaussian-Anzahl widerspricht Manifest');
      mesh.extSplats.setMaxSh(layer.shDegree);
      mesh.extSplats.lodSplats?.setMaxSh(layer.shDegree);
      // SPZ stores RUB; our import converts the project axes by Rx(pi) on disk.
      // Spark consumes SPZ coordinates directly (unlike our source reader), so undo that here.
      if (layer.format === 'spz') mesh.rotation.x = Math.PI;
    }
    mesh.visible = o.sichtbar ?? true;
    mesh.position.set(...o.originWorld);
    if (xrVersuch) {
      const { lokalerSplatBezug } = await import('./xrSplat');
      bezugBeenden = lokalerSplatBezug(spark, mesh, new Vector3(...o.originWorld), notify);
      instance.scene.add(spark);
    } else instance.scene.add(spark, mesh);
    instance.notifyChange();
    const loaded = mesh;
    erstesBildBeenden = beobachteObjektBild(instance, spark, o.erstesBild);
    if (layer.format === 'rad') {
      firstFrame = () => {
        if (!loaded.visible || (loaded.paged?.getNumSplats() ?? 0) === 0) return;
        instance.removeEventListener('after-render', firstFrame!);
        firstFrame = undefined;
        clearTimeout(firstFrameTimer);
        o.loading?.(false);
        performance.mark('scanview-splats-first-frame');
        notify('Gaussian Splat geladen – Details werden nachgeladen. Messen auf Punktwolke oder Mesh.');
      };
      instance.addEventListener('after-render', firstFrame);
      armFirstFrame = () => {
        clearTimeout(firstFrameTimer);
        firstFrameTimer = setTimeout(() => {
          if (!loaded.visible || !firstFrame) return;
          loaded.visible = false;
          instance.notifyChange();
          o.loading?.(false);
          notify('RAD lieferte kein erstes Bild – Gaussian Splat ausgeblendet.');
        }, 60_000);
      };
      armFirstFrame();
      // Detailstand ehrlich nachführen, bis alles für die aktuelle Ansicht im Pager liegt; „vollständig“ wird einmal
      // gemeldet (auch per Ansage), spätere Nachladeschübe nach Kamerafahrten nur still angezeigt. Der Takt läuft nur,
      // solange etwas fehlt: er hält bei „vollständig“ und bei ausgeblendeter Ebene an und startet beim nächsten Bild
      // neu (Spark ordnet die angeforderten Chunks nach jeder Traversierung neu; Giro3D zeichnet nur bei Änderungen).
      let letzterText: string | null = null; let gemeldet = false;
      const zeige = (text: string | null): void => { if (text !== letzterText) { letzterText = text; o.fortschritt?.(text); } };
      const halte = (): void => { clearInterval(fortschrittTimer); fortschrittTimer = undefined; };
      const takt = (): void => {
        if (!loaded.visible) { halte(); zeige(null); return; }
        const pager = loaded.paged?.pager;
        if (!pager || !loaded.paged) return;
        const stand = splatStand(pager, loaded.paged);
        zeige(splatFortschrittText(stand));
        // Auch ohne angeforderte Chunks (Blick am Splat vorbei) anhalten; „vollständig“ nur, wenn etwas kam.
        if (splatFertig(stand)) {
          if (!gemeldet && stand.benoetigt > 0) { gemeldet = true; notify(SPLAT_VOLLSTAENDIG); }
          halte();
        }
      };
      wecken = () => { if (fortschrittTimer === undefined && loaded.visible && !firstFrame) fortschrittTimer = setInterval(takt, FORTSCHRITT_MS); };
      verbergen = () => { halte(); zeige(null); };
      // Nach firstFrame angemeldet: dasselbe erste Bild startet den Takt.
      instance.addEventListener('after-render', wecken);
    } else { o.loading?.(false); notify('Gaussian Splat geladen – Messen auf Punktwolke oder Mesh.'); }
    const contextLost = (): void => { loaded.visible = false; o.loading?.(false); notify('Grafikspeicher verloren – Gaussian Splat ausgeblendet.'); };
    instance.renderer.domElement.addEventListener('webglcontextlost', contextLost);
    return { id: layer.id, setVisible: (on) => { loaded.visible = on; o.loading?.(on && firstFrame !== undefined);
        if (on && firstFrame) armFirstFrame?.();
        if (!on) verbergen?.();
        instance.notifyChange(); },
      setOpacity: (opacity) => { loaded.opacity = opacity; instance.notifyChange(); },
      dispose: () => { erstesBildBeenden?.(); o.loading?.(false); clearInterval(fortschrittTimer); o.fortschritt?.(null); if (firstFrame) instance.removeEventListener('after-render', firstFrame);
        if (wecken) instance.removeEventListener('after-render', wecken);
        clearTimeout(firstFrameTimer);
        instance.renderer.domElement.removeEventListener('webglcontextlost', contextLost);
        bezugBeenden?.(); instance.scene.remove(loaded, spark); loaded.dispose(); spark.dispose(); } };
  } catch (error) {
    erstesBildBeenden?.();
    clearInterval(fortschrittTimer);
    o.loading?.(false);
    controller.abort();
    bezugBeenden?.();
    if (mesh) { const failed = mesh; failed.dispose();
      void failed.initialized.then(() => failed.dispose(), () => undefined); }
    spark.dispose();
    throw error;
  } finally { clearTimeout(timer); }
}
