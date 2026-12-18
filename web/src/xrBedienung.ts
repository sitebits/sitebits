import { erstelleXrMessung, PROBE_ABSTAND_MS } from './xrMessen';
import type { XrMessenAnbindung } from './xrMessen';
import { sucheXrMesspunkt } from './xrMessPick';
import type { XrMessQuellen } from './xrMessPick';
import { erstelleXrMessAnzeige } from './xrMessAnzeige';
import type { MeasureKind } from './measureStore';
import { BackSide, Group, Mesh, MeshBasicMaterial, Quaternion, RingGeometry, SphereGeometry, Vector3 } from 'three';
import type { PerspectiveCamera, Ray } from 'three';
import { erstelleXrEingabe } from './xrEingabe';
import { AUGENHOEHE_ERSATZ_M, dreheSchritt, erstelleAbblendung, erstelleSchrittdrehung, teleportiere } from './xrBewegung';
import { erstelleXrMenue, stationsMenue, messMenue } from './xrMenue';
import { erstelleXrMassstab } from './xrMassstab';
import { erstelleXrPanorama } from './xrPanorama';
import type { LayerRegistry } from './layers';
import type { Station } from './stations';
import type { XrMenueAktion, XrMenueEintrag } from './xrMenue';
import { sucheXrZiel } from './xrZiel';
import type { XrPickUmgebung } from './xrZiel';

/** Ungemessene CPU-Zeitscheibe der Wolkenvorschau; ein Generator-Schritt kann darüber liegen. */
const PICK_SCHEIBE_MS = 2;
const ZIEL_ALTER_MS = 250;

export interface XrBetrachten {
  stationen: readonly Station[]; ebenen: LayerRegistry; paketBasis: string; mitte(): Vector3;
}

export function erstelleXrBedienung(o: XrPickUmgebung & {
  messen?: XrMessenAnbindung & XrMessQuellen; betrachten?: XrBetrachten; session: XRSession; rig: Group; kamera: PerspectiveCamera; melde(text: string): void;
}) {
  const { session, rig, kamera } = o;
  const eingabe = erstelleXrEingabe();
  const menue = erstelleXrMenue();
  const massstab = erstelleXrMassstab(rig);
  const panorama = erstelleXrPanorama(o.v.instance.scene, o.betrachten?.paketBasis ?? '', o.melde);
  let seite: 'haupt' | 'ebenen' | 'stationen' | 'messen' | 'befunde' = 'haupt', stationSeite = 0, befundSeite = 0;
  const messung = o.messen ? erstelleXrMessung(o.messen) : null;
  const anzeige = o.messen ? erstelleXrMessAnzeige() : null;
  if (anzeige) o.v.instance.scene.add(anzeige.gruppe);
  let messSuche: { lauf: ReturnType<typeof sucheXrMesspunkt> } | null = null;
  let messQuelle: XRInputSource | null = null, messGeste = false, letzteProbe = -Infinity;
  const kategorien = [
    { id: 'wolke', text: 'Wolke', arten: ['pointcloud'] },
    { id: 'mesh', text: 'Mesh', arten: ['mesh', 'mesh-tiles'] },
    { id: 'splat', text: 'Splat', arten: ['splats'] },
  ];
  const ebenen = (id: string) => o.betrachten?.ebenen.entries().filter((e) => e.supported && kategorien.find((k) => k.id === id)?.arten.includes(e.kind)) ?? [];
  const menueAktualisieren = (): void => {
    let eintraege: XrMenueEintrag[];
    if (seite === 'messen') eintraege = messMenue();
    else if (seite === 'befunde') eintraege = stationsMenue((o.messen?.kategorien ?? []).map(name => ({ id: name, name })), befundSeite).map(e => ({ ...e, aktion: e.aktion.startsWith('station:') ? `befund:${e.aktion.slice(8)}` : e.aktion }));
    else if (seite === 'stationen') eintraege = stationsMenue(o.betrachten?.stationen ?? [], stationSeite);
    else if (seite === 'ebenen') eintraege = [
      ...kategorien.filter((k) => ebenen(k.id).length).map((k): XrMenueEintrag => ({
        aktion: `ebene:${k.id}`, text: `${k.text}: ${ebenen(k.id).some((e) => e.visible) ? 'an' : 'aus'}`,
      })), { aktion: 'haupt', text: 'Zurück' },
    ];
    else eintraege = [
      { aktion: 'verlassen', text: 'VR verlassen' }, { aktion: 'start', text: 'Zurück zum Start' },
      { aktion: 'massstab', text: massstab.tisch ? '1:1' : 'Tischmodell' },
      { aktion: 'ebenen', text: 'Ebenen' }, { aktion: 'stationen', text: 'Stationen' },
      ...(messung ? [{ aktion: 'messen' as const, text: 'Messen' }, { aktion: 'befunde' as const, text: 'Befund setzen' }] : []),
      ...(panorama.station ? [{ aktion: 'panorama' as const, text: 'Panorama verlassen' }] : []),
    ];
    menue.aktualisieren(eintraege);
  };
  const ring = new Mesh(new RingGeometry(0.13, 0.19, 48), new MeshBasicMaterial({ color: 0x66ffbb, side: 2, depthWrite: false }));
  ring.name = 'scanview-xr-ziel'; ring.visible = false;
  const dunkel = new MeshBasicMaterial({ color: 0, side: BackSide, transparent: true, opacity: 0, depthTest: false, depthWrite: false });
  const blende = new Mesh(new SphereGeometry(1, 24, 16), dunkel);
  blende.name = 'scanview-xr-blende';
  blende.frustumCulled = false; blende.renderOrder = 20000; blende.visible = false;
  o.v.instance.scene.add(rig, menue.gruppe, ring, blende);
  const startPosition = rig.position.clone(), startDrehung = rig.quaternion.clone();
  const fade = erstelleAbblendung();
  const drehen = new Map<XRInputSource, ReturnType<typeof erstelleSchrittdrehung>>();
  let bodenRaum: XRReferenceSpace | null = null;
  let beendet = false;
  // `local` hält den Phase-0-Einstieg exakt. local-floor dient nur zur gemessenen Augenhöhe.
  void session.requestReferenceSpace('local-floor').then((r) => { if (!beendet) bodenRaum = r; }, () => undefined);
  let augenhoehe = AUGENHOEHE_ERSATZ_M;
  let ziel: Vector3 | null = null, zielZeit = 0;
  let zielStrahl: Ray | null = null, zielQuelle: XRInputSource | null = null;
  let suche: { quelle: XRInputSource; strahl: Ray; lauf: ReturnType<typeof sucheXrZiel>; ausloesen: boolean; zeit: number } | null = null;
  const select = (e: XRInputSourceEvent): void => {
    const raum = o.v.instance.renderer.xr.getReferenceSpace();
    if (raum) eingabe.select(e, raum, rig.matrixWorld);
  };
  session.addEventListener('select', select);
  const kopf = new Vector3();
  const sprung = (zeit: number, punkt: Vector3): void => {
    const z = punkt.clone();
    fade.starten(zeit, () => { panorama.verlassen(); teleportiere(rig, kopf, z, augenhoehe); });
  };
  const aehnlich = (a: Ray, b: Ray): boolean => a.origin.distanceTo(b.origin) < 0.04 * rig.scale.x && a.direction.dot(b.direction) > 0.9995;
  const aktion = (knopf: XrMenueAktion, zeit: number, blick: Vector3): void => {
    if (knopf === 'verlassen') void session.end().catch((e: unknown) => o.melde(`VR-Ende fehlgeschlagen: ${String(e)}`));
    else if (knopf === 'start') fade.starten(zeit, () => {
      panorama.verlassen(); massstab.zurueck(); rig.position.copy(startPosition); rig.quaternion.copy(startDrehung); rig.updateMatrixWorld(true);
    });
    else if (knopf === 'massstab') fade.starten(zeit, () => {
      panorama.verlassen(); massstab.wechseln(kopf, blick, o.betrachten?.mitte() ?? startPosition, augenhoehe);
    });
    else if (knopf === 'panorama') panorama.verlassen();
    else if (knopf === 'haupt' || knopf === 'ebenen' || knopf === 'stationen' || knopf === 'messen' || knopf === 'befunde') seite = knopf;
    else if (knopf === 'vorige') { if (seite === 'befunde') befundSeite = Math.max(0, befundSeite - 1); else stationSeite = Math.max(0, stationSeite - 1); }
    else if (knopf === 'naechste') { if (seite === 'befunde') befundSeite++; else stationSeite++; }
    else if (knopf.startsWith('messen:')) { panorama.verlassen(); messung?.waehlen(knopf.slice(7) as MeasureKind); }
    else if (knopf.startsWith('befund:')) { panorama.verlassen(); messung?.waehlen('poi', knopf.slice(7)); }
    else if (knopf === 'rueckgaengig') messung?.zurueck();
    else if (knopf === 'abbrechen') messung?.abbrechen();
    else if (knopf === 'fertig') messung?.fertig();
    else if (knopf.startsWith('ebene:')) {
      const liste = ebenen(knopf.slice(6)), an = !liste.some((e) => e.visible);
      for (const e of liste) o.betrachten!.ebenen.setVisible(e.id, an);
    } else if (knopf.startsWith('station:')) {
      const station = o.betrachten?.stationen.find((s) => s.id === knopf.slice(8));
      if (station) fade.starten(zeit, () => {
        massstab.station(kopf, station.pose.translation); panorama.oeffnen(station); seite = 'haupt';
      });
    }
  };
  return {
    frame(zeit: number, frame: XRFrame, raum: XRReferenceSpace): void {
      if (beendet) return;
      const pose = frame.getViewerPose(raum);
      if (!pose) { messung?.unterbrechen(); messSuche = null; if (anzeige) anzeige.gruppe.visible = false; ring.visible = menue.gruppe.visible = false; suche = null; ziel = null; return; }
      const p = pose.transform.position;
      kopf.set(p.x, p.y, p.z);
      const hoehe = bodenRaum && frame.getViewerPose(bodenRaum)?.transform.position.y;
      if (typeof hoehe === 'number' && hoehe > 0.2 && hoehe < 3) augenhoehe = hoehe;
      rig.updateMatrixWorld(true);
      menueAktualisieren();
      const quellen = Array.from(session.inputSources);
      for (const q of drehen.keys()) if (!quellen.includes(q)) drehen.delete(q);
      const links = quellen.find((q) => q.handedness === 'left' && q.targetRayMode !== 'transient-pointer');
      const handPose = links && frame.getPose(links.gripSpace ?? links.targetRaySpace, raum);
      const kopfWelt = kopf.clone().applyMatrix4(rig.matrixWorld);
      menue.gruppe.visible = !links || !!handPose;
      if (handPose) {
        const h = handPose.transform.position;
        menue.gruppe.position.set(h.x, h.y, h.z).applyMatrix4(rig.matrixWorld);
        menue.gruppe.position.z += 0.12 * rig.scale.z;
      } else {
        // Blick+Pinch ohne linke Quelle: dasselbe Menü vor dem Kopf, erreichbar ohne Controller.
        const q = pose.transform.orientation;
        const versatz = new Vector3(-0.25, -0.15, -0.6).applyQuaternion(new Quaternion(q.x, q.y, q.z, q.w));
        menue.gruppe.position.copy(kopf).add(versatz).applyMatrix4(rig.matrixWorld);
      }
      menue.gruppe.scale.copy(rig.scale);
      menue.gruppe.up.set(0, 0, 1);
      menue.gruppe.lookAt(kopfWelt);
      menue.gruppe.updateMatrixWorld(true);
      const inputs = eingabe.frame(quellen, frame, raum, rig.matrixWorld, !!messung?.modus);
      const zeiger = inputs.find((i) => i.ausloesen && i.quelle !== links)
        ?? (messung?.modus ? inputs.find(i => i.quelle.targetRayMode === 'transient-pointer' && i.gehalten) : undefined)
        ?? inputs.find((i) => i.quelle.handedness === 'right') ?? inputs.find((i) => i.quelle !== links);
      for (const i of inputs) {
        let schritt = drehen.get(i.quelle);
        if (!schritt) { schritt = erstelleSchrittdrehung(); drehen.set(i.quelle, schritt); }
        const grad = schritt(i.achsen?.[0] ?? 0);
        if (grad) fade.starten(zeit, () => dreheSchritt(rig, kopf, grad));
      }
      const knopf = zeiger && menue.gruppe.visible ? menue.treffer(zeiger.strahl) : null;
      if (knopf && zeiger?.ausloesen && !fade.aktiv) {
        const q = pose.transform.orientation;
        aktion(knopf, zeit, new Vector3(0, 0, -1).applyQuaternion(new Quaternion(q.x, q.y, q.z, q.w)));
      }
      if (beendet) return;
      if (messung?.modus) {
        suche = null; ziel = null;
        const gehalten = !!zeiger?.gehalten;
        if (!gehalten || knopf || fade.aktiv || zeiger?.quelle !== messQuelle) {
          messung.unterbrechen(); messSuche = null;
        }
        // Poseverlust ist kein Loslassen: derselbe gehaltene Druck darf danach nicht doppelt zählen.
        if (zeiger?.gehalten === false) messGeste = false;
        if (gehalten && zeiger?.quelle !== messQuelle) messGeste = false;
        if (gehalten && !messGeste) {
          messGeste = true; messQuelle = zeiger!.quelle;
          if (!knopf && !fade.aktiv) { messung.starten(zeit, massstab.tisch ? 100 : 1); letzteProbe = -Infinity; }
        }
        if (messung.haelt && zeiger) {
          if (!messSuche && zeit - letzteProbe >= PROBE_ABSTAND_MS) {
            messSuche = { lauf: sucheXrMesspunkt({ ...o, ...o.messen! }, zeiger.strahl.clone()) };
          }
          if (messSuche) {
            const beginn = performance.now();
            do {
              const schritt = messSuche.lauf.next();
              if (schritt.done) { letzteProbe = zeit; messung.probe(zeit, schritt.value); messSuche = null; break; }
            } while (performance.now() - beginn < PICK_SCHEIBE_MS);
          }
          messung.weiter(zeit, massstab.tisch ? 100 : 1);
          if (!messung.haelt) messSuche = null;
        }
      }
      else if (fade.aktiv || knopf) { suche = null; ziel = null; }
      else if (zeiger) {
        if (ziel && (zielQuelle !== zeiger.quelle || !zielStrahl || !aehnlich(zielStrahl, zeiger.strahl) || zeit - zielZeit > ZIEL_ALTER_MS)) ziel = null;
        if (zeiger.ausloesen && ziel) { sprung(zeit, ziel); suche = null; ziel = null; }
        else {
          if (suche && !suche.ausloesen && (suche.quelle !== zeiger.quelle || !aehnlich(suche.strahl, zeiger.strahl))) suche = null;
          if (!suche) suche = { quelle: zeiger.quelle, strahl: zeiger.strahl.clone(), lauf: sucheXrZiel(o, zeiger.strahl.clone(), rig.scale.x), ausloesen: zeiger.ausloesen, zeit };
          // Frist ab dem Auslösen, nicht ab Beginn der Vorschau-Suche.
          else if (zeiger.ausloesen && aehnlich(suche.strahl, zeiger.strahl)) { suche.ausloesen = true; suche.zeit = zeit; }
        }
      } else if (!suche?.ausloesen) { suche = null; ziel = null; }
      if (suche) {
        if (zeit - suche.zeit > 1000) suche = null;
        else {
          const beginn = performance.now();
          do {
            const schritt = suche.lauf.next();
            if (schritt.done) {
              ziel = schritt.value; zielZeit = zeit; zielStrahl = suche.strahl; zielQuelle = suche.quelle;
              if (ziel && suche.ausloesen) { sprung(zeit, ziel); ziel = null; }
              suche = null;
              break;
            }
          } while (performance.now() - beginn < PICK_SCHEIBE_MS);
        }
      }
      if (anzeige && messung) {
        anzeige.aktualisieren(messung.text, messung.punkte);
        const q = pose.transform.orientation;
        anzeige.positionieren(kopf, new Quaternion(q.x, q.y, q.z, q.w), rig);
      }
      ring.visible = ziel !== null && !fade.aktiv;
      ring.scale.copy(rig.scale);
      if (ziel) ring.position.copy(ziel).add(new Vector3(0, 0, 0.015 * rig.scale.z));
      dunkel.opacity = fade.frame(zeit);
      blende.visible = dunkel.opacity > 0;
      blende.position.copy(kopf).applyMatrix4(rig.matrixWorld);
      blende.scale.setScalar(Math.max(1, kamera.near * 2) * rig.scale.x);
      panorama.frame(blende.position, kamera.near * rig.scale.x, kamera.far * rig.scale.x);
    },
    ende(): void {
      if (beendet) return;
      beendet = true; suche = null; messSuche = null; messung?.abbrechen(); anzeige?.ende();
      session.removeEventListener('select', select);
      menue.ende(); panorama.ende();
      ring.removeFromParent(); ring.geometry.dispose(); ring.material.dispose();
      blende.removeFromParent(); blende.geometry.dispose(); dunkel.dispose();
      rig.removeFromParent();
    },
  };
}
