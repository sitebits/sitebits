import type { XrMessenAnbindung } from './xrMessen';
import type { XrMessQuellen } from './xrMessPick';
import { PerspectiveCamera, Vector3 } from 'three';
import type { Viewer } from './viewer';
import type { Begehen } from './begehen';
import type { Panorama } from './panorama';
import type { ThroughCamera } from './throughCamera';
import type { PadSteuerung } from './padSteuerung';
import type { Sonne } from './sonne';
import { erstelleXrRig, schuetzeXrRenderziel, uebernehmeXrSchleife } from './xrAdapter';
import type { XrMainLoop } from './xrAdapter';
import { aktiviereXrProfil } from './xrProfil';
import { erstelleXrBedienung } from './xrBedienung';
import { aktiviereXrDetails, vereinigeXrAugen } from './xrDetails';
import type { XrBetrachten } from './xrBedienung';
import type { XrPickUmgebung } from './xrZiel';
import './styles/xr.css';

interface XrStatus { aktiv: boolean; frames: number; letzteFrameMs: number; renderZielOk: boolean }
declare global {
  interface Window {
    __scanviewXr?: { status(): XrStatus; ende(): Promise<void> };
  }
}

export async function installiereXr(o: {
  messen?: XrMessenAnbindung & XrMessQuellen; betrachten?: XrBetrachten; v: Viewer; walk: Begehen; pano: Panorama; durch: ThroughCamera; pad: PadSteuerung;
  sonne: Sonne | null; melde(text: string): void;
  meshes: XrPickUmgebung['meshes']; erlaubt: XrPickUmgebung['erlaubt'];
}): Promise<void> {
  if (new URLSearchParams(location.search).get('xr') !== '1') return;
  const { instance, controls } = o.v;
  const renderer = instance.renderer;
  const zustand: XrStatus = { aktiv: false, frames: 0, letzteFrameMs: 0, renderZielOk: false };
  let sitzung: XRSession | null = null;
  let beende: (() => void) | null = null;
  let startend = false;
  const fehler = (e: unknown): void => o.melde(`VR nicht verfügbar: ${e instanceof Error ? e.message : String(e)}`);
  const ende = async (): Promise<void> => { await sitzung?.end(); };
  window.__scanviewXr = { status: () => ({ ...zustand }), ende };
  if (!navigator.xr || !await navigator.xr.isSessionSupported('immersive-vr')) return;
  const knopf = document.createElement('button');
  knopf.type = 'button';
  knopf.className = 'sv-xr';
  knopf.textContent = 'In VR ansehen';
  document.body.append(knopf);

  const starten = async (): Promise<void> => {
    if (startend || sitzung) return;
    startend = true;
    knopf.disabled = true;
    try {
      // Im Klick-Stack anfordern: Browser verlangen die unmittelbare Benutzeraktivierung.
      const session = await navigator.xr!.requestSession('immersive-vr', { optionalFeatures: ['local-floor', 'hand-tracking'] });
      sitzung = session;
      // Phase 0 beendet Begehen, Panorama und Fotofahrt über deren APIs; Pad und Sonnenzeitraffer
      // pausieren. Damit schreiben begehen.ts, padSteuerung.ts, panorama.ts, throughCamera.ts
      // und sonne.ts nicht mehr zwischen XR-Frames. Rückkehr ist in die ruhende Desktop-Ansicht.
      o.walk.beenden(null);
      o.pano.leave();
      o.durch.leave();
      o.pad.pausiere(true);
      const sonneSpielte = o.sonne?.spielt ?? false;
      o.sonne?.setzen({ spielt: false });
      const kamera = instance.view.camera;
      if (!(kamera instanceof PerspectiveCamera)) throw new Error('VR benötigt eine perspektivische Kamera');
      const vorher = kamera.clone();
      const eltern = kamera.parent;
      const ziel = controls.target.clone();
      const controlsAn = controls.enabled;
      const viewControls = instance.view.controls;
      const optionen = instance.renderingOptions;
      const edl = optionen.enableEDL;
      const inpainting = optionen.enableInpainting;
      const occlusion = optionen.enablePointCloudOcclusion;
      const automatisch = instance.mainLoop.automaticCameraPlaneComputation;
      const xrAn = renderer.xr.enabled;
      const xrKameraAuto = renderer.xr.cameraAutoUpdate;
      // Pixelverhältnis selbst sichern: three merkt es sich erst nach `await gl.makeXRCompatible()`
      // (WebXRManager.js:415–420, Startwerte null/(0,0) in :67–68). Endet die Sitzung davor oder wirft
      // makeXRCompatible, setzt onSessionEnd (:261–262) setPixelRatio(null) + setSize(0,0) → schwarze Leinwand.
      const pixel = renderer.getPixelRatio();
      // Tiefenschattierung während XR nur vormerken: Der Desktop-Schalter (ui.ts:46) bliebe bei PC-VR bedienbar
      // und schaltete sonst die nicht stereo-fähige EDL-Pipeline ins XR-Bild; beim Ende gilt der letzte Wunsch.
      const setEdlOriginal = o.v.setEdl;
      let edlWunsch = edl;
      o.v.setEdl = (an: boolean) => { edlWunsch = an; };
      // WebXRManager.js:44: Vorgabe local-floor, kein Getter in r180; dieser Adapter ist der einzige XR-Nutzer.
      const referenz = 'local-floor';
      const rig = erstelleXrRig(kamera.getWorldPosition(new Vector3()), kamera.getWorldDirection(new Vector3()));
      // `local` ist obligatorisch: Ursprung auf Augenhöhe statt geschätzter 1,6 m über local-floor.
      // WebXRManager.js:754–757 multipliziert lokale Pose mit camera.parent.matrixWorld (JS-double).
      rig.add(kamera);
      kamera.position.set(0, 0, 0);
      kamera.quaternion.identity();
      kamera.scale.set(1, 1, 1);
      kamera.near = Math.min(vorher.near, 0.1);
      rig.updateMatrixWorld(true);
      // MainLoop.js:191–208 / View.js:224–257: setSize und update schreiben Projektion, später
      // matrixAutoUpdate=false. Eine Weltkamera hält Giro3Ds position-basierte LOD-Rechnung korrekt;
      // ihre Projektion kommt ausschließlich aus three, die Augen bleiben unberührt (kein Fork).
      const weltkamera = new PerspectiveCamera();
      weltkamera.updateProjectionMatrix = () => undefined;
      instance.view.camera = weltkamera;
      instance.view.setControls(null);
      controls.enabled = false;
      optionen.enableEDL = optionen.enableInpainting = optionen.enablePointCloudOcclusion = false;
      instance.mainLoop.automaticCameraPlaneComputation = false;
      renderer.xr.cameraAutoUpdate = false;
      renderer.xr.enabled = true;
      renderer.xr.setReferenceSpaceType('local');
      const schleife = uebernehmeXrSchleife(instance.mainLoop as unknown as XrMainLoop<typeof instance>, instance, weltkamera);
      const schutz = schuetzeXrRenderziel(renderer);
      let letzteZeit: number | null = null;
      let beendet = false;
      let profil: ReturnType<typeof aktiviereXrProfil> | null = null;
      const details = aktiviereXrDetails(instance, kamera, weltkamera);
      let bedienung: ReturnType<typeof erstelleXrBedienung> | null = null;
      beende = () => {
        if (beendet) return;
        beendet = true;
        zustand.aktiv = false;
        renderer.setAnimationLoop(null);
        schutz.ende();
        schleife.ende();
        bedienung?.ende();
        details.ende();
        profil?.ende();
        kamera.removeFromParent();
        eltern?.add(kamera);
        kamera.copy(vorher, false);
        kamera.updateMatrixWorld(true);
        instance.view.camera = kamera;
        controls.target.copy(ziel);
        controls.enabled = controlsAn;
        instance.view.setControls(viewControls);
        o.v.setEdl = setEdlOriginal;
        optionen.enableEDL = edlWunsch;
        optionen.enableInpainting = inpainting;
        optionen.enablePointCloudOcclusion = occlusion;
        instance.mainLoop.automaticCameraPlaneComputation = automatisch;
        renderer.xr.cameraAutoUpdate = xrKameraAuto;
        renderer.xr.enabled = xrAn;
        renderer.xr.setReferenceSpaceType(referenz);
        // Läuft nach threes onSessionEnd (Reihenfolge der end-Handler unten): Pixelverhältnis und Größe aus
        // dem aktuellen Container neu setzen, auch wenn three sie noch nicht gesichert hatte oder das Fenster
        // während der Sitzung seine Größe geändert hat (Instance.js:264 macht es ebenso).
        renderer.setPixelRatio(pixel);
        instance.engine.onWindowResize(instance.domElement.clientWidth, instance.domElement.clientHeight);
        o.pad.pausiere(false);
        if (sonneSpielte) o.sonne?.setzen({ spielt: true });
        sitzung = null;
        beende = null;
        knopf.disabled = false;
        instance.notifyChange(kamera);
      };
      // WebXRManager.js:249 bindet das Desktop-Ziel noch bei isPresenting=true: Shim davor lösen.
      session.addEventListener('end', () => schutz.ende(), { once: true });
      // three registriert seinen end-Handler in setSession synchron vor dem ersten await.
      // Unser Handler läuft danach, damit three zuerst sein Renderziel/Canvas restauriert.
      profil = aktiviereXrProfil(instance);
      profil.aktualisieren();
      bedienung = erstelleXrBedienung({ ...o, session, rig, kamera });
      const bereit = renderer.xr.setSession(session);
      session.addEventListener('end', () => beende?.(), { once: true });
      await bereit;
      if (beendet) return;
      zustand.aktiv = true;
      zustand.frames = 0;
      zustand.renderZielOk = false;
      renderer.setAnimationLoop((zeit, frame) => {
        if (!frame || !zustand.aktiv || !renderer.xr.isPresenting) return;
        const raum = renderer.xr.getReferenceSpace();
        if (!raum) return;
        try {
          schutz.frame();
          profil?.aktualisieren();
          bedienung?.frame(zeit, frame, raum);
          // Das Raum-Menü kann end synchron auslösen (IWER); restaurierte Kamera danach nicht anfassen.
          if (!zustand.aktiv || !renderer.xr.isPresenting || !frame.getViewerPose(raum)) return;
          rig.updateMatrixWorld(true);
          renderer.xr.updateCamera(kamera);
          const xrKamera = renderer.xr.getCamera();
          vereinigeXrAugen(xrKamera);
          xrKamera.matrixWorld.decompose(weltkamera.position, weltkamera.quaternion, weltkamera.scale);
          weltkamera.projectionMatrix.copy(xrKamera.projectionMatrix);
          weltkamera.projectionMatrixInverse.copy(xrKamera.projectionMatrix).invert();
          weltkamera.fov = kamera.fov;
          weltkamera.near = xrKamera.near;
          weltkamera.far = xrKamera.far;
          details.frame(xrKamera);
          // xrSplat übernimmt diese Welt-Union für Spark in dessen festen lokalen Szenenraum.
          if (schleife.frame(zeit)) {
            zustand.frames++;
            zustand.letzteFrameMs = letzteZeit === null ? 0 : zeit - letzteZeit;
            letzteZeit = zeit;
            zustand.renderZielOk = schutz.renderZielOk();
          }
        } catch (e) {
          fehler(e);
          zustand.aktiv = false;
          void ende().catch(fehler);
        }
      });
    } catch (e) {
      if (sitzung) {
        try { await sitzung.end(); } catch { /* Auch bei fehlgeschlagenem Session-Aufbau lokal zurückbauen. */ }
      }
      beende?.();
      sitzung = null;
      o.pad.pausiere(false);
      knopf.disabled = false;
      fehler(e);
    } finally { startend = false; }
  };
  knopf.addEventListener('click', () => { void starten(); });
}
