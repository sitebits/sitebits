import { DoubleSide, Group, Mesh, MeshBasicMaterial, Vector3 } from 'three';
import type { Object3D, Texture } from 'three';
import { GRENZEN } from './geraet';
import { PanoLoader } from './panoLoader';
import type { LoaderIo } from './panoLoader';
import { panoramaGeometrie, panoramaTexturIo } from './panoramaBausteine';
import { panoRadius } from './panoMath';
import { levelUrl } from './stations';
import type { Station } from './stations';

/** Ungemessene Startgrenze: sechs 1024²-Seiten ≈ 24 MiB ohne Mipmaps, vorhandenes Budget gilt zusätzlich. */
export const XR_PANORAMA_STUFE = 1024;

export function erstelleXrPanorama(szene: Object3D, basis: string, melde: (text: string) => void,
  io: LoaderIo<ImageBitmap, Texture> = panoramaTexturIo) {
  const gruppe = new Group(); gruppe.name = 'scanview-xr-panorama';
  const meshes: Mesh<ReturnType<typeof panoramaGeometrie>, MeshBasicMaterial>[] = [];
  let station: Station | null = null, beendet = false;
  const loader = new PanoLoader(io, GRENZEN.panoBytes, (e) => {
    if (beendet || !station?.panorama) return;
    if (e.type === 'failed') melde(`Panorama: ${e.face} nicht ladbar (${e.reason})`);
    for (const mesh of meshes) {
      const f = station.panorama.faces.find((f) => f.name === mesh.name)!;
      mesh.material.map = loader.best(station.id, f.name, station.panorama.levels)?.texture ?? null;
      mesh.material.visible = mesh.material.map !== null; mesh.material.needsUpdate = true;
    }
  });
  const verlassen = (): void => {
    station = null; loader.setStation(null);
    for (const mesh of meshes) { mesh.removeFromParent(); mesh.geometry.dispose(); mesh.material.map = null; mesh.material.dispose(); }
    meshes.length = 0; gruppe.removeFromParent();
  };
  return {
    get station() { return station?.id ?? null; },
    get texturBytes() { return loader.usedBytes; },
    oeffnen(s: Station): void {
      verlassen();
      if (beendet || !s.panorama) return;
      station = s; loader.setStation(s.id);
      for (const f of s.panorama.faces) {
        const material = new MeshBasicMaterial({ transparent: true, opacity: 1, depthTest: false, depthWrite: false,
          side: DoubleSide, toneMapped: false, visible: false });
        const mesh = new Mesh(panoramaGeometrie(f.image), material);
        mesh.name = f.name; mesh.frustumCulled = false; mesh.renderOrder = 500;
        // WebGLRenderer.js:2005–2007 berechnet modelViewMatrix nach onBeforeRender.
        // Pro Auge um dessen Zentrum: dasselbe Mono-Bild ohne künstliche Würfeltiefe/Parallaxe.
        mesh.onBeforeRender = (_r, _s, auge) => {
          mesh.matrixWorld.copy(gruppe.matrixWorld).multiply(mesh.matrix);
          mesh.matrixWorld.setPosition(new Vector3().setFromMatrixPosition(auge.matrixWorld));
        };
        gruppe.add(mesh); meshes.push(mesh);
      }
      szene.add(gruppe);
      const stufe = s.panorama.levels.filter((l) => l <= XR_PANORAMA_STUFE).at(-1) ?? s.panorama.levels[0]!;
      loader.want(s.panorama.faces.map((f) => ({ station: s.id, face: f.name, level: stufe,
        url: levelUrl(basis, s.panorama!, f, stufe) })));
    },
    frame(kopf: Vector3, nah: number, fern: number): void {
      if (!station) return;
      gruppe.position.copy(kopf);
      for (const mesh of meshes) mesh.scale.setScalar(panoRadius(nah, fern));
      gruppe.updateMatrixWorld(true);
    },
    verlassen,
    ende(): void { if (beendet) return; beendet = true; verlassen(); loader.reset(); },
  };
}
