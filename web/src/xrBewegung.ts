import { Quaternion, Vector3 } from 'three';
import type { Group } from 'three';

/** Ungemessene Komfort-Startwerte; Desktop-Vorgabe ist 15°, in XR ausdrücklich 30°. */
export const DREHSCHRITT_GRAD = 30;
export const STICK_AUSLOESEN = 0.7;
export const STICK_RUECKSTELLEN = 0.25;
export const TELEPORT_NEIGUNG_GRAD = 25;
export const ABBLENDEN_MS = 90;
export const AUFBLENDEN_MS = 120;
/** Nur Ersatz bei fehlendem local-floor; local selbst enthält keine Bodenhöhe. */
export const AUGENHOEHE_ERSATZ_M = 1.6;

export function waagerecht(normale?: Vector3): boolean {
  return normale === undefined || (normale.lengthSq() > 0 &&
    Math.abs(normale.z) / normale.length() >= Math.cos(TELEPORT_NEIGUNG_GRAD * Math.PI / 180));
}

/** Kopf landet über dem Ziel, auch nach physischem Gehen im Referenzraum. Gier unverändert. */
export function teleportiere(rig: Group, kopfLokal: Vector3, ziel: Vector3, augenhoehe: number): void {
  const versatz = kopfLokal.clone().multiply(rig.scale).applyQuaternion(rig.quaternion);
  rig.position.copy(ziel).add(new Vector3(0, 0, augenhoehe * rig.scale.z)).sub(versatz);
  rig.updateMatrixWorld(true);
}

/** Um den Kopf drehen, nicht um den Ursprung der Spielfläche. */
export function dreheSchritt(rig: Group, kopfLokal: Vector3, grad: number): void {
  const kopf = kopfLokal.clone().applyMatrix4(rig.matrixWorld);
  rig.quaternion.premultiply(new Quaternion().setFromAxisAngle(new Vector3(0, 0, 1), grad * Math.PI / 180));
  rig.position.copy(kopf).sub(kopfLokal.clone().multiply(rig.scale).applyQuaternion(rig.quaternion));
  rig.updateMatrixWorld(true);
}

export function erstelleSchrittdrehung() {
  let bereit = true;
  return (x: number, grad = DREHSCHRITT_GRAD): number => {
    if (!Number.isFinite(x)) return 0;
    if (Math.abs(x) < STICK_RUECKSTELLEN) bereit = true;
    if (!bereit || Math.abs(x) < STICK_AUSLOESEN) return 0;
    bereit = false;
    return -Math.sign(x) * grad;
  };
}

/** Bewegung erst nach einem vollständig schwarzen Bild; kein Timer außerhalb des XR-Takts. */
export function erstelleAbblendung() {
  let beginn: number | null = null, aktion: (() => void) | null = null, schwarz = false;
  return {
    starten(zeit: number, bewegen: () => void): boolean {
      if (beginn !== null) return false;
      beginn = zeit; aktion = bewegen; schwarz = false;
      return true;
    },
    frame(zeit: number): number {
      if (beginn === null) return 0;
      const dauer = zeit - beginn;
      if (dauer < ABBLENDEN_MS) return Math.max(0, dauer / ABBLENDEN_MS);
      if (!schwarz) { schwarz = true; return 1; }
      if (aktion) { aktion(); aktion = null; beginn = zeit - ABBLENDEN_MS; return 1; }
      const deckung = 1 - (zeit - beginn - ABBLENDEN_MS) / AUFBLENDEN_MS;
      if (deckung <= 0) beginn = null;
      return Math.max(0, deckung);
    },
    get aktiv() { return beginn !== null; },
  };
}
