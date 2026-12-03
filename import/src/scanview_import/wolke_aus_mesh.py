"""Punktwolke aus einem Mesh (``wolke-aus-mesh``): neues Schema-2-Paket mit lokalem Rahmen.

Zwei Wege: die Vertices übernehmen (``--nur-vertices``) oder die Oberfläche flächengleich abtasten
(``--dichte`` Punkte je m², baryzentrisch, Farben aus den Vertexfarben interpoliert, fester Seed).
Die Punkte gehen blockweise als LAZ 1.4 (Skala 0,001 m, Offset = gerundeter Mittelpunkt der
Vertex-Bounds, Koordinaten in Float64) in den vorhandenen Weg ``convert_points`` → COPC.

Speicher: Binäres PLY wird nie ganz geladen. Vertices und Faces liegen als Memory-Map, gelesen
wird je Block (``VERTEX_BLOCK`` Vertices, ``FLAECHEN_BLOCK`` Faces, ``BLOCK`` Punkte), danach gibt
``madvise(MADV_DONTNEED)`` die gelesenen Seiten wieder frei. Der Spitzen-RAM hängt damit von den
Blockgrößen ab, nicht von der Dateigröße. ASCII-PLY, OBJ, GLB und STL liest weiter ``read_mesh``
ganz in den Speicher (diese Formate haben keine festen Datensatzlängen).

Float32-Positionen mit großen Beträgen (ab 16 384 m) lehnt der Import ab wie bei ``add``
(``mesh_source.pruefe_float32``), auch im Streaming-Weg; ``--float32-zulassen`` gibt sie mit
Warnung frei und vermerkt das in ``derivedFrom.float32Zulassen``.

Die Wolke ist abgeleitet, nicht gemessen: ``provenance.interpolated`` ist wahr, der Maßstab
unbelegt, ``provenance.derivedFrom`` nennt die Quelle (SHA-256). Wird später dasselbe Mesh per
``add`` ergänzt, kennzeichnet ``add_mesh`` den frameCheck als Selbstbezug (``selfReference``):
Mesh gegen seine eigene Abtastung belegt keine Deckung.
"""

from __future__ import annotations

import contextlib
import json
import math
import mmap
import shutil
import tempfile
from collections.abc import Iterator
from pathlib import Path
from types import TracebackType
from typing import Any, Protocol, cast

import laspy
import numpy as np

from .geometry import compute_origin
from .mesh_source import (
    Mesh,
    PlyKopf,
    float32_quelle,
    ply_kopf,
    pruefe_float32,
    read_mesh,
    resolve_mesh_source,
)
from .pdal_runner import SCALE
from .point_source import PointSource

METHODE_VERTICES = "vertices"
METHODE_FLAECHE = "flaeche-baryzentrisch"
#: Plausibilitätsgrenze gegen Tippfehler bei --dichte (5 Mrd. Punkte ≈ 50 GB LAZ, Stunden PDAL).
#: Den Speicher begrenzt sie nicht mehr: geschrieben wird blockweise.
MAX_PUNKTE = 5_000_000_000
#: Blockgrößen. Die Abtastung hängt von FLAECHEN_BLOCK und BLOCK ab (Zufallszüge je Block):
#: gleiche Quelle, Dichte, Seed und Blockgrößen ergeben dieselben Punkte.
BLOCK = 1_000_000
FLAECHEN_BLOCK = 1_000_000
VERTEX_BLOCK = 2_000_000


class KonvertierungsFehler(RuntimeError):
    """Fehler nach dem Anlegen des Ziels (LAZ, PDAL, Draufsicht); das Ziel ist aufgeräumt."""


class _Quelle(Protocol):
    farbig: bool
    doppelte_entfernt: bool

    def vertex_bloecke(self) -> Iterator[tuple[np.ndarray, np.ndarray | None]]: ...
    def face_bloecke(self) -> Iterator[np.ndarray]: ...
    def ecken(self, faces: np.ndarray) -> np.ndarray: ...
    def farben(self, faces: np.ndarray) -> np.ndarray: ...
    def entlasten(self) -> None: ...


def _farben_pruefen(farben: np.ndarray) -> None:
    if not np.isfinite(farben).all() or farben.min(initial=0) < 0 or farben.max(initial=0) > 1:
        raise ValueError(
            "Vertexfarben als Gleitkomma müssen in [0, 1] liegen (0 bis 255 als float wird nicht "
            "geraten; Mesh mit uchar-Farben oder auf 0 bis 1 skaliert exportieren)"
        )


class _MeshQuelle:
    """Ganz geladenes Mesh (``read_mesh``); Vertices ohne exakt doppelte Positionen."""

    doppelte_entfernt = True

    def __init__(self, mesh: Mesh) -> None:
        self.pos = np.asarray(mesh.positions, dtype=np.float64)
        self.tris = np.asarray(mesh.triangles, dtype=np.int64)
        # Einmal umwandeln, nicht je Block (Farben als float32 in [0, 1] wie aus read_mesh).
        self.rgb = None if mesh.colors is None else np.asarray(mesh.colors, dtype=np.float32)
        if self.rgb is not None:
            _farben_pruefen(self.rgb)
        self.farbig = self.rgb is not None
        _, erste = np.unique(self.pos, axis=0, return_index=True)
        self.auswahl = np.sort(erste)

    def vertex_bloecke(self) -> Iterator[tuple[np.ndarray, np.ndarray | None]]:
        for lo in range(0, len(self.auswahl), VERTEX_BLOCK):
            idx = self.auswahl[lo : lo + VERTEX_BLOCK]
            yield self.pos[idx], None if self.rgb is None else self.rgb[idx]

    def face_bloecke(self) -> Iterator[np.ndarray]:
        for lo in range(0, len(self.tris), FLAECHEN_BLOCK):
            yield self.tris[lo : lo + FLAECHEN_BLOCK]

    def ecken(self, faces: np.ndarray) -> np.ndarray:
        return np.asarray(self.pos[faces])

    def farben(self, faces: np.ndarray) -> np.ndarray:
        assert self.rgb is not None
        return np.asarray(self.rgb[faces])

    def entlasten(self) -> None:
        return None


class _PlyQuelle:
    """Binäres Mesh-PLY als Memory-Map: Vertices und Faces werden nur blockweise berührt."""

    doppelte_entfernt = False

    def __init__(self, source: PointSource, kopf: PlyKopf) -> None:
        self.source = source
        self.nv, self.nf = kopf.vertex_count, kopf.face_count
        vdt, fdt = kopf.vertex_dtype, kopf.face_dtype()
        names = vdt.names or ()
        if not {"x", "y", "z"} <= set(names):
            raise ValueError("PLY: Vertices ohne x, y, z")
        self.farbig = {"red", "green", "blue"} <= set(names)
        self.ganzzahlig = self.farbig and all(vdt[c].kind in "ui" for c in ("red", "green", "blue"))
        if self.ganzzahlig and any(vdt[c].kind != "u" for c in ("red", "green", "blue")):
            raise ValueError("PLY: ganzzahlige Vertexfarben müssen vorzeichenlos sein")
        erwartet = kopf.offset + self.nv * vdt.itemsize + self.nf * fdt.itemsize
        groesse = source.path.stat().st_size
        if groesse < erwartet:
            raise ValueError("PLY: Daten unvollständig (Datei kürzer als ihr Kopf angibt)")
        if groesse > erwartet:
            raise ValueError("PLY: Daten nach dem letzten Face (Kopf und Datei passen nicht)")
        if not self.nv or not self.nf:
            raise ValueError("Mesh ohne Dreiecke")
        self._datei = source.path.open("rb")
        self._mm = mmap.mmap(self._datei.fileno(), 0, access=mmap.ACCESS_READ)
        self.v = np.frombuffer(self._mm, dtype=vdt, count=self.nv, offset=kopf.offset)
        self.f = np.frombuffer(
            self._mm, dtype=fdt, count=self.nf, offset=kopf.offset + self.nv * vdt.itemsize
        )

    def close(self) -> None:
        # Erst die Sichten lösen, sonst lässt sich die Map nicht schließen (BufferError).
        del self.v, self.f
        # Nach einer Ausnahme halten Traceback-Rahmen noch Blocksichten; dann schließt die
        # Speicherbereinigung die Map, sobald die letzte Sicht weg ist.
        with contextlib.suppress(BufferError):
            self._mm.close()
        self._datei.close()

    def _xyz(self, rec: np.ndarray) -> np.ndarray:
        flach = rec.reshape(-1)
        xyz = np.column_stack([flach[c] for c in ("x", "y", "z")]).astype(np.float64)
        return self.source.transform(xyz).reshape((*rec.shape, 3))

    def _rgb(self, rec: np.ndarray) -> np.ndarray:
        flach = rec.reshape(-1)
        rgb = np.column_stack([flach[c] for c in ("red", "green", "blue")])
        if rgb.dtype.kind == "u":
            rgb = rgb / np.iinfo(rgb.dtype).max  # wie read_mesh: erst float64, dann float32
        return rgb.astype(np.float32).reshape((*rec.shape, 3))

    def vertex_bloecke(self) -> Iterator[tuple[np.ndarray, np.ndarray | None]]:
        for lo in range(0, self.nv, VERTEX_BLOCK):
            rec = self.v[lo : lo + VERTEX_BLOCK]
            rgb = self._rgb(rec) if self.farbig else None
            if rgb is not None and not self.ganzzahlig:
                _farben_pruefen(rgb)
            yield self._xyz(rec), rgb
            self.entlasten()

    def face_bloecke(self) -> Iterator[np.ndarray]:
        for lo in range(0, self.nf, FLAECHEN_BLOCK):
            rec = self.f[lo : lo + FLAECHEN_BLOCK]
            if np.any(rec["n"] != 3):
                raise ValueError("PLY: nur triangulierte Flächen unterstützt")
            idx = rec["v"].astype(np.int64)
            if idx.min() < 0 or idx.max() >= self.nv:
                raise ValueError("Mesh-Index außerhalb des Vertexpuffers")
            yield idx

    def ecken(self, faces: np.ndarray) -> np.ndarray:
        return self._xyz(self.v[faces])

    def farben(self, faces: np.ndarray) -> np.ndarray:
        return self._rgb(self.v[faces])

    def entlasten(self) -> None:
        # Gelesene Seiten aus dem Prozess lösen (sie bleiben im Seitencache des Systems). Je Block,
        # nicht feiner: Faces springen in echten Meshes durch den ganzen Vertexpuffer, ein Block
        # berührt dann bis zu dessen ganze Größe an Dateiseiten (sauber, vom Kern jederzeit
        # zurückholbar). Freigabe je Teilblock kostete gemessen das 2,6-Fache an Zeit.
        self._mm.madvise(mmap.MADV_DONTNEED)


@contextlib.contextmanager
def _oeffnen(source: PointSource, float32_zulassen: bool = False) -> Iterator[_Quelle]:
    if source.format == "ply":
        kopf = ply_kopf(source.path)
        if kopf.encoding != "ascii":
            q = _PlyQuelle(source, kopf)
            try:
                yield q
            finally:
                q.close()
            return
    # read_mesh prüft Float32-Positionen selbst (Abbruch oder Warnung).
    mesh = read_mesh(source.path, None, source.unit, source.up, float32_zulassen=float32_zulassen)
    yield _MeshQuelle(mesh)


def _grenzen(q: _Quelle) -> tuple[list[float], list[float], int]:
    """Vertex-Bounds (für den LAS-Offset) und Vertexzahl; prüft Endlichkeit und Farbbereich."""
    lo, hi = np.full(3, np.inf), np.full(3, -np.inf)
    n = 0
    for xyz, _ in q.vertex_bloecke():
        if not np.isfinite(xyz).all():
            raise ValueError("Mesh mit nicht-endlichen Positionen")
        lo, hi = np.minimum(lo, xyz.min(axis=0)), np.maximum(hi, xyz.max(axis=0))
        n += len(xyz)
    return lo.tolist(), hi.tolist(), n


def _flaechen(ecken: np.ndarray) -> np.ndarray:
    a, b, c = ecken[:, 0], ecken[:, 1], ecken[:, 2]
    return np.asarray(0.5 * np.linalg.norm(np.cross(b - a, c - a), axis=1))


def _flaechen_summen(q: _Quelle) -> np.ndarray:
    """Fläche je Face-Block (prüft dabei alle Faces)."""
    summen = []
    for faces in q.face_bloecke():
        summen.append(float(_flaechen(q.ecken(faces)).sum()))
        q.entlasten()
    return np.asarray(summen, dtype=np.float64)


def _faces_pruefen(q: _Quelle) -> None:
    for _ in q.face_bloecke():
        q.entlasten()


def _anzahl(total: float, dichte: float) -> int:
    if not math.isfinite(dichte) or dichte <= 0:
        raise ValueError("--dichte muss eine positive, endliche Zahl (Punkte je m²) sein")
    if not total > 0:
        raise ValueError("Mesh ohne Fläche (alle Dreiecke entartet)")
    n = round(total * dichte)
    if n < 1:
        raise ValueError(f"Dichte ergibt keinen Punkt (Fläche {total:.4g} m²)")
    if n > MAX_PUNKTE:
        raise ValueError(
            f"Dichte ergibt {n} Punkte (Fläche {total:.4g} m²), höchstens {MAX_PUNKTE} — "
            "Dichte senken"
        )
    return n


def _abtasten(
    q: _Quelle, summen: np.ndarray, n: int, seed: int
) -> Iterator[tuple[np.ndarray, np.ndarray | None]]:
    """Flächengleiche Abtastung in Blöcken, exakt dieselbe Verteilung wie eine globale Auswahl.

    Punkte je Face-Block multinomial nach Blockfläche, im Block Dreieckswahl nach Fläche und Lage
    nach Osada et al. (``b0 = 1 - √r1``, ``b1 = √r1 (1 - r2)``, ``b2 = √r1 r2``). Bei einem
    einzigen Block und höchstens ``BLOCK`` Punkten sind es dieselben Züge wie
    ``SourceMesh.sample_surface``.
    """
    rng = np.random.default_rng(seed)
    anteile = rng.multinomial(n, summen / summen.sum()) if len(summen) > 1 else np.array([n])
    for faces, k in zip(q.face_bloecke(), anteile.tolist(), strict=True):
        if k == 0:
            continue
        ecken = q.ecken(faces)
        flaechen = _flaechen(ecken)
        p = flaechen / flaechen.sum()
        for lo in range(0, k, BLOCK):
            m = min(BLOCK, k - lo)
            tri = rng.choice(len(flaechen), size=m, p=p)
            r1 = rng.random(m)
            r2 = rng.random(m)
            s = np.sqrt(r1)
            bary = np.column_stack([1.0 - s, s * (1.0 - r2), s * r2])
            punkte = np.einsum("ij,ijk->ik", bary, ecken[tri])
            farben = (
                np.einsum("ij,ijk->ik", bary, q.farben(faces[tri])) if q.farbig else None
            )
            yield punkte, farben
        q.entlasten()


class _LasSchreiber:
    """LAS/LAZ 1.4 blockweise (Endung entscheidet), Skala 0,001 m, Offset = gerundete Mitte.

    Mit Farbe PF7, sonst PF6. Koordinaten gehen als Float64 hinein: Float32 hätte bei UTM-Größen
    (5,8·10⁶) nur 0,5 m Auflösung. Ohne Vertexfarben bleibt die Wolke farblos (PF6), statt
    schwarze Farbe als ``rgb`` auszuweisen.
    """

    def __init__(self, path: Path, lo: list[float], hi: list[float], farbig: bool) -> None:
        self.header = laspy.LasHeader(point_format=7 if farbig else 6, version="1.4")
        self.header.scales = np.array([SCALE] * 3)
        self.header.offsets = np.array(list(compute_origin(lo, hi)), dtype=np.float64)
        self.farbig = farbig
        self.anzahl = 0
        self._w = laspy.open(path, mode="w", header=self.header)

    def __enter__(self) -> _LasSchreiber:
        return self

    def __exit__(
        self, typ: type[BaseException] | None, exc: BaseException | None, tb: TracebackType | None
    ) -> None:
        self._w.close()

    def schreibe(self, punkte: np.ndarray, farben: np.ndarray | None) -> None:
        punkte = np.asarray(punkte, dtype=np.float64)
        if punkte.ndim != 2 or punkte.shape[1] != 3:
            raise ValueError("Punkte müssen (n, 3) sein")
        if not np.isfinite(punkte).all():
            raise ValueError("Nicht-endliche Punktkoordinaten")
        if (farben is None) == self.farbig:
            raise ValueError("Farben passen nicht zum Punktformat")
        rec = laspy.ScaleAwarePointRecord.zeros(len(punkte), header=self.header)
        rec.x, rec.y, rec.z = punkte[:, 0], punkte[:, 1], punkte[:, 2]
        # LAS 1.4 PF6 bis 10: Echo 0 von 0 ist ungültig; jeder Punkt ist das einzige Echo (1 von 1).
        rec.return_number[:] = 1
        rec.number_of_returns[:] = 1
        if farben is not None:
            rgb = np.rint(np.clip(np.asarray(farben, dtype=np.float64), 0, 1) * 65535)
            rec.red, rec.green, rec.blue = (rgb[:, i].astype(np.uint16) for i in range(3))
        self._w.write_points(rec)
        self.anzahl += len(punkte)


def schreibe_las(path: Path, punkte: np.ndarray, farben: np.ndarray | None) -> None:
    """Punkte im Speicher als LAS/LAZ 1.4 (Offset aus ihren eigenen Bounds)."""
    punkte = np.asarray(punkte, dtype=np.float64)
    if punkte.ndim != 2 or punkte.shape[1] != 3 or not len(punkte):
        raise ValueError("Keine Punkte zum Schreiben")
    if not np.isfinite(punkte).all():
        raise ValueError("Nicht-endliche Punktkoordinaten")
    lo, hi = punkte.min(axis=0).tolist(), punkte.max(axis=0).tolist()
    with _LasSchreiber(path, lo, hi, farben is not None) as w:
        w.schreibe(punkte, farben)


def _sammeln(
    bloecke: Iterator[tuple[np.ndarray, np.ndarray | None]],
) -> tuple[np.ndarray, np.ndarray | None]:
    teile = list(bloecke)
    punkte = np.concatenate([p for p, _ in teile])
    farben = None if teile[0][1] is None else np.concatenate([f for _, f in teile if f is not None])
    return punkte, farben


def flaeche_abtasten(
    mesh: Mesh, dichte: float, seed: int
) -> tuple[np.ndarray, np.ndarray | None]:
    """Abtastung eines geladenen Meshes in den Speicher (gleiche Züge wie der Schreibweg).

    Rückgabe: Punkte (n, 3) Float64 und Farben (n, 3) in [0, 1] oder ``None`` ohne Vertexfarben.
    """
    if not math.isfinite(dichte) or dichte <= 0:
        raise ValueError("--dichte muss eine positive, endliche Zahl (Punkte je m²) sein")
    q = _MeshQuelle(mesh)
    summen = _flaechen_summen(q)
    return _sammeln(_abtasten(q, summen, _anzahl(float(summen.sum()), dichte), seed))


def vertices_uebernehmen(mesh: Mesh) -> tuple[np.ndarray, np.ndarray | None]:
    """Vertices eines geladenen Meshes in Quellreihenfolge; exakt gleiche Positionen (Nähte an
    UV/Normalen) nur einmal, mit der Farbe ihres ersten Auftretens."""
    return _sammeln(_MeshQuelle(mesh).vertex_bloecke())


def _ziel_zustand(pkg: Path) -> set[str] | None:
    """Einträge eines vorhandenen Zielordners (``None``: Ordner gibt es noch nicht)."""
    return {p.name for p in pkg.iterdir()} if pkg.is_dir() else None


def _aufraeumen(pkg: Path, vorher: set[str] | None) -> None:
    """Nur entfernen, was dieser Lauf angelegt hat."""
    if vorher is None:
        shutil.rmtree(pkg, ignore_errors=True)
        return
    if not pkg.is_dir():
        return
    for p in pkg.iterdir():
        if p.name not in vorher:
            if p.is_dir() and not p.is_symlink():
                shutil.rmtree(p, ignore_errors=True)
            else:
                p.unlink(missing_ok=True)


def _schreiben(
    q: _Quelle, ziel: Path, lo: list[float], hi: list[float], summen: np.ndarray | None,
    n: int, seed: int,
) -> int:
    bloecke = q.vertex_bloecke() if summen is None else _abtasten(q, summen, n, seed)
    with _LasSchreiber(ziel, lo, hi, q.farbig) as w:
        for punkte, farben in bloecke:
            w.schreibe(punkte, farben)
    return w.anzahl


def wolke_aus_mesh(
    quelle: Path,
    pkg: Path,
    *,
    dichte: float | None = None,
    nur_vertices: bool = False,
    seed: int = 0,
    unit: str | None = None,
    up: str | None = None,
    titel: str | None = None,
    mode: str = "auto",
    float32_zulassen: bool = False,
) -> dict[str, Any]:
    """Neues Paket ``pkg`` mit der aus ``quelle`` abgeleiteten Wolke; gibt das Manifest zurück.

    ``ValueError``/``KeyError``/``FileExistsError`` vor dem Anlegen des Ziels = Eingabe abgelehnt.
    Alles danach (LAZ, PDAL, Draufsicht) räumt das Ziel auf und wird ``KonvertierungsFehler``.
    """
    from .convert import _sha256, choose_mode
    from .manifest_io import write_manifest
    from .overview import build_overview
    from .point_convert import convert_points

    if (dichte is None) == (not nur_vertices):
        raise ValueError("Genau einen Weg wählen: --dichte oder --nur-vertices")
    if nur_vertices and seed != 0:
        raise ValueError("--seed gilt nur für --dichte")
    if type(seed) is not int or seed < 0:
        raise ValueError("--seed muss eine ganze Zahl ab 0 sein")
    if dichte is not None and (not math.isfinite(dichte) or dichte <= 0):
        raise ValueError("--dichte muss eine positive, endliche Zahl (Punkte je m²) sein")
    choose_mode(1, mode)  # unbekannten Modus vor der Arbeit ablehnen
    if (pkg / "project.json").exists():
        raise FileExistsError("Zielpaket existiert bereits (project.json vorhanden)")
    source = resolve_mesh_source(quelle, None, unit, up)
    if source.crs is not None:
        raise ValueError(
            "wolke-aus-mesh erzeugt nur Pakete mit lokalem Rahmen; das Mesh deklariert ein "
            "Koordinatensystem (Sidecar)"
        )
    with _oeffnen(source, float32_zulassen) as q:
        # Alles prüfen, bevor etwas angelegt wird: Vertices (endlich, Farbbereich), Faces.
        lo, hi, nv = _grenzen(q)
        if isinstance(q, _PlyQuelle) and float32_quelle(source):
            # Wie read_mesh: Beträge nach Einheit/Achse, vor dem Anlegen des Ziels; einmal je Datei.
            pruefe_float32(float(np.abs([lo, hi]).max()), float32_zulassen)
        if nur_vertices:
            _faces_pruefen(q)
            summen, n = None, nv
            if n > MAX_PUNKTE:
                raise ValueError(f"Mesh hat {n} Vertices, höchstens {MAX_PUNKTE}")
        else:
            assert dichte is not None
            summen = _flaechen_summen(q)
            n = _anzahl(float(summen.sum()), dichte)
        provenienz: dict[str, Any] = {
            "kind": "other",
            "interpolated": True,
            "scaleVerified": False,
            "scaleSource": f"unit:{source.unit_from}",
            "derivedFrom": {
                "filename": source.path.name,
                "sha256": _sha256(source.path),
                "methode": METHODE_VERTICES if nur_vertices else METHODE_FLAECHE,
                "dichte": None if nur_vertices else dichte,
                "seed": None if nur_vertices else seed,
                # Einheit des Meshes: add vergleicht sie mit der Einheit eines ergänzten Meshes.
                "unit": source.unit,
                "farbe": "vertex" if q.farbig else "keine",
                "punkte": n,
                # Exakt doppelte Vertexpositionen: entfernt (geladenes Mesh) oder behalten
                # (binäres PLY im Streaming; ein globaler Abgleich bräuchte RAM je Vertex).
                "doppelte": None if not nur_vertices else (
                    "entfernt" if q.doppelte_entfernt else "behalten"
                ),
            },
        }
        if float32_zulassen:
            # Wie add (sourceOptions.float32Zulassen): die ausdrückliche Freigabe bleibt sichtbar.
            provenienz["derivedFrom"]["float32Zulassen"] = True
        vorher = _ziel_zustand(pkg)
        pkg.mkdir(parents=True, exist_ok=True)
        try:
            arbeit = Path(tempfile.mkdtemp(prefix=".wolke-aus-mesh-", dir=pkg.resolve().parent))
            try:
                laz = arbeit / f"{source.path.stem}-wolke.laz"
                geschrieben = _schreiben(q, laz, lo, hi, summen, n, seed)
                if geschrieben != n:
                    raise RuntimeError(f"Punktbilanz: erwartet {n}, geschrieben {geschrieben}")
                q.entlasten()
                manifest = convert_points(
                    laz, pkg, None, mode=mode, provenienz=provenienz, ohne_intensitaet=True
                )
            finally:
                shutil.rmtree(arbeit, ignore_errors=True)
            if titel is not None:
                manifest["title"] = titel
                write_manifest(pkg, manifest)
            # Wie convert: die Draufsicht gleich mitschreiben (ergänzt project.json um topview).
            build_overview(pkg)
            manifest = cast(dict[str, Any], json.loads((pkg / "project.json").read_text()))
        except Exception as exc:
            _aufraeumen(pkg, vorher)
            raise KonvertierungsFehler(str(exc) or type(exc).__name__) from exc
        except BaseException:
            _aufraeumen(pkg, vorher)
            raise
    return manifest
