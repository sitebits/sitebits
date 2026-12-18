import { expect, it, vi } from 'vitest';
import { DirectionalLight, Group } from 'three';
import { aktiviereXrProfil } from '../src/xrProfil';
import { wurzelZuerst } from '../src/punktStart';

it.each([false, true])('XR vor Freigabe der Wurzelqualität (späte Wolke=%s)', (spaet) => {
  const wolke = { pointBudget: 800000, subdivisionThreshold: 0.75,
    displayedPointCount: 0, loading: true, visible: true, frozen: false };
  const zeichnen = vi.fn();
  const start = wurzelZuerst(wolke, zeichnen);
  const entities: typeof wolke[] = spaet ? [] : [wolke];
  const instance = { scene: new Group(), renderer: { xr: { getFoveation: () => 1,
    setFoveation: vi.fn(), setFramebufferScaleFactor: vi.fn() }, shadowMap: { enabled: false } },
    getEntities: () => entities };
  expect(wolke.subdivisionThreshold).toBe(Infinity);
  const profil = aktiviereXrProfil(instance as unknown as Parameters<typeof aktiviereXrProfil>[0]);
  profil.aktualisieren();
  if (spaet) { entities.push(wolke); profil.aktualisieren(); }
  expect(start.fertig).toBe(true);
  expect(wolke.subdivisionThreshold).toBe(1.5);
  start.freigeben(); // Späterer Starttimer darf die XR-Qualität nicht überschreiben.
  expect(wolke.subdivisionThreshold).toBe(1.5);
  profil.ende();
  expect(wolke.subdivisionThreshold).toBe(0.75);
  expect(wolke.pointBudget).toBe(800000);
  expect(zeichnen).toHaveBeenCalledOnce();
});

it('begrenzt auch spät geladene Daten und stellt individuelle Laufzeitwerte exakt wieder her', () => {
  const wolke = { pointBudget: 1234567, subdivisionThreshold: 0.75 };
  const kachel = { errorTarget: 3 };
  const scene = new Group();
  const licht = new DirectionalLight(); licht.castShadow = true;
  const spark = Object.assign(new Group(), { lodSplatCount: 1500000 });
  scene.add(licht, spark);
  const xr = { getFoveation: () => 0.25, setFoveation: vi.fn(), setFramebufferScaleFactor: vi.fn() };
  const instance = { scene, renderer: { xr, shadowMap: { enabled: true } }, getEntities: () => [wolke, kachel] };
  const profil = aktiviereXrProfil(instance as unknown as Parameters<typeof aktiviereXrProfil>[0]);
  profil.aktualisieren(); profil.aktualisieren();
  expect(wolke).toEqual({ pointBudget: 500000, subdivisionThreshold: 1.5 });
  expect(kachel.errorTarget).toBe(6);
  expect(licht.castShadow).toBe(false);
  expect(instance.renderer.shadowMap.enabled).toBe(false);
  expect(spark.lodSplatCount).toBe(500000);
  // Desktop-Änderung während PC-VR (Regler, Sonne): in XR begrenzt, danach als neuer Wunsch übernommen.
  wolke.pointBudget = 2000000; spark.lodSplatCount = 3000000; profil.aktualisieren();
  expect(wolke.pointBudget).toBe(500000); expect(spark.lodSplatCount).toBe(500000);
  expect(xr.setFramebufferScaleFactor).toHaveBeenCalledWith(0.8);
  expect(xr.setFoveation).toHaveBeenCalledWith(1);
  const spaet = Object.assign(new Group(), { lodSplatCount: undefined });
  scene.add(spaet); profil.aktualisieren();
  expect(spaet.lodSplatCount).toBe(500000);
  profil.aktualisieren();
  expect(wolke.pointBudget).toBe(500000);
  profil.ende(); profil.ende(); profil.aktualisieren();
  expect(wolke).toEqual({ pointBudget: 2000000, subdivisionThreshold: 0.75 });
  expect(kachel.errorTarget).toBe(3);
  expect(spark.lodSplatCount).toBe(3000000);
  expect(spaet.lodSplatCount).toBeUndefined();
  expect(licht.castShadow).toBe(true);
  expect(instance.renderer.shadowMap.enabled).toBe(true);
  expect(xr.setFoveation).toHaveBeenLastCalledWith(0.25);
  expect(xr.setFramebufferScaleFactor).toHaveBeenLastCalledWith(1);
});

it('übernimmt nur echte Fremdänderungen als Wunsch, nicht die eigene Begrenzung', () => {
  const wolke = { pointBudget: 800000, subdivisionThreshold: 1 };
  const instance = { scene: new Group(), renderer: { xr: { getFoveation: () => undefined, setFoveation: vi.fn(), setFramebufferScaleFactor: vi.fn() }, shadowMap: { enabled: false } }, getEntities: () => [wolke] };
  const profil = aktiviereXrProfil(instance as unknown as Parameters<typeof aktiviereXrProfil>[0]);
  profil.aktualisieren(); profil.aktualisieren(); profil.aktualisieren();
  // Sonne während XR eingeschaltet (sonne.ts:172): bleibt danach an.
  instance.renderer.shadowMap.enabled = true; profil.aktualisieren();
  expect(instance.renderer.shadowMap.enabled).toBe(false);
  profil.ende();
  expect(wolke.pointBudget).toBe(800000);
  expect(instance.renderer.shadowMap.enabled).toBe(true);
});
