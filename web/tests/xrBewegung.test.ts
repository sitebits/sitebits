import { describe, expect, it, vi } from 'vitest';
import { Quaternion, Vector3 } from 'three';
import { erstelleXrRig } from '../src/xrAdapter';
import { dreheSchritt, erstelleAbblendung, erstelleSchrittdrehung, teleportiere, waagerecht } from '../src/xrBewegung';

describe('XR-Komfort und Präzision', () => {
  it('setzt den Kopf mit physischem Versatz über das Ziel, bewahrt Gier und UTM-Nachkommastellen', () => {
    const rig = erstelleXrRig(new Vector3(370000, 5800000, 42), new Vector3(1, 1, 0));
    const q = rig.quaternion.clone();
    const kopf = new Vector3(0.234567, -0.12, -0.345678);
    const ziel = new Vector3(370001.123456, 5800002.654321, 39.123456);
    teleportiere(rig, kopf, ziel, 1.68);
    const welt = kopf.clone().applyMatrix4(rig.matrixWorld);
    expect(welt.distanceTo(ziel.clone().add(new Vector3(0, 0, 1.68)))).toBeLessThan(1e-9);
    expect(rig.quaternion.toArray()).toEqual(q.toArray());
  });
  it('akzeptiert waagerechte und unbekannte Wolkennormalen, verwirft Wand und degenerierte Fläche', () => {
    expect(waagerecht()).toBe(true);
    expect(waagerecht(new Vector3(0, 0, -4))).toBe(true);
    expect(waagerecht(new Vector3(0.2, 0, 1))).toBe(true);
    expect(waagerecht(new Vector3(1, 0, 1))).toBe(false);
    expect(waagerecht(new Vector3(1, 0, 0))).toBe(false);
    expect(waagerecht(new Vector3())).toBe(false);
  });
  it('dreht einmal je Stickauslenkung, mit Hysterese und beiden Richtungen', () => {
    const d = erstelleSchrittdrehung();
    expect([0.1, 0.8, 1, -1, 0.3, 0.1, -0.8].map((x) => d(x))).toEqual([0, -30, 0, 0, 0, 0, 30]);
    expect(d(NaN)).toBe(0);
  });
  it('dreht um den Kopf ohne Ortsverlust bei UTM', () => {
    const rig = erstelleXrRig(new Vector3(370000.123456, 5800000.654321, 42), new Vector3(0, 1, 0));
    const kopf = new Vector3(0.4, 0.2, -0.3);
    const vorher = kopf.clone().applyMatrix4(rig.matrixWorld);
    const q = rig.quaternion.clone();
    dreheSchritt(rig, kopf, -30);
    expect(kopf.clone().applyMatrix4(rig.matrixWorld).distanceTo(vorher)).toBeLessThan(1e-9);
    const erwartet = new Quaternion().setFromAxisAngle(new Vector3(0, 0, 1), -Math.PI / 6).multiply(q);
    expect(rig.quaternion.angleTo(erwartet)).toBeLessThan(1e-7);
  });
  it('zeichnet erst schwarz, bewegt genau einmal und blendet wieder auf', () => {
    const f = erstelleAbblendung(), bewegen = vi.fn();
    expect(f.starten(0, bewegen)).toBe(true);
    expect(f.frame(45)).toBe(0.5);
    expect(f.starten(50, bewegen)).toBe(false);
    expect(f.frame(100)).toBe(1);
    expect(bewegen).not.toHaveBeenCalled();
    expect(f.frame(115)).toBe(1);
    expect(bewegen).toHaveBeenCalledTimes(1);
    expect(f.frame(175)).toBeCloseTo(0.5);
    expect(f.frame(240)).toBe(0);
    expect(f.aktiv).toBe(false);
  });
});
