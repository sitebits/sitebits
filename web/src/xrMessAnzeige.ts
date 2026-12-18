import { BufferGeometry, CanvasTexture, Float32BufferAttribute, Group, Line, LineBasicMaterial, Mesh, MeshBasicMaterial, PlaneGeometry, Quaternion, Vector3 } from 'three';

/** Canvas statt CSS2D; Textur nur bei Textänderung, Linien nur bei Punktänderung. */
export function erstelleXrMessAnzeige() {
  const gruppe = new Group(); gruppe.name = 'scanview-xr-messanzeige';
  const canvas = document.createElement('canvas'); canvas.width = 1536; canvas.height = 256;
  const ctx = canvas.getContext('2d');
  if (!ctx) throw new Error('VR-Messung benötigt Canvas-Text');
  const textur = new CanvasTexture(canvas);
  const schild = new Mesh(new PlaneGeometry(0.7, 0.12), new MeshBasicMaterial({ map: textur, depthTest: false, depthWrite: false }));
  schild.name = 'scanview-xr-messwert'; schild.renderOrder = 10000;
  const linie = new Line(new BufferGeometry(), new LineBasicMaterial({ color: 0xffdd66 }));
  gruppe.add(schild, linie);
  let letzterText = '', letztePunkte = '', beendet = false;
  return {
    gruppe,
    aktualisieren(text: string, punkte: readonly Vector3[]): void {
      if (beendet) return;
      gruppe.visible = text !== '';
      if (text !== letzterText) {
        letzterText = text; schild.userData.text = text;
        ctx.clearRect(0, 0, canvas.width, canvas.height);
        ctx.fillStyle = '#14253a'; ctx.fillRect(0, 0, canvas.width, canvas.height);
        ctx.fillStyle = '#ffffff'; ctx.font = '52px sans-serif'; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
        ctx.fillText(text, 768, 128, 1480); textur.needsUpdate = true;
      }
      const signatur = JSON.stringify(punkte);
      if (signatur !== letztePunkte) {
        letztePunkte = signatur;
        const origin = punkte[0] ?? new Vector3(); linie.position.copy(origin);
        linie.geometry.dispose(); linie.geometry = new BufferGeometry();
        linie.geometry.setAttribute('position', new Float32BufferAttribute(punkte.flatMap(p => p.clone().sub(origin).toArray()), 3));
        linie.visible = punkte.length > 1;
      }
    },
    positionieren(kopf: Vector3, orientierung: Quaternion, rig: Group): void {
      schild.position.copy(kopf).add(new Vector3(0.15, -0.3, -0.8).applyQuaternion(orientierung)).applyMatrix4(rig.matrixWorld);
      schild.scale.copy(rig.scale); schild.up.set(0, 0, 1);
      schild.lookAt(kopf.clone().applyMatrix4(rig.matrixWorld));
    },
    ende(): void {
      if (beendet) return; beendet = true;
      gruppe.removeFromParent(); textur.dispose(); schild.geometry.dispose(); schild.material.dispose();
      linie.geometry.dispose(); linie.material.dispose();
    },
  };
}
