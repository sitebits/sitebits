import type Instance from '@giro3d/giro3d/core/Instance.js';
import type { Object3D } from 'three';

/** Erst ein tatsächlich gezeichnetes Modell zählt, keine Bounding-Box, Station oder leere Szene.
 *  onAfterRender läuft nach Frustum-/Materialprüfung; gemeldet wird nach dem ganzen Giro3D-Frame. */
export function beobachteObjektBild(instance: Instance, root: Object3D, melden?: () => void): () => void {
  if (!melden) return () => undefined;
  const original = new Map<Object3D, Object3D['onAfterRender']>();
  let gezeichnet = false;
  const vorBild = (): void => {
    root.traverseVisible((obj) => {
      if (original.has(obj)) return;
      const alt = obj.onAfterRender;
      original.set(obj, alt);
      obj.onAfterRender = function (...args) {
        alt.apply(this, args);
        const geometrie = args[3];
        const material = args[4];
        if (geometrie.index?.count === 0 || args[5]?.count === 0) return;
        if ('instanceCount' in geometrie && Number(geometrie.instanceCount) <= 0) return;
        if (geometrie.getAttribute('position')?.count > 0 && geometrie.drawRange.count > 0 && material.opacity > 0)
          gezeichnet = true;
      };
    });
  };
  const abbauen = (): void => {
    instance.removeEventListener('before-render', vorBild);
    instance.removeEventListener('after-render', nachBild);
    for (const [obj, alt] of original) obj.onAfterRender = alt;
    original.clear();
  };
  const nachBild = (): void => { if (gezeichnet) { abbauen(); melden(); } };
  instance.addEventListener('before-render', vorBild);
  instance.addEventListener('after-render', nachBild);
  return abbauen;
}
