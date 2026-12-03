"""2D-Ansichten (Orthofotos und Pläne) als zoombare Kachelpyramide im Paket (experimentell).

Ein Blatt ist ein Rasterbild (PNG, JPEG, TIFF), das der Import in Kacheln zu 256 px zerlegt:
Pläne unter ``ansichten2d/<id>/<z>/<x>/<y>.<format>``, Orthofotos unter
``orthofotos/<id>/<z>/<x>/<y>.<format>``. Der eigene Ordner legt Orthofotos hinter die Freigabe der
Plattform (F20, wie Fotos: Luftbilder können Personen und Kennzeichen zeigen); Pläne bleiben für
jede Projektrolle sichtbar. Die Plattform entscheidet das allein am ersten Pfadsegment.

Das Layout ist **XYZ im Pixelraum** — z = 0 ist die gröbste Stufe (ganzes Bild in höchstens einer
Kachel), die höchste Stufe die volle Auflösung, je Stufe halbiert. OpenLayers liest das ohne
Zusatzbibliothek mit ``ol/source/XYZ`` und einem ``TileGrid`` (``extent [0, -H, W, 0]``, ``origin
[0, 0]``, ``resolutions`` aus dem Deskriptor, ``tileSize 256``) in einer Projektion mit ``units:
'pixels'``. Randkacheln werden auf volle 256 px aufgefüllt (OpenLayers streckt kleinere Kachelbilder
auf die volle Kachel); die Ebene begrenzt der Viewer mit ``extent`` auf das Bild, die Füllung bleibt
unsichtbar.

Warum nicht IIIF Image API Level 0: dessen statische Kachelpfade enthalten Kommas
(``…/0,0,256,256/256,/0/default.jpg``); die Zugriffsprüfung der Plattform (``/api/authz``) lässt
in Paketpfaden nur ``[A-Za-z0-9._/-]`` zu und müsste dafür aufgeweitet werden.

Beschrieben wird jedes Blatt in ``ansichten2d.json`` im Paketwurzelverzeichnis — bewusst **keine**
Ebene in ``project.json``/``layers`` (der 3D-Viewer zeigte sie als „nicht unterstützt“).
``project.json`` bekommt nur einen Hinweis ``views2d: {url, count}``, damit der Viewer weiß, dass
es Blätter gibt; maßgeblich ist der Deskriptor. ``revision`` bleibt unverändert (keine
3D-Geometrie geändert), ``project.json`` wird ohne ``write_manifest`` byte-genau fortgeschrieben.

Schreiben ist atomar: die Kacheln entstehen in ``.ansichten2d-neu-<id>/`` (Punkt am Anfang: weder
``/api/authz`` noch Caddy liefern es aus), werden geprüft, dann per ``os.replace`` an ihren Platz
gelegt; Deskriptor und Hinweis folgen über Temporärdatei + ``os.replace``. Eine vorhandene ID wird
nie überschrieben (Kacheln liegen bis zu einer Stunde im Browser-Zwischenspeicher).

Speicher: PNG und JPEG lassen sich mit Pillow nicht in Streifen dekodieren. Das Bild wird einmal
voll geladen, die volle Stufe geschnitten, dann je Stufe mit ``reduce(2)`` halbiert und die
vorige verworfen — gemessen etwa 1,7-mal der Pixelspeicher des Bildes (8192² RGB: 379 MiB
Spitze). Vor dem Laden prüft der Import Pixelzahl (``MAX_PIXEL``) und, unter Linux, den
verfügbaren Arbeitsspeicher.

Jede Kachel wird aus Pixeln neu kodiert: EXIF, GPS, XMP und Farbprofile der Quelle gelangen nie
ins Paket. Vom Original bleiben nur Format, Größe und SHA-256 (kein Dateiname, kein Pfad).
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from PIL import Image, ImageOps

FORMAT_VERSION = 1
DESKRIPTOR = "ansichten2d.json"
ORDNER = "ansichten2d"
#: Kachelordner je Art im Deskriptor (``kind``); Orthofotos getrennt, siehe Modulkopf.
ORDNER_JE_ART = {"orthophoto": "orthofotos", "plan": ORDNER}
HINWEIS = "views2d"
KACHEL = 256
# 2^30 Pixel (z. B. 32768²): ein Orthofoto mit 1 cm über 300 m x 300 m passt; RGB ≈ 3,2 GB.
MAX_PIXEL = 1 << 30
ARTEN = {"orthofoto": "orthophoto", "plan": "plan"}
FORMATE = ("webp", "jpg")
QUELL_FORMATE = ("PNG", "JPEG", "TIFF")
ID_RE = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")
MAX_TITEL = 120
# Bytes je Pixel und Kanal mal Faktor. Gemessen (8192² RGB-PNG, 192 MiB Pixel): Spitze 379 MiB RSS,
# davon 51 MiB Grundlast, also etwa 1,7-mal das Bild; 2,0 lässt Rand für Dekoder und Kachelpuffer.
_SPEICHER_FAKTOR = 2.0
_BAENDER = {"L": 1, "LA": 2, "RGB": 3, "RGBA": 4}


class Abgelehnt(ValueError):
    """Eingabe abgelehnt; Meldung ohne Pfade (geht an Mensch und Agent)."""


# --- Raster ------------------------------------------------------------------------------------


def stufen(breite: int, hoehe: int, kachel: int = KACHEL) -> int:
    """Anzahl der Stufen: so viele, bis die lange Kante auf z = 0 höchstens eine Kachel füllt."""
    n, lang = 1, max(breite, hoehe)
    while lang > kachel * 2 ** (n - 1):
        n += 1
    return n


def stufen_masse(breite: int, hoehe: int, kachel: int = KACHEL) -> list[tuple[int, int]]:
    """(Breite, Höhe) je Stufe z = 0 … n-1 (wie ``Image.reduce(2)``: aufgerundet)."""
    n = stufen(breite, hoehe, kachel)
    return [(math.ceil(breite / 2 ** (n - 1 - z)), math.ceil(hoehe / 2 ** (n - 1 - z)))
            for z in range(n)]


def kacheln_soll(breite: int, hoehe: int, kachel: int = KACHEL) -> Iterator[tuple[int, int, int]]:
    """Alle (z, x, y), die es für ein Bild dieser Größe geben muss."""
    for z, (b, h) in enumerate(stufen_masse(breite, hoehe, kachel)):
        for y in range(math.ceil(h / kachel)):
            for x in range(math.ceil(b / kachel)):
                yield z, x, y


def aufloesungen(breite: int, hoehe: int, kachel: int = KACHEL) -> list[int]:
    """``resolutions`` für das OpenLayers-``TileGrid`` (Quellpixel je Kachelpixel, z = 0 zuerst)."""
    n = stufen(breite, hoehe, kachel)
    return [2 ** (n - 1 - z) for z in range(n)]


# --- Quelle ------------------------------------------------------------------------------------


def _sha256(pfad: Path) -> str:
    h = hashlib.sha256()
    with pfad.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _verfuegbar_bytes() -> int | None:
    try:
        for zeile in Path("/proc/meminfo").read_text().splitlines():
            if zeile.startswith("MemAvailable:"):
                return int(zeile.split()[1]) * 1024
    except (OSError, ValueError, IndexError):
        return None
    return None


def speicherbedarf(breite: int, hoehe: int, baender: int) -> int:
    return int(breite * hoehe * baender * _SPEICHER_FAKTOR)


def _zielmodus(bild: Image.Image) -> str:
    m = bild.mode
    if m in ("I", "I;16", "I;16B", "I;16L", "I;16N", "F"):
        raise Abgelehnt("nur 8-bit-Bilder (Graustufen, RGB, RGBA); 16-bit/Gleitkomma vorher "
                        "umwandeln")
    if m in ("1", "L"):
        return "L"
    if m == "LA":
        return "LA"
    if m in ("P", "PA"):
        return "RGBA" if (m == "PA" or "transparency" in bild.info) else "RGB"
    if m in ("RGBA", "RGBa"):
        return "RGBA"
    return "RGB"


def _ohne_leeres_alpha(bild: Image.Image) -> Image.Image:
    """Ein Alphakanal, der überall deckend ist, fällt weg (dann kein PNG bei ``jpg``)."""
    if bild.mode not in ("LA", "RGBA"):
        return bild
    if bild.getchannel("A").getextrema() == (255, 255):
        return bild.convert("L" if bild.mode == "LA" else "RGB")
    return bild


def oeffnen(quelle: Path) -> tuple[Image.Image, str]:
    """Bild öffnen, Größe prüfen, laden, Modus vereinheitlichen. Liefert (Bild, Quellformat)."""
    vorher = Image.MAX_IMAGE_PIXELS
    try:
        # Bewusst gesetzt: Pillows Grenze auf unsere eigene, die Prüfung unten greift vorher.
        Image.MAX_IMAGE_PIXELS = MAX_PIXEL
        try:
            roh = Image.open(quelle, formats=list(QUELL_FORMATE))
        except Image.DecompressionBombError as exc:
            raise Abgelehnt(f"Bild größer als {MAX_PIXEL} Pixel") from exc
        except OSError as exc:  # UnidentifiedImageError ist ein OSError
            raise Abgelehnt("kein lesbares PNG-, JPEG- oder TIFF-Bild") from exc
        try:
            fmt = str(roh.format)
            b, h = roh.size
            if b < 1 or h < 1 or b * h > MAX_PIXEL:
                raise Abgelehnt(f"Bild {b}×{h} px liegt über der Grenze von {MAX_PIXEL} Pixeln")  # noqa: RUF001 (Malzeichen im Nutzertext)
            ziel = _zielmodus(roh)
            bedarf = speicherbedarf(b, h, _BAENDER[ziel])
            frei = _verfuegbar_bytes()
            if frei is not None and bedarf > frei:
                raise Abgelehnt(f"zu wenig Arbeitsspeicher: etwa {bedarf // 2**20} MiB nötig, "
                                f"{frei // 2**20} MiB verfügbar")
            # Mehrseitiges TIFF (z. B. mit Übersichten): die erste Seite ist die volle Auflösung.
            roh.seek(0)
            roh.load()
            if fmt == "JPEG":
                ImageOps.exif_transpose(roh, in_place=True)
            # Kein copy(): das Bild liegt nur einmal im Speicher, außer der Modus muss wechseln.
            bild = roh if roh.mode == ziel else roh.convert(ziel)
        except Abgelehnt:
            roh.close()
            raise
        except (OSError, ValueError, SyntaxError, EOFError) as exc:
            roh.close()
            raise Abgelehnt("Bilddaten beschädigt oder Kompression nicht unterstützt") from exc
        if bild is not roh:
            roh.close()
    finally:
        Image.MAX_IMAGE_PIXELS = vorher
    return _ohne_leeres_alpha(bild), fmt


# --- Kacheln -----------------------------------------------------------------------------------


def _endung(fmt: str, modus: str) -> str:
    if fmt == "jpg" and modus in ("LA", "RGBA"):
        return "png"
    return fmt


def _speichern(kachel: Image.Image, pfad: Path, endung: str, qualitaet: int) -> None:
    # Neues Bild aus Pixeln, ohne exif/icc_profile/Kommentare der Quelle.
    if endung == "webp":
        if kachel.mode in ("L", "LA"):
            kachel = kachel.convert("RGBA" if kachel.mode == "LA" else "RGB")
        kachel.save(pfad, "WEBP", quality=qualitaet, method=4)
    elif endung == "jpg":
        kachel.save(pfad, "JPEG", quality=qualitaet)
    else:
        kachel.save(pfad, "PNG", optimize=False)


_FUELLUNG: dict[str, int | tuple[int, ...]] = {
    "L": 255, "LA": (255, 0), "RGB": (255, 255, 255), "RGBA": (0, 0, 0, 0)}


def _fuellung(modus: str) -> int | tuple[int, ...]:
    return _FUELLUNG[modus]


def schreibe_kacheln(bild: Image.Image, ziel: Path, fmt: str, qualitaet: int) -> dict[str, Any]:
    """Pyramide nach ``ziel`` schreiben (volle Stufe zuerst, je Stufe ``reduce(2)``)."""
    breite, hoehe = bild.size
    n = stufen(breite, hoehe)
    endung = _endung(fmt, bild.mode)
    anzahl = 0
    groesse = 0
    stufe = bild
    for z in range(n - 1, -1, -1):
        b, h = stufe.size
        for y in range(math.ceil(h / KACHEL)):
            for x in range(math.ceil(b / KACHEL)):
                box = (x * KACHEL, y * KACHEL, min(b, (x + 1) * KACHEL), min(h, (y + 1) * KACHEL))
                teil = stufe.crop(box)
                if teil.size != (KACHEL, KACHEL):
                    voll = Image.new(stufe.mode, (KACHEL, KACHEL), _fuellung(stufe.mode))
                    voll.paste(teil, (0, 0))
                    teil = voll
                pfad = ziel / str(z) / str(x) / f"{y}.{endung}"
                pfad.parent.mkdir(parents=True, exist_ok=True)
                _speichern(teil, pfad, endung, qualitaet)
                anzahl += 1
                groesse += pfad.stat().st_size
        if z > 0:
            naechste = stufe.reduce(2)
            if stufe is not bild:
                stufe.close()
            stufe = naechste
    return {"endung": endung, "anzahl": anzahl, "groesse": groesse}


# --- Deskriptor --------------------------------------------------------------------------------


def lies_deskriptor(pkg: Path) -> dict[str, Any]:
    pfad = pkg / DESKRIPTOR
    if not pfad.exists():
        return {"formatVersion": FORMAT_VERSION, "views": []}
    if pfad.is_symlink() or not pfad.is_file():
        raise Abgelehnt(f"{DESKRIPTOR} ist keine reguläre Datei")
    try:
        d = json.loads(pfad.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise Abgelehnt(f"{DESKRIPTOR} nicht lesbar") from exc
    if (not isinstance(d, dict) or d.get("formatVersion") != FORMAT_VERSION
            or not isinstance(d.get("views"), list)):
        raise Abgelehnt(f"{DESKRIPTOR}: formatVersion {FORMAT_VERSION} mit views[] erwartet")
    return d


def _atomar_schreiben(pfad: Path, text: str) -> None:
    tmp = pfad.with_name(f".{pfad.name}.neu")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, pfad)


def _masstab(px_pro_m: float | None, massstab: str | None,
             dpi: float | None) -> tuple[float | None, dict[str, float] | None]:
    if px_pro_m is not None and (massstab is not None or dpi is not None):
        raise Abgelehnt("entweder --px-pro-m oder --massstab mit --dpi, nicht beides")
    if px_pro_m is not None:
        if not math.isfinite(px_pro_m) or px_pro_m <= 0:
            raise Abgelehnt("--px-pro-m muss eine positive Zahl sein")
        return px_pro_m, None
    if massstab is None and dpi is None:
        return None, None
    if massstab is None or dpi is None:
        raise Abgelehnt("--massstab und --dpi nur zusammen")
    m = re.fullmatch(r"1:([0-9]+(?:\.[0-9]+)?)", massstab.strip())
    if m is None or float(m.group(1)) <= 0:
        raise Abgelehnt("--massstab in der Form 1:N, z. B. 1:500")
    if not math.isfinite(dpi) or not 0 < dpi <= 10000:
        raise Abgelehnt("--dpi muss zwischen 0 und 10000 liegen")
    n = float(m.group(1))
    # Papierpixel je Meter = dpi / 0,0254; ein Meter in der Natur ist 1/N Meter auf dem Papier.
    return dpi / 0.0254 / n, {"denominator": n, "dpi": dpi}


def _hinweis_schreiben(pkg: Path, anzahl: int) -> None:
    """``views2d`` in project.json setzen, sonst nichts ändern (auch nicht revision/undulation).
    Format wie ``manifest_io.write_manifest`` (indent 2, ASCII, allow_nan=False)."""
    pfad = pkg / "project.json"
    m = json.loads(pfad.read_text())
    m[HINWEIS] = {"url": DESKRIPTOR, "count": anzahl}
    _atomar_schreiben(pfad, json.dumps(m, indent=2, allow_nan=False))


def _id_aus_titel(titel: str, vorhanden: set[str]) -> str:
    basis = re.sub(r"[^a-z0-9]+", "-", titel.lower()).strip("-")[:56] or "blatt"
    if not basis[0].isalnum():
        basis = "blatt-" + basis
    kandidat, i = basis, 2
    while kandidat in vorhanden:
        kandidat, i = f"{basis}-{i}", i + 1
    return kandidat


def hinzufuegen(quelle: Path, pkg: Path, *, titel: str, art: str, px_pro_m: float | None = None,
                massstab: str | None = None, dpi: float | None = None, id_: str | None = None,
                fmt: str = "webp", qualitaet: int = 85) -> dict[str, Any]:
    """Blatt ins Paket; liefert den neuen Eintrag aus ``ansichten2d.json``."""
    titel = titel.strip()
    if not 0 < len(titel) <= MAX_TITEL or not titel.isprintable():
        raise Abgelehnt(f"Titel muss 1 bis {MAX_TITEL} druckbare Zeichen haben")
    if art not in ARTEN:
        raise Abgelehnt("--art orthofoto oder plan")
    if fmt not in FORMATE:
        raise Abgelehnt("--format webp oder jpg")
    if not 1 <= qualitaet <= 100:
        raise Abgelehnt("--qualitaet zwischen 1 und 100")
    pxm, skala = _masstab(px_pro_m, massstab, dpi)
    manifest = pkg / "project.json"
    if not manifest.is_file():
        raise Abgelehnt("Paket ohne project.json")
    if json.loads(manifest.read_text()).get("schemaVersion") != 2:
        raise Abgelehnt("project.json ist kein Schema-2-Paket (erst migrieren)")
    if not quelle.is_file():
        raise Abgelehnt("Quellbild fehlt")
    d = lies_deskriptor(pkg)
    vorhanden = {str(v.get("id")) for v in d["views"] if isinstance(v, dict)}
    blatt_id = id_ if id_ is not None else _id_aus_titel(titel, vorhanden)
    if not ID_RE.fullmatch(blatt_id):
        raise Abgelehnt("--id: 1 bis 64 Zeichen a-z, 0-9, _ und -, Anfang Buchstabe oder Ziffer")
    if blatt_id in vorhanden or any((pkg / o / blatt_id).exists()
                                    for o in ORDNER_JE_ART.values()):
        raise Abgelehnt(f"Blatt {blatt_id} gibt es schon (nie überschrieben; neue --id wählen)")

    ziel_ordner = ORDNER_JE_ART[ARTEN[art]]
    bild, quell_fmt = oeffnen(quelle)
    breite, hoehe = bild.size
    arbeit = pkg / f".{ORDNER}-neu-{blatt_id}"
    if arbeit.exists():
        shutil.rmtree(arbeit)
    try:
        ergebnis = schreibe_kacheln(bild, arbeit, fmt, qualitaet)
        bild.close()
        eintrag: dict[str, Any] = {
            "id": blatt_id, "title": titel, "kind": ARTEN[art],
            "path": f"{ziel_ordner}/{blatt_id}/",
            "tiles": {
                "scheme": "xyz-pixel",
                "url": f"{ziel_ordner}/{blatt_id}/{{z}}/{{x}}/{{y}}.{ergebnis['endung']}",
                "format": ergebnis["endung"], "tileSizePx": KACHEL,
                "levels": stufen(breite, hoehe), "resolutions": aufloesungen(breite, hoehe),
                "z0": "coarsest", "edgePadded": True,
                "count": ergebnis["anzahl"], "sizeBytes": ergebnis["groesse"],
            },
            "widthPx": breite, "heightPx": hoehe,
            "pxPerM": pxm, "scale": skala,
            "source": {"format": quell_fmt, "sizeBytes": quelle.stat().st_size,
                       "sha256": _sha256(quelle)},
            "georef": None,
        }
        fehler = pruefe_blatt(arbeit, eintrag)
        if fehler:
            raise Abgelehnt("Prüfung der Kacheln fehlgeschlagen: " + "; ".join(fehler[:3]))
        (pkg / ziel_ordner).mkdir(exist_ok=True)
        os.replace(arbeit, pkg / ziel_ordner / blatt_id)
    except BaseException:
        shutil.rmtree(arbeit, ignore_errors=True)
        raise
    d["views"].append(eintrag)
    _atomar_schreiben(pkg / DESKRIPTOR, json.dumps(d, indent=2, ensure_ascii=False,
                                                   allow_nan=False))
    _hinweis_schreiben(pkg, len(d["views"]))
    return eintrag


# --- Prüfung -----------------------------------------------------------------------------------


def pruefe_blatt(ordner: Path, v: dict[str, Any]) -> list[str]:
    """Kachelzahl, Pfade, Größen und Format eines Blatts gegen seinen Eintrag."""
    t = v.get("tiles") or {}
    b, h, endung = v.get("widthPx"), v.get("heightPx"), t.get("format")
    if not (isinstance(b, int) and isinstance(h, int) and b > 0 and h > 0):
        return ["widthPx/heightPx ungültig"]
    if endung not in ("webp", "jpg", "png") or t.get("tileSizePx") != KACHEL:
        return ["tiles.format/tileSizePx ungültig"]
    fehler: list[str] = []
    if t.get("levels") != stufen(b, h) or t.get("resolutions") != aufloesungen(b, h):
        fehler.append("levels/resolutions passen nicht zur Bildgröße")
    soll = {f"{z}/{x}/{y}.{endung}" for z, x, y in kacheln_soll(b, h)}
    ist: set[str] = set()
    groesse = 0
    pil_fmt = {"webp": "WEBP", "jpg": "JPEG", "png": "PNG"}[endung]
    for wurzel, ordner_namen, dateien in os.walk(ordner, followlinks=False):
        for name in ordner_namen + dateien:
            if (Path(wurzel) / name).is_symlink():
                fehler.append(f"Symlink {name}")
        for name in dateien:
            p = Path(wurzel) / name
            rel = p.relative_to(ordner).as_posix()
            ist.add(rel)
            if rel not in soll:
                continue
            groesse += p.stat().st_size
            try:
                with Image.open(p, formats=[pil_fmt]) as k:
                    if k.size != (KACHEL, KACHEL):
                        fehler.append(f"Kachel {rel}: {k.size[0]}×{k.size[1]} statt {KACHEL}")  # noqa: RUF001 (Malzeichen)
            except OSError:
                fehler.append(f"Kachel {rel}: kein {pil_fmt}")
    if fehlt := sorted(soll - ist):
        fehler.append(f"{len(fehlt)} Kacheln fehlen, z. B. {fehlt[0]}")
    if fremd := sorted(ist - soll):
        fehler.append(f"{len(fremd)} unerwartete Dateien, z. B. {fremd[0]}")
    if t.get("count") != len(soll):
        fehler.append(f"tiles.count {t.get('count')} statt {len(soll)}")
    if not fremd and t.get("sizeBytes") != groesse:
        fehler.append(f"tiles.sizeBytes {t.get('sizeBytes')} statt {groesse}")
    return fehler


def pruefe(pkg: Path) -> dict[str, Any]:
    """Alle Blätter eines Pakets prüfen (``ansicht2d-pruefen``)."""
    d = lies_deskriptor(pkg)
    ergebnisse = []
    ids: set[str] = set()
    for v in d["views"]:
        vid = v.get("id") if isinstance(v, dict) else None
        if not isinstance(vid, str) or not ID_RE.fullmatch(vid):
            ergebnisse.append({"id": vid, "ok": False, "fehler": ["id ungültig"]})
            continue
        f: list[str] = []
        if vid in ids:
            f.append("id doppelt")
        ids.add(vid)
        o = ORDNER_JE_ART.get(str(v.get("kind")))
        if o is None or v.get("path") != f"{o}/{vid}/":
            f.append("path/kind ungültig")
        ordner = pkg / (o or ORDNER) / vid
        if ordner.is_symlink() or not ordner.is_dir():
            f.append("Kachelordner fehlt")
        else:
            f += pruefe_blatt(ordner, v)
        ergebnisse.append({"id": vid, "ok": not f, "fehler": f,
                           "kacheln": (v.get("tiles") or {}).get("count")})
    # Reste: Kachelordner ohne Eintrag (z. B. Abbruch vor dem Deskriptor) und Arbeitsordner.
    rest: list[str] = []
    for art, o in ORDNER_JE_ART.items():
        if (pkg / o).is_dir():
            eigene = {str(v.get("id")) for v in d["views"]
                      if isinstance(v, dict) and v.get("kind") == art}
            rest += [f"{o}/{p.name}/ ohne Eintrag in {DESKRIPTOR}"
                     for p in sorted((pkg / o).iterdir()) if p.name not in eigene]
    rest += [f"Arbeitsordner {p.name}/ liegt noch im Paket"
             for p in sorted(pkg.glob(f".{ORDNER}-neu-*"))]
    if rest:
        ergebnisse.append({"id": None, "ok": False, "fehler": rest})
    try:
        hinweis = json.loads((pkg / "project.json").read_text()).get(HINWEIS)
    except (OSError, ValueError):
        hinweis = None
    hinweis_ok = (hinweis is None and not d["views"]) or (
        isinstance(hinweis, dict) and hinweis.get("url") == DESKRIPTOR
        and hinweis.get("count") == len(d["views"]))
    if not hinweis_ok:
        ergebnisse.append({"id": None, "ok": False,
                           "fehler": [f"project.json {HINWEIS} passt nicht zu {DESKRIPTOR}"]})
    return {"ok": all(e["ok"] for e in ergebnisse), "ansichten": ergebnisse}
