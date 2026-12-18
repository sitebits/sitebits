import { describe, expect, it } from 'vitest';
import { Matrix4, Vector3 } from 'three';
import { erstelleXrEingabe, weltStrahl } from '../src/xrEingabe';
import { erstelleXrRig } from '../src/xrAdapter';

const raum = {} as XRReferenceSpace;
const matrix = new Matrix4().makeTranslation(0.125, 1.5, -0.5).toArray();
function quelle(werte: Partial<XRInputSource> = {}): XRInputSource {
  return { targetRayMode: 'tracked-pointer', handedness: 'right', targetRaySpace: {}, ...werte } as XRInputSource;
}
function frame(abstand = 0.1, vorhanden = true): XRFrame {
  return { getPose: () => vorhanden ? { transform: { matrix } } : null,
    getJointPose: (g: { finger?: boolean }) => ({ transform: { position: { x: g.finger ? abstand : 0, y: 0, z: 0 } } }),
  } as unknown as XRFrame;
}
const rig = erstelleXrRig(new Vector3(370000.123456, 5800000.654321, 42), new Vector3(0, 1, 0));

describe('XR-Eingaben aus session.inputSources', () => {
  it('transformiert den lokalen Strahl mit UTM-double und Z-oben', () => {
    const ray = weltStrahl(new Float32Array(matrix), rig.matrixWorld);
    expect(ray.origin.x).toBeCloseTo(370000.248456, 9);
    expect(ray.origin.y).toBeCloseTo(5800001.154321, 9);
    expect(ray.origin.z).toBeCloseTo(43.5, 10);
    expect(ray.direction.distanceTo(new Vector3(0, 1, 0))).toBeLessThan(1e-12);
  });
  it('liefert xr-standard-Triggerflanken und Thumbstick, nicht den Touchpad', () => {
    const taste = { pressed: false };
    const q = quelle({ gamepad: { mapping: 'xr-standard', buttons: [taste], axes: [0.2, 0.3, 0.8, -0.4] } as unknown as Gamepad });
    const e = erstelleXrEingabe();
    const lesen = () => e.frame([q], frame(), raum, rig.matrixWorld)[0]!;
    expect(lesen().ausloesen).toBe(false);
    taste.pressed = true;
    expect(lesen()).toMatchObject({ ausloesen: true, achsen: [0.8, -0.4] });
    expect(lesen().ausloesen).toBe(false);
    taste.pressed = false; lesen(); taste.pressed = true;
    expect(lesen().ausloesen).toBe(true);
    expect(e.frame([q], frame(0.1, false), raum, rig.matrixWorld)).toEqual([]);
    e.frame([], frame(), raum, rig.matrixWorld);
    expect(lesen().ausloesen).toBe(true);
  });
  it('ignoriert gewöhnliche Gamepads und liefert keine erfundenen Achsen', () => {
    const q = quelle({ gamepad: { mapping: 'standard', buttons: [{ pressed: true }], axes: [1, 1] } as unknown as Gamepad });
    expect(erstelleXrEingabe().frame([q], frame(), raum, rig.matrixWorld)[0]).toMatchObject({ ausloesen: false, achsen: undefined });
  });
  it('erkennt Gelenk-Pinch mit Hysterese; fehlende Gelenke lösen nicht aus', () => {
    const hand = new Map([['thumb-tip', {}], ['index-finger-tip', { finger: true }]]);
    const q = quelle({ hand: hand as unknown as XRHand });
    const e = erstelleXrEingabe();
    const lesen = (abstand: number) => e.frame([q], frame(abstand), raum, rig.matrixWorld)[0]!.ausloesen;
    expect(lesen(0.06)).toBe(false);
    expect(lesen(0.02)).toBe(true);
    expect(lesen(0.03)).toBe(false);
    expect(lesen(0.02)).toBe(false);
    expect(lesen(0.05)).toBe(false);
    expect(lesen(0.01)).toBe(true);
    hand.clear();
    expect(lesen(0)).toBe(false);
  });
  it('sichert transient-pointer im select-Frame, auch wenn die Quelle danach verschwunden ist', () => {
    const q = quelle({ targetRayMode: 'transient-pointer', handedness: 'none' });
    const e = erstelleXrEingabe();
    e.select({ inputSource: q, frame: frame() } as XRInputSourceEvent, raum, rig.matrixWorld);
    const [i] = e.frame([], frame(), raum, rig.matrixWorld);
    expect(i?.ausloesen).toBe(true);
    expect(i?.strahl.origin.x).toBeCloseTo(370000.248456, 9);
    expect(i?.achsen).toBeUndefined();
    expect(e.frame([q], frame(), raum, rig.matrixWorld)).toEqual([]);
    e.select({ inputSource: quelle(), frame: frame() } as XRInputSourceEvent, raum, rig.matrixWorld);
    expect(e.frame([], frame(), raum, rig.matrixWorld)).toEqual([]);
  });
  it('erzeugt nach kurzem Pose- oder Gelenkverlust bei gehaltenem Abzug/Pinch keine neue Flanke', () => {
    const taste = { pressed: true };
    const c = quelle({ gamepad: { mapping: 'xr-standard', buttons: [taste], axes: [] } as unknown as Gamepad });
    const e = erstelleXrEingabe();
    expect(e.frame([c], frame(), raum, rig.matrixWorld)[0]!.ausloesen).toBe(true);
    expect(e.frame([c], frame(0.1, false), raum, rig.matrixWorld)).toEqual([]);
    expect(e.frame([c], frame(), raum, rig.matrixWorld)[0]!.ausloesen).toBe(false);
    const hand = new Map([['thumb-tip', {}], ['index-finger-tip', { finger: true }]]);
    const h = quelle({ hand: hand as unknown as XRHand, handedness: 'left' });
    const lesen = () => e.frame([h], frame(0.01), raum, rig.matrixWorld)[0]!.ausloesen;
    expect(lesen()).toBe(true);
    hand.clear(); expect(lesen()).toBe(false);
    hand.set('thumb-tip', {}); hand.set('index-finger-tip', { finger: true });
    expect(lesen()).toBe(false);
  });
  it('löst einen Pinch nicht doppelt über Hand und transient-pointer aus (visionOS)', () => {
    const hand = new Map([['thumb-tip', {}], ['index-finger-tip', { finger: true }]]);
    const h = quelle({ hand: hand as unknown as XRHand });
    const t = quelle({ targetRayMode: 'transient-pointer', handedness: 'right' });
    const e = erstelleXrEingabe();
    // Erster Pinch: Hand erkennt zuerst, das select beim Loslassen kommt kurz danach und zählt nicht.
    expect(e.frame([h], frame(0.01), raum, rig.matrixWorld)[0]!.ausloesen).toBe(true);
    e.select({ inputSource: t, frame: frame() } as XRInputSourceEvent, raum, rig.matrixWorld);
    expect(e.frame([h], frame(0.06), raum, rig.matrixWorld).filter((i) => i.ausloesen)).toEqual([]);
    // Ab jetzt gilt der transiente Zeiger allein: ein neuer Hand-Pinch löst nicht mehr aus.
    expect(e.frame([h, t], frame(0.01), raum, rig.matrixWorld).filter((i) => i.ausloesen)).toEqual([]);
  });
});

it('liefert für VR-Messen die laufende transiente Pose, select ist nur Loslassen; alte Bedienung bleibt ereignisbasiert', () => {
  const q = quelle({ targetRayMode: 'transient-pointer', handedness: 'none' });
  const e = erstelleXrEingabe();
  expect(e.frame([q], frame(), raum, rig.matrixWorld)).toEqual([]);
  expect(e.frame([q], frame(), raum, rig.matrixWorld, true)[0]).toMatchObject({ gehalten: true, ausloesen: false });
  e.select({ inputSource: q, frame: frame() } as XRInputSourceEvent, raum, rig.matrixWorld);
  expect(e.frame([], frame(), raum, rig.matrixWorld, true)[0]).toMatchObject({ gehalten: false, ausloesen: true });
});
