"""KTX2 kodieren und für echte UV-Farbprüfung wieder dekodieren (Docker)."""

from __future__ import annotations

import io
import os
import struct
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any, cast

import numpy as np
from PIL import Image

from .pdal_runner import DOCKER_DIR, docker_grenzen, ensure_gebaut, inhalt_tag

# KTX-Werkzeug-Image wie scanview-pdal: Tag = erste 12 Hex der SHA-256 über Dockerfile und Lock
# (`ktx_image_tag()`), gebaut bei Bedarf (`ensure_ktx_image()`). Bleibt ein String-Literal, weil
# die SBOM-Stufe es aus dem Quelltext liest; ein Drift-Test prüft Literal = `ktx_image_tag()`.
KTX_IMAGE = "scanview-meshtools:906fc0141a21"
KTX_DOCKERFILE = DOCKER_DIR / "meshtools.Dockerfile"
KTX_LOCKFILE = DOCKER_DIR / "meshtools.conda-lock.txt"
KTX_MAGIC = b"\xabKTX 20\xbb\r\n\x1a\n"
# Fotogrammetrie-Atlanten (z. B. RealityScan) haben bis 16384 Pixel je Achse, das liegt über
# Pillows Standardgrenze (~179 Mpx). Eigene Grenze wie kacheln/texturen.py, unabhängig vom
# globalen Wert.
MAX_TEXTUR_SEITE = 16384
# Data Format Descriptor (KHR Data Format 1.3, Basic Block): Übertragungsfunktion und Primärfarben.
# Farbtexturen tragen sRGB-kodierte Werte und müssen so gekennzeichnet sein: Verbraucher, die der
# DFD folgen (three.js KTX2Loader setzt colorSpace daraus), dekodieren sonst falsch. Der Viewer
# erzwingt für baseColor ohnehin sRGB (GLTFLoader, siehe web/tests/texturFarbraum.test.ts).
_DFD_TRANSFER = {1: "linear", 2: "srgb"}
_DFD_PRIMAERFARBEN = {0: "unspecified", 1: "bt709"}


def ktx_info(data: bytes) -> dict[str, Any]:
    if not data.startswith(KTX_MAGIC) or len(data) < 80:
        raise ValueError("Ungültige KTX2-Textur")
    _, _, width, height, _, _, _, levels, compression = struct.unpack("<9I", data[12:48])
    dfd_offset, dfd_length = struct.unpack("<2I", data[48:56])
    if dfd_length < 16 or dfd_offset + dfd_length > len(data):
        raise ValueError("KTX2 ohne vollständigen Data Format Descriptor")
    model, primaries, transfer = data[dfd_offset + 12 : dfd_offset + 15]
    encoding = {163: "ktx2-etc1s", 166: "ktx2-uastc"}.get(model)
    if encoding is None:
        raise ValueError(f"KTX2: nicht unterstütztes Farbmodell {model}")
    return {
        "width": width,
        "height": height,
        "levels": levels,
        "encoding": encoding,
        "supercompression": compression,
        "transfer": _DFD_TRANSFER.get(transfer, f"code-{transfer}"),
        "primaries": _DFD_PRIMAERFARBEN.get(primaries, f"code-{primaries}"),
    }


def ktx_image_tag() -> str:
    """Soll-Tag von ``KTX_IMAGE`` aus Dockerfile und Lock."""
    return inhalt_tag("scanview-meshtools", KTX_DOCKERFILE, KTX_LOCKFILE)


def ensure_ktx_image() -> str:
    """Baut ``KTX_IMAGE``, falls es lokal fehlt, und liefert seine Image-ID."""
    return ensure_gebaut(KTX_IMAGE, KTX_DOCKERFILE, KTX_LOCKFILE)


def _run(command: list[str], work: Path) -> dict[str, Any]:
    # Python-Wrapper misst den Kindprozess im Container, wie beim PDAL-Lauf.
    wrapper = (
        "import resource,subprocess,sys; "
        "rc=subprocess.call(sys.argv[1:]); "
        "open('/work/peak','w').write(str(resource.getrusage(resource.RUSAGE_CHILDREN)"
        ".ru_maxrss)); sys.exit(rc)"
    )
    grenzen = docker_grenzen()  # ungültige Grenzen brechen vor jedem docker-Aufruf ab
    # Gestartet wird die geprüfte Image-ID, nicht der Tag (kein Wechsel zwischen Prüfung und Start).
    bild_id = ensure_ktx_image()
    args = [
        "docker",
        "run",
        "--rm",
        "--network",
        "none",
        *grenzen,
        "--user",
        f"{os.getuid()}:{os.getgid()}",
        "--cap-drop",
        "ALL",
        "--security-opt",
        "no-new-privileges",
        "--read-only",
        "--tmpfs",
        "/tmp:rw,nosuid,nodev,size=2g",
        "-v",
        f"{work.resolve()}:/work:rw",
        bild_id,
        "python",
        "-c",
        wrapper,
        *command,
    ]
    t0 = time.monotonic()
    result = subprocess.run(args, capture_output=True, text=True, check=False)
    if result.returncode:
        raise RuntimeError(f"KTX-Prozess fehlgeschlagen: {result.stderr[-2000:]}")
    return {
        "seconds": time.monotonic() - t0,
        "peakRssMb": float((work / "peak").read_text()) / 1024,
        "imageDigest": bild_id,
    }


def decode_texture(texture: Path | bytes) -> Image.Image:
    data = texture.read_bytes() if isinstance(texture, Path) else texture
    if data.startswith(KTX_MAGIC):
        with tempfile.TemporaryDirectory(prefix="mesh-ktx-") as td:
            work = Path(td)
            (work / "input.ktx2").write_bytes(data)
            _run(
                ["ktx", "extract", "--transcode", "rgba8", "/work/input.ktx2", "/work/decoded.png"],
                work,
            )
            return _oeffnen(work / "decoded.png").convert("RGBA")
    return _oeffnen(io.BytesIO(data)).convert("RGBA")


def _oeffnen(fp: Path | io.BytesIO) -> Image.Image:
    previous = Image.MAX_IMAGE_PIXELS
    try:
        Image.MAX_IMAGE_PIXELS = MAX_TEXTUR_SEITE**2
        image = Image.open(fp)
    finally:
        Image.MAX_IMAGE_PIXELS = previous
    if max(image.size) > MAX_TEXTUR_SEITE:
        image.close()
        raise ValueError(f"Textur größer als {MAX_TEXTUR_SEITE} Pixel je Achse: {image.size}")
    return image


def encode_texture(
    texture: Path | bytes, max_px: int, encoding: str,
) -> tuple[bytes, dict[str, Any]]:
    if encoding not in ("uastc", "etc1s"):
        raise ValueError("KTX-Kodierung muss uastc oder etc1s sein")
    image = decode_texture(texture)
    source_size = list(image.size)
    image.thumbnail((max_px, max_px), Image.Resampling.LANCZOS)
    with tempfile.TemporaryDirectory(prefix="mesh-ktx-") as td:
        work = Path(td)
        image.save(work / "input.png")
        codec_options = (
            ["--zcmp", "9", "--uastc_rdo_l", "2", "--uastc_rdo_m"]
            if encoding == "uastc"
            else ["--qlevel", "255"]
        )
        stats = _run(
            [
                "toktx",
                "--t2",
                "--encode",
                encoding,
                "--genmipmap",
                *codec_options,
                "--threads",
                "4",
                "--assign_oetf",
                "srgb",
                "--assign_primaries",
                "bt709",
                "--upper_left_maps_to_s0t0",
                "/work/output.ktx2",
                "/work/input.png",
            ],
            work,
        )
        data = (work / "output.ktx2").read_bytes()
    info = ktx_info(data)
    if max(info["width"], info["height"]) > max_px or info["encoding"] != "ktx2-" + encoding:
        raise RuntimeError("KTX2-Ausgabe verletzt Texturvertrag")
    if (info["transfer"], info["primaries"]) != ("srgb", "bt709"):
        # Ohne sRGB-Kennung dekodieren DFD-treue Verbraucher die sRGB-Werte als linear (zu hell).
        raise RuntimeError(
            f"KTX2-Ausgabe ohne sRGB-Kennung (DFD transfer={info['transfer']}, "
            f"primaries={info['primaries']})"
        )
    return data, {
        **info,
        **stats,
        "sourcePixels": source_size,
        "uastcRdoLambda": 2.0 if encoding == "uastc" else None,
        "zstdLevel": 9 if encoding == "uastc" else None,
    }


def sample_rgb(image: Image.Image, uv: np.ndarray) -> np.ndarray:
    pixels = np.asarray(image.convert("RGB"))
    uv = np.mod(uv, 1)
    x = np.minimum((uv[:, 0] * image.width).astype(int), image.width - 1)
    y = np.minimum((uv[:, 1] * image.height).astype(int), image.height - 1)
    return cast(np.ndarray, pixels[y, x].astype(np.float64))
