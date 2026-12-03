// Farbraum der baseColor-Textur auf dem echten GLTFLoader-Weg (eingebettetes KTX2 über ktx2EingebettetPlugin).
// KTX2Loader setzt colorSpace aus der DFD (transfer sRGB → SRGBColorSpace, linear → LinearSRGBColorSpace); für
// baseColor muss trotzdem immer sRGB gelten, sonst zeigt der Viewer die sRGB-Werte doppelt gammakodiert (zu hell).
import { describe, expect, it } from 'vitest';
import { CompressedTexture, Group, LinearSRGBColorSpace, Mesh, MeshBasicMaterial, RGBA_BPTC_Format, SRGBColorSpace } from 'three';
import type { ColorSpace } from 'three';
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';
import type { KTX2Loader } from 'three/examples/jsm/loaders/KTX2Loader.js';
import { ktx2EingebettetPlugin } from '../src/ktx2Eingebettet';
import { KachelMaterialien } from '../src/kachelMaterial';

/** GLB mit einem Dreieck (POSITION, TEXCOORD_0), unbeleuchtetem Material und eingebetteter KTX2-baseColor. */
function texturGlb(): ArrayBuffer {
  const pos = new Float32Array([0, 0, 0, 1, 0, 0, 0, 1, 0]);
  const uv = new Float32Array([0, 0, 1, 0, 0, 1]);
  const ktx = new Uint8Array(16); // Inhalt egal: KTX2Loader ist im Test ersetzt
  const bin = new Uint8Array(pos.byteLength + uv.byteLength + ktx.byteLength);
  bin.set(new Uint8Array(pos.buffer), 0); bin.set(new Uint8Array(uv.buffer), 36); bin.set(ktx, 60);
  const json = {
    asset: { version: '2.0' },
    extensionsUsed: ['KHR_texture_basisu', 'KHR_materials_unlit'], extensionsRequired: ['KHR_texture_basisu'],
    buffers: [{ byteLength: bin.byteLength }],
    bufferViews: [{ buffer: 0, byteOffset: 0, byteLength: 36 }, { buffer: 0, byteOffset: 36, byteLength: 24 },
      { buffer: 0, byteOffset: 60, byteLength: 16 }],
    accessors: [
      { bufferView: 0, componentType: 5126, count: 3, type: 'VEC3', min: [0, 0, 0], max: [1, 1, 0] },
      { bufferView: 1, componentType: 5126, count: 3, type: 'VEC2' },
    ],
    images: [{ bufferView: 2, mimeType: 'image/ktx2' }],
    textures: [{ extensions: { KHR_texture_basisu: { source: 0 } } }],
    materials: [{ extensions: { KHR_materials_unlit: {} },
      pbrMetallicRoughness: { baseColorTexture: { index: 0 }, metallicFactor: 0 } }],
    meshes: [{ primitives: [{ attributes: { POSITION: 0, TEXCOORD_0: 1 }, material: 0 }] }],
    nodes: [{ mesh: 0 }], scenes: [{ nodes: [0] }], scene: 0,
  };
  const text = new TextEncoder().encode(JSON.stringify(json));
  const jn = Math.ceil(text.length / 4) * 4; const bn = Math.ceil(bin.length / 4) * 4;
  const out = new ArrayBuffer(12 + 8 + jn + 8 + bn); const v = new DataView(out);
  v.setUint32(0, 0x46546c67, true); v.setUint32(4, 2, true); v.setUint32(8, out.byteLength, true);
  v.setUint32(12, jn, true); v.setUint32(16, 0x4e4f534a, true);
  new Uint8Array(out, 20, jn).fill(32); new Uint8Array(out, 20).set(text);
  v.setUint32(20 + jn, bn, true); v.setUint32(24 + jn, 0x004e4942, true);
  new Uint8Array(out, 28 + jn).set(bin);
  return out;
}

/** KTX2Loader-Ersatz: liefert eine Textur mit dem Farbraum, den der echte Loader aus der DFD ableiten würde. */
const ktx2Mit = (dfd: ColorSpace): KTX2Loader => ({
  parse(_puffer: ArrayBuffer, ok: (t: CompressedTexture) => void) {
    const t = new CompressedTexture([{ data: new Uint8Array(4), width: 1, height: 1 }], 1, 1, RGBA_BPTC_Format);
    t.colorSpace = dfd; ok(t);
  },
}) as unknown as KTX2Loader;

async function lade(dfd: ColorSpace): Promise<Mesh> {
  const loader = new GLTFLoader().register(ktx2EingebettetPlugin(ktx2Mit(dfd)));
  const gltf = await loader.parseAsync(texturGlb(), '');
  let mesh: Mesh | undefined;
  gltf.scene.traverse((o) => { if (o instanceof Mesh) mesh = o; });
  return mesh!;
}

describe('Farbraum der baseColor-Textur (KTX2)', () => {
  it.each([['sRGB', SRGBColorSpace], ['linear', LinearSRGBColorSpace]] as const)(
    'DFD %s: GLTFLoader kennzeichnet baseColor als sRGB (unbeleuchtet, eingebettet)', async (_name, dfd) => {
      const mesh = await lade(dfd);
      const m = mesh.material as MeshBasicMaterial;
      expect(m).toBeInstanceOf(MeshBasicMaterial);
      expect(m.map).toBeInstanceOf(CompressedTexture);
      expect(m.map!.colorSpace).toBe(SRGBColorSpace);
    });
  it.each([['sRGB', SRGBColorSpace], ['linear', LinearSRGBColorSpace]] as const)(
    'DFD %s: Kachel-Ersatzmaterial übernimmt dieselbe sRGB-Textur', async (_name, dfd) => {
      const mesh = await lade(dfd);
      const original = (mesh.material as MeshBasicMaterial).map!;
      const szene = new Group(); szene.add(mesh);
      new KachelMaterialien(() => ({ planes: null, opacity: 1 })).uebernehmen(szene);
      const ersatz = mesh.material as MeshBasicMaterial;
      expect(ersatz.map).toBe(original);
      expect(ersatz.map!.colorSpace).toBe(SRGBColorSpace);
      expect(ersatz.vertexColors).toBe(false);
    });
});
