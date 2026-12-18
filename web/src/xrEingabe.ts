// Nur im XR-Chunk. Posen kommen ausschließlich aus der laufenden Sitzung.
import { Matrix4, Ray, Vector3 } from 'three';

/** Ungemessene Startwerte in Metern; Hysterese verhindert wiederholtes Pinchen am Grenzwert. */
export const PINCH_ZU_M = 0.025;
export const PINCH_AUF_M = 0.04;
/** Ein Pinch dauert selten länger; danach gilt ein transientes select wieder als eigene Geste. */
export const DOPPEL_SPERRE_MS = 1500;
export interface XrEingabe {
  quelle: XRInputSource;
  strahl: Ray;
  ausloesen: boolean;
  gehalten?: boolean;
  achsen?: readonly [number, number];
}

export function weltStrahl(matrix: ArrayLike<number>, rig: Matrix4): Ray {
  const pose = new Matrix4().fromArray(Array.from(matrix));
  // Erst lokale Pose, dann UTM-Translation in JS-double; niemals UTM in Float32 zurückschreiben.
  return new Ray(new Vector3().setFromMatrixPosition(pose).applyMatrix4(rig),
    new Vector3(0, 0, -1).transformDirection(pose).transformDirection(rig));
}

export function erstelleXrEingabe() {
  const gedrueckt = new Map<XRInputSource, boolean>();
  const ereignisse: XrEingabe[] = [];
  // visionOS liefert mit hand-tracking Hände UND transient-pointer; derselbe Pinch darf nur einmal auslösen.
  // Sobald ein transienter Zeiger auftaucht, lösen Hand-Pinches nicht mehr aus (die Hand bleibt Menüträger);
  // ein select kurz nach einem Hand-Auslöser (erster Pinch, bevor der transiente Zeiger sichtbar war) zählt nicht.
  let transientGesehen = false;
  let letzterHandAusloeser = -Infinity;
  const strahl = (quelle: XRInputSource, frame: XRFrame, raum: XRReferenceSpace, rig: Matrix4): Ray | null => {
    const pose = frame.getPose(quelle.targetRaySpace, raum);
    return pose ? weltStrahl(pose.transform.matrix, rig) : null;
  };
  return {
    select(e: XRInputSourceEvent, raum: XRReferenceSpace, rig: Matrix4): void {
      // Transiente Quellen können vor dem nächsten Animationsbild verschwinden: Ereignispose jetzt sichern.
      if (e.inputSource.targetRayMode !== 'transient-pointer') return;
      transientGesehen = true;
      if (performance.now() - letzterHandAusloeser < DOPPEL_SPERRE_MS) return;
      const ray = strahl(e.inputSource, e.frame, raum, rig);
      if (ray) ereignisse.push({ quelle: e.inputSource, strahl: ray, ausloesen: true, gehalten: false });
    },
    frame(quellen: Iterable<XRInputSource>, frame: XRFrame, raum: XRReferenceSpace, rig: Matrix4, messen = false): XrEingabe[] {
      const aktuell = new Set(quellen);
      for (const q of gedrueckt.keys()) if (!aktuell.has(q)) gedrueckt.delete(q);
      const ausgabe = ereignisse.splice(0);
      for (const q of aktuell) if (q.targetRayMode === 'transient-pointer') transientGesehen = true;
      for (const q of aktuell) {
        if (q.targetRayMode === 'transient-pointer') {
          const r = messen ? strahl(q, frame, raum, rig) : null;
          if (r && !ausgabe.some(i => i.quelle === q)) ausgabe.push({ quelle: q, strahl: r, ausloesen: false, gehalten: true });
          continue;
        }
        const ray = strahl(q, frame, raum, rig);
        // Pose kurz verloren: Druckzustand behalten, sonst wird ein gehaltener Abzug/Pinch zur neuen Flanke.
        if (!ray) continue;
        const vorher = gedrueckt.get(q) ?? false;
        let an = false, verfolgbar = true;
        let achsen: XrEingabe['achsen'];
        if (q.hand) {
          const daumen = q.hand.get('thumb-tip'), finger = q.hand.get('index-finger-tip');
          const a = daumen && frame.getJointPose?.(daumen, raum);
          const b = finger && frame.getJointPose?.(finger, raum);
          if (a && b) {
            const p = a.transform.position, r = b.transform.position;
            an = Math.hypot(p.x - r.x, p.y - r.y, p.z - r.z) < (vorher ? PINCH_AUF_M : PINCH_ZU_M);
          } else { an = vorher; verfolgbar = false; } // Flanke halten, aber keine Messprobe bei verlorenen Gelenken.
          if (an && !vorher && transientGesehen) { gedrueckt.set(q, an); ausgabe.push({ quelle: q, strahl: ray, ausloesen: false, achsen }); continue; }
          if (an && !vorher) letzterHandAusloeser = performance.now();
        } else if (q.gamepad?.mapping === 'xr-standard') {
          an = q.gamepad.buttons[0]?.pressed ?? false;
          // xr-standard: 0/1 Touchpad, 2/3 Thumbstick (IWER lib/device/configs/controller/meta.js:20–26).
          const a = q.gamepad.axes;
          if (a.length >= 4) achsen = [a[2]!, a[3]!];
        }
        gedrueckt.set(q, an);
        ausgabe.push({ quelle: q, strahl: ray, ausloesen: an && !vorher, gehalten: verfolgbar ? an && !(q.hand && transientGesehen) : undefined, achsen });
      }
      return ausgabe;
    },
  };
}
