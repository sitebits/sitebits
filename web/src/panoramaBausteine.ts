import { BufferAttribute, BufferGeometry, LinearFilter, SRGBColorSpace, Texture } from 'three';
import type { LoaderIo } from './panoLoader';
import { faceQuad } from './panoMath';
import type { PinholeImage } from './stations';

/** Bildpose enthält bereits die Weltorientierung; keine zweite Stationsrotation anwenden. */
export function panoramaGeometrie(bild: PinholeImage): BufferGeometry {
  const q = faceQuad(bild);
  const g = new BufferGeometry();
  g.setAttribute('position', new BufferAttribute(new Float32Array(q.corners.flat()), 3));
  g.setAttribute('uv', new BufferAttribute(new Float32Array(q.uvs.flat()), 2));
  g.setIndex([0, 3, 2, 0, 2, 1]);
  return g;
}

export const panoramaTexturIo: LoaderIo<ImageBitmap, Texture> = {
  fetchImage: async (url, signal) => {
    const res = await fetch(url, { signal, priority: 'high' });
    if (!res.ok) {
      void res.body?.cancel().catch(() => undefined);
      throw new Error(`HTTP ${res.status}`);
    }
    return createImageBitmap(await res.blob());
  },
  makeTexture: (bmp) => {
    const t = new Texture(bmp);
    t.colorSpace = SRGBColorSpace; t.flipY = false; t.generateMipmaps = false;
    t.minFilter = LinearFilter; t.magFilter = LinearFilter;
    // three/src/textures/Texture.js:274: Bild-Bitmaps ignorieren flipY; faceQuad liefert v=0 am oberen Rand.
    t.onUpdate = () => bmp.close(); t.needsUpdate = true;
    return t;
  },
  discardImage: (bmp) => bmp.close(),
  disposeTexture: (t) => { t.dispose(); (t.image as ImageBitmap | null)?.close(); },
  bytesOf: (level) => level * level * 4,
};
