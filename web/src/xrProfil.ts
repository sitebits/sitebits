import type Instance from '@giro3d/giro3d/core/Instance.js';
import type { Object3D } from 'three';
import { punktStartFreigeben } from './punktStart';

/** Ungemessene Startwerte für Standalone-XR, keine Leistungszusage. */
export const XR_PUNKTE_MAX = 500_000; // Hälfte des Desktop-Standardbudgets (geraet.ts:55).
export const XR_SPLATS_MAX = 500_000;
export const XR_SSE_FAKTOR = 2;
export const XR_FOVEATION = 1;
// 0,8 je Achse → 64 % der nativen Pixelfläche, Reserve für zwei Augen und drei Datenarten.
export const XR_FRAMEBUFFER_FAKTOR = 0.8;

export function aktiviereXrProfil(instance: Instance) {
  const rueckbau: (() => void)[] = [];
  // Je Objekt und Feld: Wunschwert außerhalb von XR und zuletzt vom Profil gesetzter Wert.
  const gesehen = new WeakMap<object, Map<string, { wunsch: unknown; gesetzt: unknown }>>();
  let beendet = false;
  function wert<T extends object, K extends keyof T>(objekt: T, key: K, neu: T[K]): void {
    let keys = gesehen.get(objekt);
    if (!keys) { keys = new Map(); gesehen.set(objekt, keys); }
    let eintrag = keys.get(String(key));
    if (!eintrag) {
      const e = { wunsch: objekt[key] as unknown, gesetzt: undefined as unknown };
      eintrag = e;
      rueckbau.push(() => { objekt[key] = e.wunsch as T[K]; });
      keys.set(String(key), eintrag);
    } else if (!Object.is(objekt[key], eintrag.gesetzt)) {
      // Bei PC-VR bleibt die Desktop-Oberfläche bedienbar (Punktbudget ui.ts:45, Sonne sonne.ts:172):
      // eine fremde Änderung während XR ist der neue Wunsch für danach, wie edlWunsch in xr.ts.
      eintrag.wunsch = objekt[key];
    }
    objekt[key] = neu;
    eintrag.gesetzt = objekt[key];
  }
  function einmal<T extends object, K extends keyof T>(objekt: T, key: K, neu: T[K]): void {
    if (!gesehen.get(objekt)?.has(String(key))) wert(objekt, key, neu);
  }
  const xr = instance.renderer.xr;
  // WebXRManager.js:41, :835–842: kein Scale-Getter; Foveation-Getter ohne Layer undefined.
  // xr.ts ist der einzige Nutzer; die Ausgangswerte in r180 sind beide 1.
  const foveation = xr.getFoveation() ?? 1;
  xr.setFramebufferScaleFactor(XR_FRAMEBUFFER_FAKTOR); // WebXRManager.js:275: zwingend vor setSession.
  xr.setFoveation(XR_FOVEATION);
  const aktualisieren = (): void => {
    if (beendet) return;
    wert(instance.renderer.shadowMap, 'enabled', false);
    for (const e of instance.getEntities()) {
      if ('pointBudget' in e) {
        const wolke = e as typeof e & { pointBudget: number | null; subdivisionThreshold: number };
        punktStartFreigeben(wolke);
        wert(wolke, 'pointBudget', Math.min(wolke.pointBudget ?? XR_PUNKTE_MAX, XR_PUNKTE_MAX));
        einmal(wolke, 'subdivisionThreshold', wolke.subdivisionThreshold * XR_SSE_FAKTOR);
      }
      if ('errorTarget' in e && typeof e.errorTarget === 'number') {
        einmal(e, 'errorTarget', e.errorTarget * XR_SSE_FAKTOR);
      }
    }
    instance.scene.traverse((objekt: Object3D) => {
      if ('isLight' in objekt) wert(objekt, 'castShadow', false);
      // Spark wird ggf. erst während XR fertig geladen. Kein statischer Spark-Import im Desktop.
      if ('lodSplatCount' in objekt) {
        const spark = objekt as Object3D & { lodSplatCount: number | undefined };
        wert(spark, 'lodSplatCount', Math.min(spark.lodSplatCount ?? XR_SPLATS_MAX, XR_SPLATS_MAX));
      }
    });
  };
  return {
    aktualisieren,
    ende(): void {
      if (beendet) return;
      beendet = true;
      for (const zurueck of rueckbau.reverse()) zurueck();
      xr.setFoveation(foveation);
      xr.setFramebufferScaleFactor(1);
    },
  };
}
