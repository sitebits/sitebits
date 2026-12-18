const startsperren = new WeakMap<object, () => void>();

/** Vor dem Speichern der Desktop-Qualität durch XR die temporäre Startsperre lösen. */
export function punktStartFreigeben(wolke: object): void { startsperren.get(wolke)?.(); }

/** Öffentliche PointCloud-Option: zunächst nur die Wurzel, danach unveränderte Endqualität.
 *  Giro3D prüft depth=0 unabhängig vom SSE; Infinity sperrt nur tiefere Ebenen. Das Punktbudget
 *  reduziert lediglich die gezeichnete Dichte und würde keine einzige Netzanfrage sparen. */
export function wurzelZuerst(wolke: {
  subdivisionThreshold: number; readonly displayedPointCount: number; readonly loading: boolean;
  readonly visible: boolean; readonly frozen: boolean;
}, neuZeichnen: () => void) {
  const ziel = wolke.subdivisionThreshold;
  wolke.subdivisionThreshold = Infinity;
  let fertig = false;
  let ladendGesehen = false;
  const freigeben = (): void => {
    if (fertig) return;
    fertig = true;
    startsperren.delete(wolke);
    // Eine zwischenzeitliche Änderung (z. B. XR-Profil) nicht zurücksetzen.
    if (wolke.subdivisionThreshold === Infinity) wolke.subdivisionThreshold = ziel;
    neuZeichnen();
  };
  startsperren.set(wolke, freigeben);
  return {
    nachBild(): void {
      if (fertig || !wolke.visible || wolke.frozen) return;
      ladendGesehen ||= wolke.loading;
      if (wolke.displayedPointCount > 0 || (ladendGesehen && !wolke.loading)) freigeben();
    },
    // Leere/gefilterte Wurzel oder abgewandte Kamera dürfen die Verfeinerung nicht dauerhaft sperren.
    freigeben,
    get fertig() { return fertig; },
  };
}
