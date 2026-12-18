import { Quaternion, Vector3 } from 'three';
import { FACES } from '../../src/stations';
import type { Station } from '../../src/stations';

export function xrTestStation(id = 'S01'): Station {
  const richtungen = [[1, 0, 0], [-1, 0, 0], [0, 1, 0], [0, -1, 0], [0, 0, 1], [0, 0, -1]];
  return { id, name: `Station ${id}`, pose: { translation: [370000.123456, 5800000.654321, 43.21], rotationQuat: [1, 0, 0, 0] },
    groundZ: 41.6, pointSourceId: null, panoramaIssue: 'none',
    panorama: { kind: 'cube', faceSize: 64, levels: [64], levelFile: '{level}.jpg', faces: FACES.map((name, i) => {
      const q = new Quaternion().setFromUnitVectors(new Vector3(0, 0, -1), new Vector3(...richtungen[i]!));
      return { name, dir: `panos/${id}/${name}`, image: { face: name,
        pose: { translation: [370000.123456, 5800000.654321, 43.21], rotationQuat: [q.w, q.x, q.y, q.z] },
        focalLength: 0.01, pixelWidth: 0.02 / 64, pixelHeight: 0.02 / 64,
        principalPoint: [31.5, 31.5], imageWidth: 64, imageHeight: 64 } };
    }) },
  };
}
