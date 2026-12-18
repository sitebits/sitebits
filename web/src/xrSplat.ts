import { PerspectiveCamera, Scene, Vector3, Vector4 } from 'three';
import type { Camera, Object3D } from 'three';
import type { SparkRenderer } from '@sparkjsdev/spark';

/** Subtraktion vor dem Float32-Upload; die Rotations-/Skalenbasis bleibt erhalten. */
export function lokaleSplatKamera(kamera: Camera, ursprung: Vector3): PerspectiveCamera {
  const lokal = new PerspectiveCamera();
  lokal.matrixWorld.copy(kamera.matrixWorld);
  lokal.matrixWorld.setPosition(new Vector3().setFromMatrixPosition(kamera.matrixWorld).sub(ursprung));
  lokal.matrixWorld.decompose(lokal.position, lokal.quaternion, lokal.scale);
  lokal.matrix.copy(lokal.matrixWorld);
  lokal.matrixWorldInverse.copy(lokal.matrixWorld).invert();
  lokal.matrixAutoUpdate = false;
  lokal.projectionMatrix.copy(kamera.projectionMatrix);
  lokal.projectionMatrixInverse.copy(kamera.projectionMatrixInverse);
  if (kamera instanceof PerspectiveCamera) { lokal.near = kamera.near; lokal.far = kamera.far; }
  lokal.fov = 2 * Math.atan(1 / kamera.projectionMatrix.elements[5]!) * 180 / Math.PI;
  return lokal;
}

/** Nur für ?xr=1, über die Lebensdauer der Ebene: keine asynchronen Puffer in wechselnden Bezugssystemen.
 * Spark spark.module.js:10708, :11838, :12433 speichert Weltzentren in Float32, ohne CPU-Modell-View.
 * Der eigene lokale Szenenraum gilt deshalb auch vor/nach der Sitzung; Daten und Weltkamera bleiben gleich.
 */
export function lokalerSplatBezug(spark: SparkRenderer, mesh: Object3D, ursprung: Vector3, melde: (text: string) => void) {
  const szene = new Scene();
  spark.name = 'scanview-xr-splat';
  mesh.position.sub(ursprung);
  szene.add(mesh); szene.updateMatrixWorld(true);
  const original = spark.onBeforeRender;
  const auto = spark.autoUpdate;
  spark.autoUpdate = false;
  // Spark 2.3.0, spark.module.js:12481–12536: derselbe Blick-/Versionsvergleich wie bei
  // autoUpdate. Das öffentliche update() erzwingt dagegen generate() und damit onDirty.
  // Eng begrenzter Zugriff auf die private Methode; bei Bibliothekswechsel erneut prüfen.
  const intern = spark as unknown as {
    updateInternal(o: { scene: Scene; camera: PerspectiveCamera; autoUpdate: boolean }): Promise<void>;
  };
  let beendet = false, laufend = false, letztesBild = -1;
  spark.onBeforeRender = (renderer, _szene, kamera) => {
    const lokal = lokaleSplatKamera(kamera, ursprung);
    // spark.module.js:12415 nimmt sonst die Breite beider Augen zusammen. viewport ist physisch je Auge.
    const viewport = (kamera as PerspectiveCamera).viewport;
    if (!laufend && letztesBild !== renderer.info.render.frame) {
      const auswahl = lokaleSplatKamera(renderer.xr.isPresenting ? renderer.xr.getCamera() : kamera, ursprung);
      if (viewport) spark.renderSize.set(viewport.z, viewport.w);
      else renderer.getDrawingBufferSize(spark.renderSize);
      szene.updateMatrixWorld(true);
      laufend = true;
      // generate() bindet das vorige Renderziel, verliert dabei aber den Augen-Viewport
      // (Spark:11821 / three WebGLRenderer:2775). Der synchrone Teil endet vor driveSorts
      // erstem await. Direkt danach den physischen Viewport restaurieren, bevor gezeichnet
      // wird; setViewport multipliziert selbst mit pixelRatio (three:730).
      const aktiv = renderer.xr.isPresenting ? renderer.getCurrentViewport(new Vector4()) : null;
      try {
        void intern.updateInternal({ scene: szene, camera: auswahl, autoUpdate: true }).catch((e: unknown) => {
          if (!beendet) melde(`Splat-Ansicht fehlgeschlagen: ${String(e)}`);
        }).finally(() => { laufend = false; });
      } finally {
        if (aktiv) renderer.setViewport(aktiv.divideScalar(renderer.getPixelRatio()));
      }
      letztesBild = renderer.info.render.frame;
    }
    original.call(spark, renderer, szene, lokal);
    if (viewport) spark.uniforms.renderSize.value.set(viewport.z, viewport.w);
  };
  return () => {
    beendet = true;
    spark.onBeforeRender = original; spark.autoUpdate = auto;
    mesh.removeFromParent();
  };
}
