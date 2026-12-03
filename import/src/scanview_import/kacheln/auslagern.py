"""Auslagerung sehr großer binärer PLY-Meshes: begrenzter Speicher, Zwischenstände auf Platte.

Der Kachler halbiert im Speicher nach dem Median der Dreiecksschwerpunkte (stabile Reihenfolge).
Oberhalb der Blockgrenze macht dieser Modul genau dieselben Schnitte, aber in Stücken:

- Vertexpositionen werden einmal in Stücken gelesen, in den Paketrahmen gebracht und als Float64
  in den Arbeitsordner geschrieben; die Flächen bleiben in der Quelldatei (feste Datensätze).
- Ein Knoten ist eine Datei aufsteigender Quellindizes seiner Dreiecke. Den Medianrang findet eine
  Histogrammsuche über die Schwerpunkte, Gleichstände entscheidet dieselbe Reihenfolge wie im
  Speicher: die Schwerpunktkoordinaten der Vorfahrenschnitte (jüngster zuerst), dann die Quellfolge.
- Erreicht ein Knoten die Blockgrenze, wird er als ``Mesh`` geladen, in genau der
  Dreiecksreihenfolge, die der Speicherweg an dieser Stelle hätte. Ab dort arbeitet der
  unveränderte Kachler.

Das Ergebnis ist deshalb bitgleich mit dem Speicherweg (geprüft in den Tests, ohne Lagematrix:
deren Matrixprodukt kann je Stück in der letzten Stelle anders runden; deterministisch bleibt es).
Der anonyme Arbeitsspeicher hängt von Blockgrenze und Stückgröße ab, nicht von der Gesamtgröße.
Dazu kommen abgebildete Dateiseiten der Positionsdatei (sauber, vom Kernel zurückholbar); bei
gemischter Flächenfolge begrenzt ``_sammeln`` sie je Teilblock.
"""

from __future__ import annotations

import math
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from ..mesh_source import (
    Mesh,
    PlyKopf,
    ply_dreiecke,
    ply_farben,
    ply_kopf,
    ply_uv,
    pruefe_float32,
)
from ..point_source import PointSource

STUECK = 1 << 20  # Dreiecke bzw. Vertices je Lesestück
AUSWAHL_GRENZE = 8_000_000  # Kandidaten, die die Mediansuche höchstens gleichzeitig hält
SAMMEL_BLOCK = 1 << 15  # Indizes je Dateiabbildung (begrenzt abgebildete Seiten)
_FAECHER = 1 << 16  # Histogrammfächer je Suchstufe
_STUFEN = 6  # Verfeinerungen, danach zählen nur noch Gleichstände


def ply_auslagerbar(path: Path) -> PlyKopf | None:
    """Kopf eines binären PLY mit festen Dreiecksdatensätzen, sonst ``None``."""
    if path.suffix.lower() != ".ply":
        return None
    kopf = ply_kopf(path)
    return kopf if kopf.feste_dreiecke(path.stat().st_size) is not None else None


@dataclass
class Quelle:
    """Quelldatei plus Arbeitsordner mit den umgerechneten Float64-Positionen."""

    path: Path
    kopf: PlyKopf
    source: PointSource
    arbeit: Path
    record: np.dtype = field(init=False)
    positionen: Path = field(init=False)
    index_dtype: np.dtype = field(init=False)
    protokoll: Callable[..., None] | None = None  # Logzeile je Teilung (phase, Werte)
    float32_zulassen: bool = False  # Wächter wie read_mesh (mesh_source.pruefe_float32)
    _laufend: int = 0

    def __post_init__(self) -> None:
        record = self.kopf.feste_dreiecke(self.path.stat().st_size)
        if record is None:
            raise ValueError("PLY ohne feste Dreiecksdatensätze: Auslagerung nicht möglich")
        self.record = record
        self.positionen = self.arbeit / "positionen.f64"
        self.index_dtype = np.dtype(np.uint32 if self.kopf.face_count < 2**32 else np.int64)

    @property
    def flaechen_offset(self) -> int:
        return self.kopf.offset + self.kopf.vertex_count * self.kopf.vertex_dtype.itemsize

    def vorbereiten(self, rahmen: Callable[[np.ndarray], np.ndarray]) -> np.ndarray:
        """Positionen in den Paketrahmen bringen und ablegen; Hülle aller Vertices zurück.

        Gleiche Schritte wie ``read_mesh`` (Spalten, Einheit/Achse) und ``_rahmen_angleichen``,
        nur je Stück; alle sind punktweise. Prüft wie ``Mesh.validate`` auf endliche Werte."""
        n, dtype = self.kopf.vertex_count, self.kopf.vertex_dtype
        if not n or not self.kopf.face_count:
            raise ValueError("Mesh ohne Dreiecke")
        low, high = np.full(3, np.inf), np.full(3, -np.inf)
        single = dtype["x"].str[1:] == "f4"
        betrag = 0.0
        with self.path.open("rb") as f, self.positionen.open("wb") as out:
            f.seek(self.kopf.offset)
            for start in range(0, n, STUECK):
                records = np.fromfile(f, dtype=dtype, count=min(STUECK, n - start))
                xyz = np.column_stack([records[c] for c in ("x", "y", "z")]).astype(np.float64)
                xyz = self.source.transform(xyz)
                if not np.isfinite(xyz).all():
                    raise ValueError("Mesh mit nicht-endlichen Positionen")
                if single:
                    betrag = max(betrag, float(np.abs(xyz).max()))
                    if not self.float32_zulassen:
                        pruefe_float32(betrag, False)  # bricht beim ersten groben Stück ab
                xyz = rahmen(xyz)
                if not np.isfinite(xyz).all():
                    raise ValueError("Mesh mit nicht-endlichen Positionen")
                for extra in (ply_farben(records), ply_uv(records)):
                    if extra is not None and not np.isfinite(extra).all():
                        raise ValueError("Ungültige Mesh-Attribute")
                np.minimum(low, xyz.min(axis=0), out=low)
                np.maximum(high, xyz.max(axis=0), out=high)
                np.ascontiguousarray(xyz, dtype=np.float64).tofile(out)
        if single and self.float32_zulassen:
            pruefe_float32(betrag, True)  # nur die Warnung, einmal für die ganze Datei
        return np.array([low, high])

    def _sammeln(self, path: Path, dtype: np.dtype, offset: int, count: int,
                 index: np.ndarray) -> np.ndarray:
        """``datei[index]`` über eine Abbildung, die je Teilblock neu entsteht.

        Berührte Dateiseiten zählen bis zum Schließen der Abbildung zum RSS; bei gemischter
        Flächenfolge träfe ein ganzes Stück sonst fast jede Seite der Datei (bei Maximaldaten
        rund 9 GB). Der Kernel blendet je Seitenfehler benachbarte Seiten mit ein (gemessen etwa
        64 KiB), je Teilblock also höchstens ``SAMMEL_BLOCK`` mal 64 KiB, größenunabhängig."""
        flat = index.ravel()
        # Teilfeldtypen (Punkt = drei Float64) liefern ein Feld mit zusätzlicher Achse.
        out = np.empty(flat.shape + dtype.shape, dtype=dtype.base)
        for start in range(0, len(flat), SAMMEL_BLOCK):
            datei = np.memmap(path, dtype=dtype, mode="r", offset=offset, shape=(count,))
            out[start:start + SAMMEL_BLOCK] = datei[flat[start:start + SAMMEL_BLOCK]]
            del datei
        return out.reshape(index.shape + dtype.shape)

    def _positionen(self, index: np.ndarray) -> np.ndarray:
        punkt = np.dtype((np.float64, (3,)))
        return self._sammeln(self.positionen, punkt, 0, self.kopf.vertex_count, index)

    def stuecke(
        self, ids: Path | None, anzahl: int
    ) -> Iterator[tuple[np.ndarray, np.ndarray, np.ndarray]]:
        """(Quellindizes, Flächen, Eckpositionen) eines Knotens in aufsteigender Quellfolge."""
        for start in range(0, anzahl, STUECK):
            count = min(STUECK, anzahl - start)
            if ids is None:
                src = np.arange(start, start + count, dtype=np.int64)
                record = np.fromfile(self.path, dtype=self.record, count=count,
                                     offset=self.flaechen_offset + start * self.record.itemsize)
            else:
                src = np.fromfile(ids, dtype=self.index_dtype, count=count,
                                  offset=start * self.index_dtype.itemsize).astype(np.int64)
                record = self._sammeln(self.path, self.record, self.flaechen_offset,
                                       self.kopf.face_count, src)
            faces = ply_dreiecke(record, self.kopf.vertex_count).astype(np.int64)
            yield src, faces, self._positionen(faces)

    def neue_datei(self) -> Path:
        self._laufend += 1
        return self.arbeit / f"knoten-{self._laufend:06d}.idx"

    def mesh(self, faces: np.ndarray) -> Mesh:
        """``compact`` der ganzen Quelle auf diese Flächen (in genau dieser Reihenfolge)."""
        used, inverse = np.unique(faces, return_inverse=True)
        positions = self._positionen(used)
        records = self._sammeln(self.path, self.kopf.vertex_dtype, self.kopf.offset,
                                self.kopf.vertex_count, used)
        return Mesh(
            positions, inverse.reshape(-1, 3).astype(np.uint32), ply_uv(records),
            ply_farben(records), np.zeros(len(faces), dtype=np.int32), [None], self.source,
        )


def _reihenfolge(centers: np.ndarray, achsen: tuple[int, ...]) -> np.ndarray:
    """Reihenfolge des Speicherwegs: stabile Sortierungen nach jedem Vorfahrenschnitt.

    Eingang in aufsteigender Quellfolge; der zuletzt angewandte Schnitt ist der wichtigste."""
    order = np.arange(len(centers))
    for axis in achsen:
        order = order[np.argsort(centers[order, axis], kind="stable")]
    return order


@dataclass(frozen=True)
class _Schwelle:
    center: np.ndarray
    src: int


def _links(
    centers: np.ndarray, src: np.ndarray, achsen: tuple[int, ...], t: _Schwelle
) -> np.ndarray:
    """Dreiecke bis einschließlich Schwelle in der Reihenfolge des Speicherwegs."""
    axis = achsen[-1]
    keys = centers[:, axis]
    left = keys < t.center[axis]
    tie = np.flatnonzero(keys == t.center[axis])
    if len(tie):
        decided = np.zeros(len(tie), dtype=bool)
        result = np.zeros(len(tie), dtype=bool)
        for vorfahr in reversed(achsen[:-1]):
            k = centers[tie, vorfahr]
            less = (k < t.center[vorfahr]) & ~decided
            result |= less
            decided |= less | (k > t.center[vorfahr])
        result |= ~decided & (src[tie] <= t.src)
        left[tie] = result
    return np.asarray(left, dtype=bool)


@dataclass
class Knoten:
    """Dreiecksmenge oberhalb der Blockgrenze; nur Kennzahlen im Speicher."""

    quelle: Quelle
    ids: Path | None  # None: alle Dreiecke der Quelle
    anzahl: int
    low: np.ndarray
    high: np.ndarray
    cmin: np.ndarray
    cmax: np.ndarray
    achsen: tuple[int, ...] = ()

    @classmethod
    def wurzel(cls, quelle: Quelle, huelle: np.ndarray) -> Knoten:
        """Wurzel: Hülle aller Vertices (wie der Speicherweg), Flächen dabei vollständig geprüft."""
        cmin, cmax = np.full(3, np.inf), np.full(3, -np.inf)
        for _, _, corners in quelle.stuecke(None, quelle.kopf.face_count):
            centers = corners.mean(axis=1)
            np.minimum(cmin, centers.min(axis=0), out=cmin)
            np.maximum(cmax, centers.max(axis=0), out=cmax)
        return cls(quelle, None, quelle.kopf.face_count, huelle[0], huelle[1], cmin, cmax)

    def _stuecke(self) -> Iterator[tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]]:
        for src, faces, corners in self.quelle.stuecke(self.ids, self.anzahl):
            yield src, faces, corners, corners.mean(axis=1)

    def _kandidaten(
        self, filter_: Callable[[np.ndarray], np.ndarray]
    ) -> tuple[np.ndarray, np.ndarray]:
        centers, src = [], []
        for s, _, _, c in self._stuecke():
            keep = filter_(c)
            centers.append(c[keep])
            src.append(s[keep])
        return np.concatenate(centers), np.concatenate(src)

    def _schwelle(self, axis: int, rang: int) -> _Schwelle:
        """Element vom Rang ``rang`` (Speicherweg-Reihenfolge) per Histogrammsuche."""
        stufen: list[tuple[float, float, int]] = []
        lo, hi = float(self.cmin[axis]), float(self.cmax[axis])
        count = self.anzahl

        def passt(c: np.ndarray) -> np.ndarray:
            keep = np.ones(len(c), dtype=bool)
            for s_lo, s_scale, s_bin in stufen:
                keep &= _fach(c[:, axis], s_lo, s_scale) == s_bin
            return keep

        for _ in range(_STUFEN):
            scale = _FAECHER / (hi - lo) if hi > lo else math.inf
            if count <= AUSWAHL_GRENZE or not math.isfinite(scale):
                break
            hist = np.zeros(_FAECHER, dtype=np.int64)
            for _, _, _, c in self._stuecke():
                keep = passt(c)
                hist += np.bincount(_fach(c[keep, axis], lo, scale), minlength=_FAECHER)
            cumulative = np.cumsum(hist)
            fach = int(np.searchsorted(cumulative, rang, side="right"))
            rang -= int(cumulative[fach - 1]) if fach else 0
            count = int(hist[fach])
            stufen.append((lo, scale, fach))
            lo, hi = lo + fach / scale, lo + (fach + 1) / scale
        if count > AUSWAHL_GRENZE:
            raise ValueError(
                f"Mediansuche: {count} Dreiecke mit gleichem Schwerpunkt entlang der Schnittachse "
                f"(Grenze {AUSWAHL_GRENZE})"
            )
        centers, src = self._kandidaten(passt)
        pick = _reihenfolge(centers, (*self.achsen, axis))[rang]
        return _Schwelle(centers[pick].copy(), int(src[pick]))

    def teilen(self, blockgrenze: int) -> Iterator[Knoten | Mesh]:
        """Beide Hälften wie ``np.array_split(order, 2)``; Kinder bis zur Blockgrenze als Mesh."""
        start = time.monotonic()
        axis = int(np.argmax(self.cmax - self.cmin))
        achsen = (*self.achsen, axis)
        links_anzahl = self.anzahl - self.anzahl // 2
        schwelle = self._schwelle(axis, links_anzahl - 1)
        kinder = [_Sammler(self.quelle.neue_datei()) for _ in range(2)]
        for src, _, corners, centers in self._stuecke():
            left = _links(centers, src, achsen, schwelle)
            kinder[0].anfuegen(src[left], corners[left], centers[left], self.quelle.index_dtype)
            kinder[1].anfuegen(src[~left], corners[~left], centers[~left], self.quelle.index_dtype)
        if kinder[0].anzahl != links_anzahl:
            raise RuntimeError("Auslagerung: Mediansuche verfehlt den Rang")
        if self.ids is not None:
            self.ids.unlink()
        if self.quelle.protokoll is not None:
            self.quelle.protokoll("teilen", triangles=self.anzahl, tiefe=len(self.achsen),
                                  teilenSekunden=time.monotonic() - start)
        for sammler in kinder:
            kind = Knoten(self.quelle, sammler.datei, sammler.anzahl, sammler.low, sammler.high,
                          sammler.cmin, sammler.cmax, achsen)
            yield kind.laden() if kind.anzahl <= blockgrenze else kind

    def laden(self) -> Mesh:
        """Block in der Dreiecksreihenfolge des Speicherwegs als ``Mesh``."""
        teile = list(self.quelle.stuecke(self.ids, self.anzahl))
        faces = np.concatenate([t[1] for t in teile])
        centers = np.concatenate([t[2] for t in teile]).mean(axis=1)
        del teile
        if self.ids is not None:
            self.ids.unlink()
        return self.quelle.mesh(faces[_reihenfolge(centers, self.achsen)])


def _fach(keys: np.ndarray, lo: float, scale: float) -> np.ndarray:
    """Monotone Fachnummer (gleiche Schlüssel, gleiches Fach)."""
    return np.clip(np.floor((keys - lo) * scale), 0, _FAECHER - 1).astype(np.int64)


@dataclass
class _Sammler:
    datei: Path
    anzahl: int = 0
    low: np.ndarray = field(default_factory=lambda: np.full(3, np.inf))
    high: np.ndarray = field(default_factory=lambda: np.full(3, -np.inf))
    cmin: np.ndarray = field(default_factory=lambda: np.full(3, np.inf))
    cmax: np.ndarray = field(default_factory=lambda: np.full(3, -np.inf))

    def anfuegen(self, src: np.ndarray, corners: np.ndarray, centers: np.ndarray,
                 dtype: np.dtype) -> None:
        with self.datei.open("ab") as f:
            src.astype(dtype).tofile(f)
        if not len(src):
            return
        self.anzahl += len(src)
        np.minimum(self.low, corners.reshape(-1, 3).min(axis=0), out=self.low)
        np.maximum(self.high, corners.reshape(-1, 3).max(axis=0), out=self.high)
        np.minimum(self.cmin, centers.min(axis=0), out=self.cmin)
        np.maximum(self.cmax, centers.max(axis=0), out=self.cmax)
