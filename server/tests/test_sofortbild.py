"""Paketfreigabe der Vorschau ohne HTTP/TestClient; nur synthetische Dateien."""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

import pytest

from scanview_server import teilen
from scanview_server.teilen import gast_paket


@pytest.mark.parametrize("quelle", ["docstring", "sicherheitsarchitektur.md", "paketformat.md"])
def test_vorschau_verantwortung_dokumentiert(quelle: str) -> None:
    text = (teilen.__doc__ or "") if quelle == "docstring" else (
        Path(__file__).resolve().parents[2] / "docs/public" / quelle).read_text()

    def vollstaendig(inhalt: str) -> bool:
        # Zusammenhängende Verantwortungserklärung, nicht bloß Wörter irgendwo im Dokument.
        return re.search(
            r"Betreiber ist\s+verantwortlich[^.;]+"
            r"Gäste verborgenen Panorama-, Foto- oder Ortho-Inhalte",
            inhalt,
        ) is not None and "vorschau.webp" in inhalt

    assert vollstaendig(text)
    assert not vollstaendig(text.replace("Betreiber ist", "Automatik ist"))
    assert not vollstaendig(text.replace("vorschau.webp", "anderes.webp"))


@pytest.mark.parametrize("art", ["datei", "fehlt", "symlink", "verzeichnis"])
def test_vorschau_dateiliste(tmp_path: Path, art: str) -> None:
    (tmp_path / "cloud.copc.laz").write_bytes(b"synthetische Punktwolke")
    (tmp_path / "privat.webp").write_bytes(b"synthetisches privates Bild")
    (tmp_path / "vorschau.webp.bak").write_bytes(b"synthetische Sicherung")
    (tmp_path / "project.json").write_text(json.dumps({
        "schemaVersion": 2, "projectId": "probe", "title": "Testmodell",
        "layers": [{"id": "wolke", "kind": "pointcloud", "url": "cloud.copc.laz"}],
    }))
    bild = tmp_path / "vorschau.webp"
    if art == "datei":
        bild.write_bytes(b"synthetische Vorschau")
    elif art == "symlink":
        bild.symlink_to(tmp_path / "privat.webp")
    elif art == "verzeichnis":
        bild.mkdir()
    paket = gast_paket(tmp_path)
    assert paket is not None
    erwartet = {"cloud.copc.laz", "vorschau.webp"} if art == "datei" else {"cloud.copc.laz"}
    assert paket.dateien == erwartet
    assert "vorschau" not in paket.manifest  # Kein erfundenes Manifestfeld.


@pytest.mark.parametrize("aenderung", [
    "anlegen", "loeschen", "ersetzen", "symlink", "mtime", "groesse",
])
def test_vorschau_aendert_gefuellten_cache(tmp_path: Path, aenderung: str) -> None:
    manifest = tmp_path / "project.json"
    manifest.write_text(json.dumps({
        "schemaVersion": 2, "projectId": "probe",
        "layers": [{"id": "wolke", "kind": "pointcloud", "url": "cloud.copc.laz"}],
    }))
    (tmp_path / "cloud.copc.laz").write_bytes(b"synthetische Punktwolke")
    bild = tmp_path / "vorschau.webp"
    if aenderung != "anlegen":
        bild.write_bytes(b"Vorschau")
    vorher = gast_paket(tmp_path)
    assert vorher is not None
    assert gast_paket(tmp_path) is vorher  # Unverändert wird der Cache wirklich benutzt.
    stand = manifest.stat()
    bildstand = bild.lstat() if bild.exists() else None
    if aenderung == "anlegen":
        bild.write_bytes(b"Vorschau")
    elif aenderung == "loeschen":
        bild.unlink()
    elif aenderung == "symlink":
        privat = tmp_path / "privat.webp"
        privat.write_bytes(b"privat")
        bild.unlink()
        bild.symlink_to(privat)
    elif aenderung == "ersetzen":
        assert bildstand is not None
        ersatz = tmp_path / "ersatz.webp"
        ersatz.write_bytes(b"Neubild!")  # Gleiche Größe und mtime, anderer Inode.
        os.utime(ersatz, ns=(bildstand.st_atime_ns, bildstand.st_mtime_ns))
        ersatz.replace(bild)
        assert bild.stat().st_ino != bildstand.st_ino
        assert bild.stat().st_size == bildstand.st_size
    elif aenderung == "mtime":
        assert bildstand is not None
        os.utime(bild, ns=(bildstand.st_atime_ns, bildstand.st_mtime_ns + 1_000_000))
    else:
        assert bildstand is not None
        bild.write_bytes(b"Groessere synthetische Vorschau")
        os.utime(bild, ns=(bildstand.st_atime_ns, bildstand.st_mtime_ns))
    nachher = gast_paket(tmp_path)
    assert nachher is not None
    assert nachher is not vorher
    assert manifest.stat() == stand  # project.json hat den Cache nicht entwertet.
    erwartet = {"cloud.copc.laz"}
    if aenderung not in {"loeschen", "symlink"}:
        erwartet.add("vorschau.webp")
    assert nachher.dateien == erwartet
    assert gast_paket(tmp_path) is nachher
