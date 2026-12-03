"""Kommandozeile ``scanview-import``.

Unterkommandos: ``inventory``, ``convert``, ``panos``, ``overview``, ``verify``, ``build`` (=
``convert`` → ``panos`` → ``overview`` → ``verify``), ``migrate`` (project.json Schema 1 → 2,
sichert ``project.v1.json``). ``--max-points`` begrenzt (keine
Scan-Auswahl, nur die ersten N Punkte der Quelle insgesamt) — wird es ohne
``--mode`` angegeben, gilt ``mode="staged"``: Proben mit ``--max-points`` sollen denselben
Pfad nehmen wie die großen Quellen, für die sie stehen. (Ursprünglich, weil der Direktmodus
``count`` ignorierte; inzwischen liest Stufe 1 in beiden Modi im Stream, ``count`` greift
immer — siehe ``pdal_runner.build_extract_pipeline``.)
"""

from __future__ import annotations

import argparse
import json
import math
import re
import resource
import struct
import sys
import time
import zlib
from pathlib import Path
from typing import Any

from . import hoehen, lage
from .convert import convert
from .fotos_import import import_fotos, importiere_export
from .fotos_pruefung import GRENZE_PX, pruefe_fotos_paket
from .inventory import inventory_to_json, read_inventory
from .kameras_import import import_kameras
from .manifest_io import cloud_of, migrate, read_manifest, start_sichtbar, write_manifest
from .overview import DEFAULT_MAX_PX, DEFAULT_PIXEL_M, build_overview
from .panos import build_panos
from .spleen import VersionMitSpleen, waehle_spruch
from .verify import verify

_REPORT_KEYS = (
    "ok",
    "pointBalance",
    "samples",
    "scansRepresented",
    "attributes",
    "pointSource",
    "host",
)
REPORT_NAME = "conversion-report.json"


def _host_peak_rss_mb() -> dict[str, float]:
    """Host-seitiger Speicher-Spitzenwert (``ru_maxrss``, unter Linux in KiB → MiB).

    ``self`` ist dieser Python-Prozess (u. a. ``verify``, das ganze Scans liest), ``children``
    der größte bereits beendete Kindprozess (der ``docker``-Client, nicht der Container: der
    läuft als Kind von ``dockerd`` — dessen Peak steht in ``conversion.peakRssMb``).
    ``RUSAGE_CHILDREN`` ist das Maximum eines einzelnen Nachfahren, keine Summe.
    """
    self_mb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
    children_mb = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss / 1024
    return {"self": self_mb, "children": children_mb, "max": max(self_mb, children_mb)}


def _host_block(phases: dict[str, float]) -> dict[str, Any]:
    """Wanduhrzeit je Phase dieses Aufrufs + Host-Peak-RSS (Ergänzung zu ``conversion``,
    das nur die Docker-Laufzeit und den Container-RSS von ``convert`` enthält)."""
    peak = _host_peak_rss_mb()
    return {
        "phases": {name: {"seconds": sec} for name, sec in phases.items()},
        "totalSeconds": sum(phases.values()),
        "peakRssMb": peak,
        "hostPeakRssMb": peak["max"],
        "note": (
            "Wanduhr und ru_maxrss dieses scanview-import-Aufrufs; Container-RSS siehe "
            "conversion.peakRssMb. Phasen aus getrennten Aufrufen fehlen hier."
        ),
    }


def _add_convert_args(sp: argparse.ArgumentParser) -> None:
    sp.add_argument("e57", type=Path, metavar="quelle")
    sp.add_argument("pkg", type=Path)
    sp.add_argument(
        "--crs", default=None, help="WKT oder EPSG:xxxx — nur wenn die Quelle keins hat"
    )
    sp.add_argument(
        "--max-points",
        type=int,
        default=None,
        help="nur die ersten N Punkte der Quelle insgesamt (keine Scan-Auswahl)",
    )
    sp.add_argument(
        "--mode",
        choices=("auto", "direct", "staged"),
        default=None,
        help="Standard: auto; mit --max-points ohne --mode: staged (siehe Modul-Docstring)",
    )

    sp.add_argument(
        "--unit",
        choices=("m", "cm", "mm", "ft"),
        help="Quelleneinheit (PLY/PTS/Text: Pflicht oder Sidecar)",
    )
    sp.add_argument(
        "--up",
        choices=("z", "y"),
        default=None,
        help="Dateiachsen beibehalten; y dreht Y-oben nach Z-oben",
    )
    sp.add_argument("--float32-zulassen", action="store_true",
                    help="Grobe Float32-E57 bzw. Float32-Mesh-PLY/STL mit großen Koordinaten "
                    "ausdrücklich zulassen (Warnung, vermerkt)")
    sp.add_argument("--columns", help="Pflicht für XYZ/TXT/CSV, z. B. x,y,z,r,g,b")
    sp.add_argument(
        "--rgb-8bit",
        action="store_true",
        help="LAS/LAZ mit Farbe 0 bis 255 in den 16-bit-Feldern (z. B. OpenDroneMap) auf 16 bit "
        "skalieren; bricht ab, wenn ein Wert über 255 liegt",
    )
    sp.add_argument(
        "--ausduennen",
        type=float,
        metavar="METER",
        help="Voxel-Nachbarfilter, gekachelt; Containerlimit 40 GiB; Messwerte siehe README",
    )
    sp.add_argument(
        "--quell-hoehensystem",
        help="Höhensystem der Quelle (dhhn2016, ellipsoidisch, dhhn92); Pflicht zum Umrechnen",
    )
    sp.add_argument(
        "--ziel-hoehensystem",
        help="Höhensystem des Pakets; Standard dhhn2016, wenn die Quelle angegeben ist",
    )
    lage_gruppe = sp.add_mutually_exclusive_group()
    lage_gruppe.add_argument(
        "--verschiebung",
        metavar="DX,DY|DATEI.json",
        help="Lage um dx/dy Meter verschieben (z. B. Anpassung an LoD2); "
        "Kameras und Fotos übernehmen den Wert aus dem Paket",
    )
    lage_gruppe.add_argument(
        "--transformation",
        metavar="DATEI.json",
        help="Starre 3D-Bewegung (matrix_4x4: Drehung + Verschiebung) nach der Höhenumrechnung; "
        "Kameras und Fotos übernehmen sie aus dem Paket",
    )



def _add_mesh_args(sp: argparse.ArgumentParser) -> None:
    sp.add_argument("--dreiecke", type=int, default=1000000,
                    help="Vollstufe; 0 erhält alle Dreiecke")
    sp.add_argument("--vorschau-dreiecke", type=int, default=200000)
    sp.add_argument("--mobil-dreiecke", type=int, default=400000,
                    help="Mobilstufe für Handys (ETC1S, höchstens 2048 px); 0 = keine")
    sp.add_argument("--toleranz", type=float, default=10, help="Oberflächentoleranz in mm")


def _quellrahmen_arg(sp: argparse.ArgumentParser) -> None:
    sp.add_argument(
        "--quellrahmen", type=Path, default=None, metavar="DATEI.json",
        help="Ähnlichkeitstransformation der Quelle (Achstausch, Drehung, Maßstab, Versatz; "
        "Pflichtfeld herkunft), vor Höhe und Lage; vermerkt in sourceOptions.quellrahmen",
    )


def _add_overview_args(sp: argparse.ArgumentParser) -> None:
    sp.add_argument(
        "--pixel-m", type=float, default=DEFAULT_PIXEL_M, help="Pixelgröße der Draufsicht in m"
    )
    sp.add_argument(
        "--max-px", type=int, default=DEFAULT_MAX_PX, help="größte Kantenlänge in Pixeln"
    )
    sp.add_argument(
        "--z-max",
        type=float,
        default=None,
        help="nur Punkte bis zu dieser Welt-Höhe (Innenräume: Decke ausblenden)",
    )
    sp.add_argument(
        "--bild",
        type=Path,
        default=None,
        help="Orthobild mit Weltdatei (.tfw/.jgw/…): ersetzt die Wolkenfarbe, wo es deckt",
    )
    sp.add_argument(
        "--bild-crs",
        default=None,
        help="Koordinatensystem des Orthobilds, muss dem des Pakets entsprechen (z. B. EPSG:25833)",
    )


def _sfm_optionen(sp: argparse.ArgumentParser) -> None:
    sp.add_argument("pkg", type=Path)
    sp.add_argument(
        "--hoehensystem",
        required=True,
        help="Höhensystem der Rekonstruktion (z. B. ellipsoidisch, DHHN2016) — wird nicht geraten",
    )
    sp.add_argument("--max-kante", default="4096", help="lange Kante in px oder 'voll' (Kacheln)")
    sp.add_argument("--gruppe", action="append", default=None)
    sp.add_argument("--rahmen-toleranz", type=float, default=None)
    sp.add_argument("--prozesse", type=int, default=1)
    sp.add_argument(
        "--rueckprojektion-grenze",
        type=float,
        default=GRENZE_PX,
        help="Median je Foto in px (Standard 2, höchstens 10); Fotos über 2 px werden vermerkt",
    )


def _rahmen_grenze(angabe: str | None) -> tuple[float, float] | None:
    """``"P50_MM,P95_MM"`` → (p50, p95) in Metern."""
    if angabe is None:
        return None
    teile = angabe.split(",")
    try:
        p50, p95 = (float(t) / 1000 for t in teile)
    except ValueError as exc:
        raise ValueError("--rahmen-grenze als P50_MM,P95_MM angeben, z. B. 20,150") from exc
    return p50, p95


def _klassen(angabe: str | None) -> tuple[int, ...]:
    """``"5,7"`` → (5, 7)."""
    if not angabe:
        return ()
    try:
        return tuple(int(t) for t in angabe.split(","))
    except ValueError as exc:
        raise ValueError("--rahmen-ohne-klassen als Klassennummern angeben, z. B. 5,7") from exc


def _lage(a: argparse.Namespace) -> lage.Lage | None:
    if a.verschiebung is not None:
        return lage.lies_verschiebung(a.verschiebung)
    if a.transformation is not None:
        return lage.lies_transformation(a.transformation)
    return None


def _add_planmodell(a: argparse.Namespace, options: dict[str, Any]) -> dict[str, Any]:
    """``add --planmodell``: erklärter Rahmen statt Deckungsprüfung (``planmodell.py``)."""
    from .planmodell import PLAN_EBENE, add_planmodell

    if not a.planmodell:
        raise ValueError("--rahmen-erklaert gilt bei add nur mit --planmodell (Scan-Meshes "
                         "werden gegen die Wolke geprüft)")
    if a.rahmen_erklaert is None:
        raise ValueError('--planmodell braucht --rahmen-erklaert "<Begründung>"')
    deckung = {"--rahmen-grenze": a.rahmen_grenze, "--rahmen-ohne-klassen": a.rahmen_ohne_klassen,
               "--ausdehnung-toleranz": a.ausdehnung_toleranz}
    falsch = [k for k, v in deckung.items() if v is not None]
    if a.same_frame:
        falsch.insert(0, "--same-frame")
    if falsch:
        raise ValueError(f"{', '.join(falsch)} nicht mit --planmodell (keine Deckungsprüfung)")
    return add_planmodell(a.e57, a.pkg, a.rahmen_erklaert, ebene=a.ebene_id or PLAN_EBENE,
                          titel=a.titel, planfarbe=a.planfarbe, deckkraft=a.deckkraft,
                          quellrahmen=a.quellrahmen, **options)


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="scanview-import", epilog=waehle_spruch(),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("--version", action=VersionMitSpleen, nargs=0, help="Version anzeigen")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("anhang-bereinigen",
                       help="Bildanhang dekodieren und ohne Metadaten neu kodieren (Worker)")
    s.add_argument("ein", type=Path)
    s.add_argument("aus", type=Path)

    s = sub.add_parser("kacheln", help="OBJ/PLY → explizite 3D-Tiles-Geometriehierarchie")
    s.add_argument("eingabe", type=Path)
    s.add_argument("ausgabe", type=Path)
    s.add_argument("--max-dreiecke", type=int, default=100_000)
    s.add_argument("--blatt-dreiecke", type=int, default=40_000)
    s.add_argument("--blatt-texel", type=int, default=2048,
                   help="Texturseitenkante je Blatt (Zweierpotenz, 16 bis 4096)")
    s.add_argument("--textur-cache-gib", type=float, default=4.0,
                   help="LRU für dekodierte Quellbilder in GiB (0 deaktiviert)")
    from .kacheln.parallel import STANDARD_JOBS

    s.add_argument("--jobs", type=int, default=STANDARD_JOBS,
                   help="Kachelarbeiter (1: ohne Prozesspool)")
    s.add_argument("--packen", action="store_true", help="Prüffassung und meshopt-/KTX2-Paket")
    s.add_argument("--crs")
    s.add_argument("--hoehe", help="Etikett für bereits umgerechnete Quellen; ohne Umrechnung")
    s.add_argument(
        "--quell-hoehensystem",
        help="Höhensystem des OBJ (dhhn2016, ellipsoidisch, dhhn92); rechnet ins Ziel um",
    )
    s.add_argument(
        "--ziel-hoehensystem",
        help="ohne --lage-von Standard dhhn2016; mit --lage-von bestimmt es das Paket",
    )
    s.add_argument(
        "--lage-von",
        type=Path,
        metavar="PAKETORDNER",
        help="Paket mit Wolke: Höhensystem, Lagematrix und Hüllentor wie bei add",
    )
    s.add_argument(
        "--ohne-lage",
        action="store_true",
        help="mit --lage-von: Paket ohne Lagematrix ausdrücklich zulassen",
    )
    _quellrahmen_arg(s)
    s.add_argument(
        "--lokal",
        action="store_true",
        help="ohne Koordinatensystem kacheln: Paketrahmen crs null, Etikett LOKAL an Ebene und "
        "Tileset (schließt --crs, --hoehe, Höhensysteme und --lage-von aus)",
    )
    from .kacheln import AUSLAGERN_AB

    s.add_argument(
        "--auslagern-ab", type=int, default=AUSLAGERN_AB, metavar="DREIECKE",
        help="binäres PLY mit mehr Dreiecken in Stücken teilen, Zwischenstände auf Platte; "
        f"zugleich die größte Blockgröße im Speicher (Standard {AUSLAGERN_AB}); "
        "OBJ immer im Speicher",
    )
    s.add_argument("--float32-zulassen", action="store_true",
                   help="Float32-PLY mit Koordinaten ab 16 384 m trotz grobem Raster kacheln")
    s.add_argument(
        "--arbeitsordner", type=Path, metavar="ORDNER",
        help="Ort für die Zwischenstände der Auslagerung (Standard: Ausgabeordner; "
        "Bedarf etwa 24 Byte je Vertex plus 8 Byte je Dreieck)",
    )

    s = sub.add_parser(
        "add-kacheln",
        help="Gepackte Kachelebene (kacheln --packen) atomar in ein Schema-2-Paket hängen",
    )
    s.add_argument("kachel_pkg", type=Path, metavar="PAKET_KACHELN")
    s.add_argument("ziel_pkg", type=Path, metavar="ZIELPAKET")
    s.add_argument("--ebene-id", default="kacheln", metavar="ID",
                   help="ID der Ebene im Zielpaket (Standard kacheln); Dateien unter layers/<ID>/")
    s.add_argument("--titel", help="Anzeigename der Ebene (Standard: Titel der Quelle, bei "
                   "Gleichstand im Ziel um die Ebenen-ID ergänzt)")
    s.add_argument(
        "--rahmen-erklaert",
        metavar="BEGRUENDUNG",
        help="ohne räumlichen Beleg einhängen (Ziel ohne Ebenenhülle oder bewusst abweichend); "
        "Begründung Pflicht, vermerkt in frameCheck {declared, reason}; nicht bei Wolke im Ziel",
    )

    s = sub.add_parser("inventory", help="Metadaten einer E57 als JSON auf stdout")
    s.add_argument("e57", type=Path)

    s = sub.add_parser(
        "convert", help="E57/LAS/LAZ/COPC/PLY/PTS/XYZ/TXT/CSV → COPC-Paket (Punkte: mit Draufsicht)"
    )
    _add_convert_args(s)
    _add_mesh_args(s)
    _add_overview_args(s)
    s.add_argument("--titel", help="Projekttitel im Paket (Punktwolke; Standard: Dateiname)")

    s = sub.add_parser("add", help="Mesh in vorhandenes Schema-2-Paket hinzufügen")
    _add_convert_args(s)
    _add_mesh_args(s)
    s.add_argument("--same-frame", action="store_true")
    s.add_argument(
        "--rahmen-grenze",
        default=None,
        metavar="P50_MM,P95_MM",
        help="frameCheck-Grenzen ausdrücklich anheben (Standard 5,25; höchstens 50,300); vermerkt",
    )
    s.add_argument(
        "--ausdehnung-toleranz",
        type=float,
        default=None,
        metavar="MM",
        help="eigene Toleranz für die Ausdehnung der Stufen (Standard = --toleranz; höchstens 500)",
    )
    s.add_argument(
        "--rahmen-ohne-klassen",
        default=None,
        metavar="K1,K2",
        help="frameCheck ohne diese Wolkenklassen (z. B. 5,7: Vegetation aus dem Mesh entfernt)",
    )
    _quellrahmen_arg(s)
    s.add_argument(
        "--ebene-id",
        default=None,
        metavar="ID",
        help="ID der neuen Mesh-Ebene (Standard mesh, mit --planmodell planmodell; a-z, 0-9, "
        "Bindestrich, höchstens 32 Zeichen); Dateien unter layers/<ID>/",
    )
    s.add_argument("--titel", help="Anzeigename der Ebene (Standard: Dateiname der Quelle)")
    s.add_argument(
        "--planmodell", action="store_true",
        help="Soll-Geometrie (BIM/IFC als GLB/OBJ): provenance design, nie messbar, Rahmen "
        "erklärt statt geprüft (ADR 0019); braucht --rahmen-erklaert, kein --same-frame",
    )
    s.add_argument(
        "--rahmen-erklaert", metavar="BEGRUENDUNG",
        help="nur mit --planmodell: warum das Planmodell im Paketrahmen liegt (Pflicht, "
        "vermerkt in frameCheck {declared, reason})",
    )
    s.add_argument("--planfarbe", metavar="#RRGGBB",
                   help="nur mit --planmodell, für Quellen ohne Farbe/Material (Standard #7FA7C9)")
    s.add_argument("--deckkraft", type=float, metavar="0..1",
                   help="nur mit --planmodell: Deckkraft (OBJ/PLY/STL Standard 0,35; bei glTF "
                   "Faktor auf die Materialdeckkraft)")

    s = sub.add_parser(
        "mobilstufe",
        help="Vorhandenes Mesh-Paket ohne Originalquelle um mobile.glb ergänzen (neues Ziel, "
        "Hardlink-Kopie der Quelle)",
    )
    s.add_argument("quelle", type=Path)
    s.add_argument("ziel", type=Path)
    s.add_argument("--mobil-dreiecke", type=int, default=400000)
    s.add_argument("--ebene", metavar="ID",
                   help="Mesh-Ebene per ID (Pflicht, wenn das Paket mehrere trägt)")

    s = sub.add_parser(
        "neu-ohne-wolke",
        help="Neues Paket nur aus Mesh (GLB/PLY ohne Textur) oder Splats, ohne Punktwolke",
    )
    s.add_argument("quelle", type=Path)
    s.add_argument("pkg", type=Path)
    s.add_argument("--art", choices=("mesh", "splats"), required=True)
    s.add_argument("--titel")
    s.add_argument("--crs", help="EPSG:xxxx oder WKT; ohne Angabe lokal (Modellmaß)")
    s.add_argument("--unit", choices=("m", "cm", "mm", "ft"),
                   help="nur Mesh-PLY (Standard m); GLB ist immer Meter")
    s.add_argument("--quell-hoehensystem")
    s.add_argument("--ziel-hoehensystem")
    _quellrahmen_arg(s)
    s.add_argument("--float32-zulassen", action="store_true",
                   help="nur Mesh: Float32-PLY mit Koordinaten ab 16 384 m zulassen (vermerkt)")

    s = sub.add_parser(
        "wolke-aus-mesh",
        help="Neues Paket mit Punktwolke, abgeleitet aus einem Mesh (Vertices oder Abtastung; "
        "lokaler Rahmen, interpoliert)",
    )
    s.add_argument("quelle", type=Path)
    s.add_argument("pkg", type=Path)
    weg = s.add_mutually_exclusive_group(required=True)
    weg.add_argument("--dichte", type=float, metavar="PUNKTE_JE_M2",
                     help="Oberfläche flächengleich abtasten (Punkte je m², Farben interpoliert)")
    weg.add_argument("--nur-vertices", action="store_true", help="Vertices des Meshes übernehmen")
    s.add_argument("--seed", type=int, default=0, help="Zufallsstart der Abtastung (Standard 0)")
    s.add_argument("--unit", choices=("m", "cm", "mm", "ft"),
                   help="Einheit von OBJ/PLY/STL (GLB ist immer Meter)")
    s.add_argument("--up", choices=("y", "z"), help="Achse oben von OBJ/PLY/STL")
    s.add_argument("--titel")
    s.add_argument("--mode", choices=("auto", "direct", "staged"), default="auto",
                   help="COPC-Weg wie convert; staged (untwine) hält den PDAL-Speicher auch "
                   "unter 300 Mio Punkten begrenzt")
    s.add_argument("--float32-zulassen", action="store_true",
                   help="Float32-PLY/STL mit Koordinaten ab 16 384 m trotz grobem Raster "
                   "zulassen (Warnung, vermerkt in derivedFrom)")

    s = sub.add_parser("add-splats", help="Gaussian Splat mit Rahmenbeleg ergänzen")
    s.add_argument("source", type=Path)
    s.add_argument("pkg", type=Path)
    s.add_argument("--same-frame", action="store_true")
    s.add_argument("--colmap", type=Path)
    s.add_argument("--kameras", type=Path)
    s.add_argument("--crs")
    s.add_argument("--quell-hoehensystem")
    s.add_argument("--ziel-hoehensystem")
    s.add_argument("--rahmen-grenze", type=float, nargs=2, default=(5, 25),
                   metavar=("P50_MM", "P95_MM"))
    s.add_argument("--rahmen-splatgroesse", type=float, default=0.02, metavar="M",
                   help="frameCheck nur mit Splats, deren größte Achse (Standardabweichung) "
                   "höchstens M Meter misst (Standard 0,02)")
    s.add_argument("--kamera-grenze", type=float, default=25)
    s.add_argument("--startebene", action="store_true")
    s.add_argument("--titel", help="Anzeigename der Ebene (Standard: Gaussian Splat)")
    s.add_argument("--ausgabeformat", choices=("auto", "spz", "ply", "rad"), default="auto")
    s.add_argument("--build-lod", type=Path, help="Freigegebenes Spark v2.3.0 build-lod-Binary")
    s.add_argument("--splat-qualitaet", choices=("maximal", "ausgewogen", "sparsam"),
                   default="maximal",
                   help="nur RAD: höchster SH-Grad 3 (maximal, Standard), 2 (ausgewogen, rund "
                   "30 %% kleiner) oder 1 (sparsam, rund 50 %% kleiner, weniger Glanz)")
    s.add_argument("--startkameras", type=Path,
                   help="Weltzentren CSV/XML für fehlende Startansicht")
    _quellrahmen_arg(s)

    s = sub.add_parser("panos", help="Würfelpanoramen + stations.json (braucht project.json)")
    s.add_argument("e57", type=Path)
    s.add_argument("pkg", type=Path)
    s.add_argument("--levels", default="512,1024,2048,4096")

    s = sub.add_parser("panos-kameras", help="Kugelpanoramen (kameras.json) in vorhandenes Paket")
    s.add_argument("--kameras", type=Path, required=True)
    s.add_argument("pkg", type=Path)
    s.add_argument("--levels", default="512,1024,2048,4096")
    s.add_argument("--hoehensystem", help="Höhensystem bestätigen, falls im Paket unbekannt")
    s.add_argument("--anonymisiert", type=Path, metavar="MANIFEST",
                   help="nur Ausgaben eines geprüften Anonymisierungslaufs (manifest.json)")

    s = sub.add_parser("fotos-kameras", help="Rahmenkameras (kameras.json) als orientierte Fotos")
    s.add_argument("--kameras", type=Path, required=True)
    s.add_argument("pkg", type=Path)
    s.add_argument("--max-kante", default="4096", help="lange Kante in px oder 'voll' (Kacheln)")
    s.add_argument("--gruppe", action="append", default=None)
    s.add_argument("--rahmen-toleranz", type=float, default=None)
    s.add_argument("--prozesse", type=int, default=1)
    s.add_argument("--hoehensystem", help="Höhensystem bestätigen, falls im Paket unbekannt")
    s.add_argument(
        "--exif-drehung-ignorieren",
        action="store_true",
        help="EXIF-Orientation 5 bis 8 übergehen, wenn die Rohpixelmaße der exportierten Kamera "
        "entsprechen (die Ausrichtung rechnet in Sensorpixeln)",
    )
    s.add_argument(
        "--rueckprojektion-grenze",
        type=float,
        default=GRENZE_PX,
        help="Median je Foto in px (Standard 2, höchstens 10); Fotos über 2 px werden vermerkt",
    )

    s = sub.add_parser(
        "fotos-colmap",
        help="COLMAP-Modell (schon im Paket-CRS, z. B. per model_aligner) als orientierte Fotos",
    )
    s.add_argument("--modell", type=Path, required=True, help="Ordner mit cameras/images/points3D")
    s.add_argument("--bilder", type=Path, required=True, help="Bildordner (Namen relativ dazu)")
    s.add_argument("--epsg", type=int, required=True, help="CRS des Modells (wie das Paket)")
    s.add_argument("--versatz", default="0,0,0", help="E,N,H, addiert zu Modellkoordinaten")
    _sfm_optionen(s)

    s = sub.add_parser("fotos-odm", help="OpenDroneMap-Lauf (georeferenziert) als Fotos")
    s.add_argument("--projekt", type=Path, required=True, help="ODM-Projektordner")
    _sfm_optionen(s)

    s = sub.add_parser("genauigkeit", help="Genauigkeitsnachweis (genauigkeit.json) ins Paket")
    s.add_argument("--datei", type=Path, required=True)
    s.add_argument("pkg", type=Path)
    s.add_argument(
        "--bericht", type=Path, help="Bericht der Photogrammetrie-Software (PDF), nur Prüfsumme"
    )
    s.add_argument("--ebene", action="append", default=None, help="Ebenen-ID, mehrfach")

    s = sub.add_parser("fotos-pruefen", help="Fotos-Ebene eines Pakets prüfen (Dateien, Größen)")
    s.add_argument("pkg", type=Path)

    s = sub.add_parser(
        "ansicht2d-hinzufuegen",
        help="Orthofoto oder Plan (PNG/JPEG/TIFF) als 2D-Kachelpyramide ins Paket (experimentell)",
    )
    s.add_argument("bild", type=Path)
    s.add_argument("pkg", type=Path)
    s.add_argument("--titel", required=True)
    s.add_argument("--art", choices=("orthofoto", "plan"), required=True)
    s.add_argument("--px-pro-m", type=float, default=None, help="Bildpixel je Meter in der Natur")
    s.add_argument("--massstab", default=None, help="Planmaßstab 1:N (nur mit --dpi)")
    s.add_argument("--dpi", type=float, default=None, help="Scan-/Exportauflösung des Plans")
    s.add_argument("--id", dest="blatt_id", default=None, help="Kennung (Standard: aus Titel)")
    s.add_argument("--format", dest="kachelformat", choices=("webp", "jpg"), default="webp",
                   help="Kachelformat; jpg mit Transparenz wird PNG")
    s.add_argument("--qualitaet", type=int, default=85)

    s = sub.add_parser("ansicht2d-pruefen", help="2D-Ansichten eines Pakets prüfen (Kacheln)")
    s.add_argument("pkg", type=Path)

    s = sub.add_parser("overview", help="topview.png + Bodenhöhe je Standpunkt (braucht Paket)")
    s.add_argument("pkg", type=Path)
    _add_overview_args(s)

    s = sub.add_parser(
        "verify", help="Originalquelle gegen bestehendes COPC-Paket prüfen, Report schreiben"
    )
    s.add_argument("e57", type=Path)
    s.add_argument("pkg", type=Path)
    s.add_argument("--samples", type=int, default=10000)
    s.add_argument("--float32-zulassen", action="store_true")
    s.add_argument("--ebene", metavar="ID",
                   help="nur Meshes: zu prüfende Mesh-/Kachelebene (Pflicht bei mehreren)")

    s = sub.add_parser("build", help="convert -> panos -> overview -> verify")
    _add_convert_args(s)
    s.add_argument("--levels", default="512,1024,2048,4096")
    _add_overview_args(s)
    s.add_argument("--samples", type=int, default=10000)

    s = sub.add_parser(
        "migrate", help="project.json Schema 1 -> 2 migrieren (sichert project.v1.json)"
    )
    s.add_argument("pkg", type=Path)

    s = sub.add_parser(
        "start-sichtbar", help="Ebene beim Start im Viewer zeigen (an) oder ausblenden (aus)"
    )
    s.add_argument("pkg", type=Path)
    s.add_argument("ebene")
    s.add_argument("wert", choices=("an", "aus"))

    s = sub.add_parser(
        "pdal-lizenzen",
        help="Lizenzbeilage der PDAL-Umgebung aus dem pixi-Paket-Cache erzeugen (einrichten.sh)",
    )
    s.add_argument("--lock", type=Path, required=True, help="pixi.lock der Umgebung")
    s.add_argument("--quellen", type=Path, required=True, help="quellen.json zum Lock")
    s.add_argument("--cache", type=Path, required=True, help="PIXI_CACHE_DIR der Installation")
    s.add_argument("--ausgabe", type=Path, default=None, help="Zieldatei (Standard: stdout)")

    return p


def _withdraw_unverified_point_source(pkg: Path, rep: dict[str, Any]) -> None:
    """``cloud.pointSourceIsScan`` gilt nur mit bestandenem verify.

    Schlägt der ``pointSource``-Block fehl, setzt build das Flag auf ``false`` — sonst
    behauptete das Paket eine ungeprüfte Scan-Zuordnung, und der Viewer filtert im Panorama
    womöglich falsch. Pakete ohne das Flag bleiben unverändert."""
    if rep.get("pointSource", {}).get("ok") is True:
        return
    path = pkg / "project.json"
    if not path.exists():
        return
    manifest = read_manifest(pkg)
    try:
        cloud = cloud_of(manifest)
    except KeyError:
        return
    if cloud.get("pointSourceIsScan") is not True:
        return
    cloud["pointSourceIsScan"] = False
    write_manifest(pkg, manifest)
    print(
        "[verify] Scan-Zuordnung nicht bestätigt — cloud.pointSourceIsScan auf false gesetzt.",
        file=sys.stderr,
        flush=True,
    )


def _record_verify_report(pkg: Path, rep: dict[str, Any]) -> None:
    """Bei Schema 2 verweist die Punktwolken-Ebene mit ``verify: {ok, report}`` auf
    ``conversion-report.json`` im Paketwurzelverzeichnis. Schema-1-Pakete bleiben unangetastet
    (kein Ebenenkonzept, in das das passen würde)."""
    path = pkg / "project.json"
    if not path.exists():
        return
    manifest = read_manifest(pkg)
    if manifest.get("schemaVersion") != 2:
        return
    try:
        cloud = cloud_of(manifest)
    except KeyError:
        return
    cloud["verify"] = {"ok": rep.get("ok"), "report": REPORT_NAME}
    write_manifest(pkg, manifest)


def _resolve_mode(a: argparse.Namespace) -> str:
    if a.mode is not None:
        return str(a.mode)
    return "staged" if a.max_points is not None else "auto"


def _start_sichtbar(a: argparse.Namespace) -> int:
    try:
        ergebnis = start_sichtbar(a.pkg, a.ebene, a.wert == "an")
    except KeyError:
        print(f"Ebene {a.ebene} gibt es im Paket nicht", file=sys.stderr)
        return 1
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    json.dump(ergebnis, sys.stdout, ensure_ascii=False)
    print()
    return 0


def _mobilstufe(a: argparse.Namespace) -> int:
    from .mesh_mobil import mobilstufe

    try:
        manifest = mobilstufe(a.quelle, a.ziel, a.mobil_dreiecke, a.ebene)
    except (OSError, ValueError, RuntimeError, KeyError) as exc:
        print(f"Mobilstufe abgebrochen: {exc}", file=sys.stderr)
        return 1
    # Die Ebene, die eine Mobilstufe bekommen hat (bei mehreren Meshes per --ebene gewählt).
    layer = next(lay for lay in manifest["layers"] if lay["kind"] == "mesh"
                 and (a.ebene is None or lay["id"] == a.ebene))
    felder = ("mobileUrl", "mobileSizeBytes", "mobileTriangleCount")
    ergebnis = {k: layer[k] for k in felder} | {"revision": manifest["revision"],
                                                "ziel": str(a.ziel)}
    print(json.dumps(ergebnis, ensure_ascii=False, indent=2))
    return 0


_PFAD_RE = re.compile(r"(?<![\w.])/[^\s'\"]+")


def _ohne_pfade(text: str) -> str:
    """Meldung ohne absolute Pfade (geht an Mensch und Agent): jeder Pfad wird zu seinem Namen."""
    return _PFAD_RE.sub(lambda t: Path(t.group(0)).name or "<pfad>", text).strip()


def _convert_titel(titel: str | None) -> str | None:
    if titel is None:
        return None
    t = titel.strip()
    if not 0 < len(t) <= 120 or not t.isprintable():
        raise ValueError("Titel muss 1 bis 120 druckbare Zeichen haben")
    return t


def _neu_ohne_wolke(a: argparse.Namespace) -> int:
    """Exit 0 = Paket geschrieben; 2 = Eingabe abgelehnt (letzte Zeile = Meldung ohne Pfade)."""
    from .neu_ohne_wolke import neu_mesh, neu_splats

    hoehe = (a.quell_hoehensystem, a.ziel_hoehensystem)
    try:
        if a.art == "mesh":
            m = neu_mesh(a.quelle, a.pkg, titel=a.titel, crs=a.crs, unit=a.unit, hoehe=hoehe,
                         quellrahmen=a.quellrahmen, float32_zulassen=a.float32_zulassen)
        else:
            if a.unit is not None or a.float32_zulassen:
                raise ValueError("--unit und --float32-zulassen gelten nur für Meshes")
            m = neu_splats(a.quelle, a.pkg, titel=a.titel, crs=a.crs, hoehe=hoehe,
                           quellrahmen=a.quellrahmen)
    except (ValueError, KeyError, FileExistsError, FileNotFoundError) as exc:
        text = exc.args[0] if isinstance(exc, KeyError) and exc.args else exc
        print(f"Abgelehnt: {_ohne_pfade(str(text))}", file=sys.stderr)
        return 2
    except (EOFError, OSError, struct.error, zlib.error):
        # Abgeschnittene oder kaputte Datei (gzip/SPZ, Binär-PLY): fremde Eingabe, kein Absturz.
        print("Abgelehnt: Quelldatei beschädigt oder unvollständig", file=sys.stderr)
        return 2
    print(json.dumps(m, ensure_ascii=False, indent=2))
    return 0


def _ansicht2d(a: argparse.Namespace) -> int:
    """Exit 0 = geschrieben/geprüft ok; 1 = Prüfung rot; 2 = abgelehnt (Meldung ohne Pfade)."""
    from .ansicht2d import Abgelehnt, hinzufuegen, pruefe

    try:
        if a.cmd == "ansicht2d-pruefen":
            bericht = pruefe(a.pkg)
            print(json.dumps(bericht, ensure_ascii=False, indent=2))
            return 0 if bericht["ok"] else 1
        eintrag = hinzufuegen(a.bild, a.pkg, titel=a.titel, art=a.art, px_pro_m=a.px_pro_m,
                              massstab=a.massstab, dpi=a.dpi, id_=a.blatt_id,
                              fmt=a.kachelformat, qualitaet=a.qualitaet)
    except (Abgelehnt, ValueError, OSError) as exc:
        print(f"Abgelehnt: {_ohne_pfade(str(exc))}", file=sys.stderr)
        return 2
    print(json.dumps(eintrag, ensure_ascii=False, indent=2))
    return 0


def _wolke_aus_mesh(a: argparse.Namespace) -> int:
    """Exit 0 = Paket geschrieben; 2 = Eingabe abgelehnt; 1 = Konvertierung fehlgeschlagen."""
    from .wolke_aus_mesh import KonvertierungsFehler, wolke_aus_mesh

    try:
        m = wolke_aus_mesh(a.quelle, a.pkg, dichte=a.dichte, nur_vertices=a.nur_vertices,
                           seed=a.seed, unit=a.unit, up=a.up, titel=_convert_titel(a.titel),
                           mode=a.mode, float32_zulassen=a.float32_zulassen)
    except KonvertierungsFehler as exc:
        # Nach dem Anlegen des Ziels (LAZ, PDAL, Draufsicht): Ziel ist aufgeräumt.
        print(f"Wolke aus Mesh abgebrochen: {_ohne_pfade(str(exc))}", file=sys.stderr)
        return 1
    except (ValueError, KeyError, FileExistsError, FileNotFoundError) as exc:
        text = exc.args[0] if isinstance(exc, KeyError) and exc.args else exc
        print(f"Abgelehnt: {_ohne_pfade(str(text))}", file=sys.stderr)
        return 2
    except (EOFError, struct.error, zlib.error):
        print("Abgelehnt: Quelldatei beschädigt oder unvollständig", file=sys.stderr)
        return 2
    except (OSError, RuntimeError) as exc:
        print(f"Wolke aus Mesh abgebrochen: {_ohne_pfade(str(exc))}", file=sys.stderr)
        return 1
    if cloud_of(m)["provenance"]["derivedFrom"]["farbe"] == "keine":
        print("Hinweis: Mesh ohne Vertexfarben — Wolke ohne Farbe", file=sys.stderr)
    print(json.dumps(m, ensure_ascii=False, indent=2))
    return 0


def _pdal_lizenzen(a: argparse.Namespace) -> int:
    from .pdal_lizenzen import LizenzFehler, schreibe

    try:
        anzahl = schreibe(a.lock, a.quellen, a.cache, a.ausgabe)
    except LizenzFehler as exc:
        print(f"PDAL-Lizenzen: {exc}", file=sys.stderr)
        return 1
    print(f"PDAL-Lizenzen: {anzahl} Pakete", file=sys.stderr)
    return 0


def main(argv: list[str] | None = None) -> int:
    a = _build_parser().parse_args(argv)

    if a.cmd == "kacheln":
        from .kacheln import kacheln
        try:
            cache_bytes = a.textur_cache_gib * 1024**3
            if not math.isfinite(cache_bytes) or cache_bytes < 0:
                raise ValueError("--textur-cache-gib benötigt eine endliche Zahl ab 0")
            kachel_result = kacheln(a.eingabe, a.ausgabe, max_dreiecke=a.max_dreiecke,
                                    blatt_dreiecke=a.blatt_dreiecke, crs=a.crs, hoehe=a.hoehe,
                                    packen=a.packen, blatt_texel=a.blatt_texel,
                                    textur_cache_bytes=int(cache_bytes), jobs=a.jobs,
                                    umrechnen=(a.quell_hoehensystem, a.ziel_hoehensystem),
                                    lage_von=a.lage_von, ohne_lage=a.ohne_lage,
                                    quellrahmen=a.quellrahmen,
                                    lokal=a.lokal, auslagern_ab=a.auslagern_ab,
                                    arbeitsordner=a.arbeitsordner,
                                    float32_zulassen=a.float32_zulassen)
        except (ValueError, OSError, RuntimeError) as exc:
            print(str(exc), file=sys.stderr)
            return 1
        print(json.dumps(kachel_result, ensure_ascii=False, indent=2))
        return 0

    if a.cmd == "add-kacheln":
        from .kacheln.einhaengen import add_kacheln
        try:
            ergebnis = add_kacheln(a.kachel_pkg, a.ziel_pkg, a.ebene_id, titel=a.titel,
                                   rahmen_erklaert=a.rahmen_erklaert)
        except (ValueError, OSError, KeyError, StopIteration) as exc:
            print(f"add-kacheln abgebrochen: {exc}", file=sys.stderr)
            return 1
        print(json.dumps(ergebnis, ensure_ascii=False, indent=2))
        return 0

    if a.cmd == "add-splats":
        from .splat_convert import add_splats
        try:
            splat_result = add_splats(a.source, a.pkg, same_frame=a.same_frame, colmap=a.colmap,
                                cameras=a.kameras, crs=a.crs,
                                hoehe=(a.quell_hoehensystem, a.ziel_hoehensystem),
                                limits_mm=tuple(a.rahmen_grenze), camera_limit_mm=a.kamera_grenze,
                                initial=a.startebene, output_format=a.ausgabeformat,
                                start_cameras=a.startkameras, build_lod=a.build_lod,
                                quellrahmen=a.quellrahmen,
                                max_scale_m=a.rahmen_splatgroesse, titel=a.titel,
                                splat_qualitaet=a.splat_qualitaet)
            print(json.dumps(splat_result, ensure_ascii=False, indent=2))
            return 0
        except (ValueError, OSError, KeyError) as exc:
            print(str(exc), file=sys.stderr)
            return 1

    if a.cmd == "mobilstufe":
        return _mobilstufe(a)

    if a.cmd == "pdal-lizenzen":
        return _pdal_lizenzen(a)

    if a.cmd == "neu-ohne-wolke":
        return _neu_ohne_wolke(a)

    if a.cmd in ("ansicht2d-hinzufuegen", "ansicht2d-pruefen"):
        return _ansicht2d(a)

    if a.cmd == "wolke-aus-mesh":
        return _wolke_aus_mesh(a)

    if a.cmd == "verify":
        from .neu_ohne_wolke import ist_splat_paket_ohne_wolke, verify_splats
        if ist_splat_paket_ohne_wolke(a.pkg):
            try:
                splat_rep = verify_splats(a.e57, a.pkg)
            except (OSError, ValueError, KeyError, StopIteration, EOFError, struct.error,
                    zlib.error) as exc:
                print(f"Splat-Prüfung abgebrochen: {_ohne_pfade(str(exc))}", file=sys.stderr)
                return 2
            print(json.dumps(splat_rep, ensure_ascii=False, indent=2))
            return 0 if splat_rep["ok"] else 1

    if a.cmd in ("convert", "add", "verify"):
        from .mesh_source import is_mesh
        try:
            mesh_input = is_mesh(a.e57)
            if a.cmd == "add" and not mesh_input:
                raise ValueError("add unterstützt in dieser Scheibe nur Meshes")
            if a.cmd == "verify" and not mesh_input and a.ebene is not None:
                raise ValueError("--ebene gilt nur für Mesh-Quellen")
            if mesh_input:
                from .mesh_convert import add_mesh, convert_mesh
                from .mesh_verify import verify_mesh
                if a.cmd == "verify":
                    report = verify_mesh(a.e57, a.pkg, ebene=a.ebene,
                                         float32_zulassen=a.float32_zulassen)
                    manifest = read_manifest(a.pkg)
                    # verify.ok an genau der geprüften Ebene vermerken.
                    layer = next(lay for lay in manifest["layers"]
                                 if lay["kind"] in ("mesh", "mesh-tiles")
                                 and lay["id"] == report["ebene"])
                    layer.setdefault("verify", {})["ok"] = report["ok"]
                    write_manifest(a.pkg, manifest)
                    print(json.dumps(report, ensure_ascii=False, indent=2))
                    return 0 if report["ok"] else 2
                # --titel ist bei convert eine Punktoption, bei add der Name der Mesh-Ebene.
                punktoptionen = ("max_points", "columns", "ausduennen", "mode", "verschiebung",
                                 "transformation") + (() if a.cmd == "add" else ("titel",))
                if any(getattr(a, k, None) is not None for k in punktoptionen):
                    raise ValueError("Punktoptionen sind bei Meshes nicht zulässig")
                options = dict(crs=a.crs, unit=a.unit, up=a.up,
                               dreiecke=a.dreiecke, vorschau_dreiecke=a.vorschau_dreiecke,
                               mobil_dreiecke=a.mobil_dreiecke, toleranz=a.toleranz,
                               hoehe=(a.quell_hoehensystem, a.ziel_hoehensystem),
                               float32_zulassen=a.float32_zulassen)
                if a.cmd == "add" and (a.planmodell or a.rahmen_erklaert is not None):
                    print(json.dumps(_add_planmodell(a, options), ensure_ascii=False, indent=2))
                    return 0
                if a.cmd == "add" and (a.planfarbe is not None or a.deckkraft is not None):
                    raise ValueError("--planfarbe und --deckkraft nur mit --planmodell")
                mesh_result = (add_mesh(a.e57, a.pkg, same_frame=a.same_frame,
                                        rahmen_grenzen=_rahmen_grenze(a.rahmen_grenze),
                                        rahmen_ohne_klassen=_klassen(a.rahmen_ohne_klassen),
                                        ausdehnung_toleranz=a.ausdehnung_toleranz,
                                        quellrahmen=a.quellrahmen,
                                        ebene=a.ebene_id or "mesh", titel=a.titel,
                                        **options)
                          if a.cmd == "add" else convert_mesh(a.e57, a.pkg, **options))
                print(json.dumps(mesh_result, ensure_ascii=False, indent=2))
                return 0
        except (OSError, ValueError, RuntimeError, KeyError) as exc:
            print(f"Mesh-Import/Prüfung abgebrochen: {exc}", file=sys.stderr)
            return 1

    if a.cmd == "anhang-bereinigen":
        from .anhang import Abgelehnt, bereinigen

        try:
            print(json.dumps(bereinigen(a.ein, a.aus)))
        except Abgelehnt as exc:
            print(f"Abgelehnt: {exc}", file=sys.stderr)
            return 2
        return 0

    if a.cmd == "inventory":
        json.dump(inventory_to_json(read_inventory(a.e57)), sys.stdout, indent=2)
        return 0

    if a.cmd == "panos-kameras":
        try:
            levels = tuple(int(x) for x in a.levels.split(","))
            report = import_kameras(a.kameras, a.pkg, levels, a.hoehensystem, a.anonymisiert)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            print(f"Panorama-Import abgebrochen: {exc}", file=sys.stderr)
            return 1
        json.dump(report, sys.stdout, ensure_ascii=False, indent=2)
        print()
        return 0

    if a.cmd == "fotos-kameras":
        try:
            max_kante = None if a.max_kante == "voll" else int(a.max_kante)
            if max_kante is not None and max_kante < 64:
                raise ValueError("--max-kante muss ≥ 64 oder 'voll' sein")
            if a.prozesse < 1:
                raise ValueError("--prozesse muss ≥ 1 sein")
            report = import_fotos(
                a.kameras,
                a.pkg,
                max_kante=max_kante,
                gruppen=a.gruppe,
                rahmen_toleranz=a.rahmen_toleranz,
                prozesse=a.prozesse,
                height_system=a.hoehensystem,
                exif_drehung_ignorieren=a.exif_drehung_ignorieren,
                rueckprojektion_grenze=a.rueckprojektion_grenze,
            )
        except (OSError, ValueError, KeyError, TypeError) as exc:
            print(f"Foto-Import abgebrochen: {exc}", file=sys.stderr)
            return 1
        json.dump(report, sys.stdout, ensure_ascii=False, indent=2)
        print()
        return 0

    if a.cmd in ("fotos-colmap", "fotos-odm"):
        from .fotos_sfm import read_colmap, read_odm

        try:
            max_kante = None if a.max_kante == "voll" else int(a.max_kante)
            if max_kante is not None and max_kante < 64:
                raise ValueError("--max-kante muss ≥ 64 oder 'voll' sein")
            if a.prozesse < 1:
                raise ValueError("--prozesse muss ≥ 1 sein")
            if a.cmd == "fotos-colmap":
                versatz = [float(x) for x in a.versatz.split(",")]
                if len(versatz) != 3 or not all(math.isfinite(x) for x in versatz):
                    raise ValueError("--versatz braucht drei Zahlen E,N,H")
                export = read_colmap(
                    a.modell,
                    a.bilder,
                    epsg=a.epsg,
                    vertical_datum=a.hoehensystem,
                    versatz=(versatz[0], versatz[1], versatz[2]),
                )
                quelle = {"source": "colmap", "model": a.modell.name}
            else:
                export = read_odm(a.projekt, vertical_datum=a.hoehensystem)
                quelle = {"source": "opendronemap"}
            report = importiere_export(
                export,
                a.pkg,
                quelle=quelle,
                max_kante=max_kante,
                gruppen=a.gruppe,
                rahmen_toleranz=a.rahmen_toleranz,
                prozesse=a.prozesse,
                height_system=a.hoehensystem,
                rueckprojektion_grenze=a.rueckprojektion_grenze,
            )
        except (OSError, ValueError, KeyError, TypeError) as exc:
            print(f"Foto-Import abgebrochen: {exc}", file=sys.stderr)
            return 1
        json.dump(report, sys.stdout, ensure_ascii=False, indent=2)
        print()
        return 0

    if a.cmd == "genauigkeit":
        from .genauigkeit import importiere

        try:
            acc = importiere(a.pkg, a.datei, bericht=a.bericht, ebenen=a.ebene)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            print(f"Genauigkeit-Import abgebrochen: {exc}", file=sys.stderr)
            return 1
        json.dump(acc, sys.stdout, ensure_ascii=False, indent=2)
        print()
        return 0

    if a.cmd == "fotos-pruefen":
        try:
            pruefung = pruefe_fotos_paket(a.pkg)
        except ValueError as exc:
            print(f"Fotos-Prüfung abgebrochen: {exc}", file=sys.stderr)
            return 1
        json.dump(pruefung, sys.stdout, ensure_ascii=False, indent=2)
        print()
        return 0 if pruefung["ok"] else 1

    if a.cmd == "start-sichtbar":
        return _start_sichtbar(a)

    if a.cmd == "migrate":
        try:
            result = migrate(a.pkg)
        except FileExistsError:
            print(
                "project.v1.json existiert schon – Migration abgebrochen, nichts verändert",  # noqa: RUF001
                file=sys.stderr,
            )
            return 1
        except (ValueError, KeyError) as exc:
            print(f"Migration abgebrochen: {exc}", file=sys.stderr)
            return 1
        print(result)
        return 0

    # Fortschritt geht bewusst nach stderr — stdout bleibt für den JSON-Report
    # (verify/build) maschinenlesbar (`scanview-import build ... | jq .ok`). Jede Phase
    # bekommt eine eigene Wanduhrzeit (nicht nur `conversion.seconds`, das nur die
    # Docker-Laufzeit misst und z. B. den SHA-256 der Quelle danach — Teil des
    # project.json-Manifestaufbaus in convert() — nicht einschließt).
    phases: dict[str, float] = {}

    if a.cmd in ("convert", "build"):
        mode = _resolve_mode(a)
        print(f"[convert] Start ({mode}) …", file=sys.stderr, flush=True)
        t0 = time.monotonic()
        extra: dict[str, Any] = {}
        if a.float32_zulassen:
            extra["float32_zulassen"] = True
        if a.rgb_8bit:
            extra["rgb_8bit"] = True
        if a.unit is not None:
            extra["unit"] = a.unit
        if a.up is not None and a.up != "z":
            extra["up"] = a.up
        if a.columns is not None:
            extra["columns"] = a.columns
        if a.ausduennen is not None:
            extra["ausduennen"] = a.ausduennen
        try:
            hoehe = hoehen.festlegen(a.quell_hoehensystem, a.ziel_hoehensystem)
            if hoehe[0] is not None:
                extra["hoehe"] = hoehe
            if (lage_angabe := _lage(a)) is not None:
                extra["lage"] = lage_angabe
            if a.cmd == "build" and a.e57.suffix.lower() != ".e57":
                raise ValueError("build benötigt E57-Scans; Punktformate mit convert importieren")
            titel = _convert_titel(getattr(a, "titel", None))
            manifest = convert(a.e57, a.pkg, a.crs, a.max_points, mode, **extra)
            if titel is not None:
                manifest["title"] = titel
                write_manifest(a.pkg, manifest)
        except ValueError as exc:
            # Eingabe abgelehnt: letzte Zeile ohne Pfade (der Import-Worker gibt sie an Mensch
            # und Agent weiter, wie bei neu-ohne-wolke).
            print(f"Punktimport abgebrochen: {exc}", file=sys.stderr)
            print(f"Abgelehnt: {_ohne_pfade(str(exc))}", file=sys.stderr)
            return 1
        except (OSError, RuntimeError) as exc:
            print(f"Punktimport abgebrochen: {exc}", file=sys.stderr)
            return 1
        wall = time.monotonic() - t0
        phases["convert"] = wall
        conv = manifest.get("conversion", {})
        print(
            f"[convert] fertig nach {wall:.1f}s (Wanduhr) — mode={conv.get('mode')} "
            f"dockerSeconds={conv.get('seconds')} containerPeakRssMb={conv.get('peakRssMb')}",
            file=sys.stderr,
            flush=True,
        )

    if a.cmd in ("panos", "build"):
        levels = tuple(int(x) for x in a.levels.split(","))
        print("[panos] Start …", file=sys.stderr, flush=True)
        t0 = time.monotonic()
        build_panos(a.e57, a.pkg, levels)
        phases["panos"] = time.monotonic() - t0
        print(f"[panos] fertig nach {phases['panos']:.1f}s", file=sys.stderr, flush=True)

    # convert schreibt die Draufsicht gleich mit: ohne sie fehlt sie bei LAS/LAZ-Paketen, für die
    # es kein build gibt (build verlangt E57).
    if a.cmd in ("overview", "build", "convert"):
        print("[overview] Start …", file=sys.stderr, flush=True)
        t0 = time.monotonic()
        res = build_overview(a.pkg, a.pixel_m, a.max_px, a.z_max, a.bild, a.bild_crs)
        phases["overview"] = time.monotonic() - t0
        with_ground = sum(v is not None for v in res["groundZ"].values())
        print(
            f"[overview] fertig nach {phases['overview']:.1f}s — topview "
            f"{res['topview']['widthPx']}x{res['topview']['heightPx']} px, "
            f"groundZ {with_ground}/{len(res['groundZ'])}",
            file=sys.stderr,
            flush=True,
        )

    if a.cmd in ("verify", "build"):
        print("[verify] Start …", file=sys.stderr, flush=True)
        t0 = time.monotonic()
        try:
            rep: dict[str, Any] = verify(a.e57, a.pkg, a.samples, **(
                {"float32_zulassen": True} if a.float32_zulassen else {}))
        except BaseException:
            # Abgebrochenes verify bestätigt die Scan-Zuordnung ebenso wenig (Review 12c).
            if a.cmd == "build":
                _withdraw_unverified_point_source(a.pkg, {})
            raise
        phases["verify"] = time.monotonic() - t0
        print(f"[verify] fertig nach {phases['verify']:.1f}s", file=sys.stderr, flush=True)
        # verify() schreibt den Report, bevor seine eigene Dauer feststeht — Zeiten und
        # Host-Peak werden deshalb hier ergänzt und der Report neu geschrieben (I1).
        rep["host"] = _host_block(phases)
        (a.pkg / REPORT_NAME).write_text(json.dumps(rep, indent=2, allow_nan=False))
        _record_verify_report(a.pkg, rep)
        if a.cmd == "build":
            _withdraw_unverified_point_source(a.pkg, rep)
        print(json.dumps({k: rep[k] for k in _REPORT_KEYS}, indent=2))
        truncated = a.cmd == "build" and getattr(a, "max_points", None) is not None
        if not rep["ok"] and truncated:
            print(
                "Hinweis: --max-points liefert ein unvollständiges Paket; verify vergleicht "
                "gegen die volle Quelle und schlägt bei einer Kürzung erwartungsgemäß fehl "
                "(ok=False ist hier erwartet) — Exit-Code trotzdem 0.",
                file=sys.stderr,
            )
            return 0
        return 0 if rep["ok"] else 2

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
