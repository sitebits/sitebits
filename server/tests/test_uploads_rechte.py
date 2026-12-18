"""Upload unter RestrictSUIDSGID und UMask=0077 mit echter ACL-Vererbung."""

from __future__ import annotations

import errno
import hashlib
import os
import stat
import subprocess
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from uploadwelt import GLB, Welt, baue_welt

from scanview_server import db
from scanview_server import uploads as U


@pytest.fixture
def umgebung(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Welt]:
    yield from baue_welt(tmp_path, monkeypatch)


def _restrictsuidsgid(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    chmod, fchmod = os.chmod, os.fchmod
    dateimodi = []

    def beschraenktes_chmod(pfad: Any, modus: int, **kwargs: Any) -> None:
        if modus & (stat.S_ISUID | stat.S_ISGID):
            raise PermissionError(errno.EPERM, "RestrictSUIDSGID")
        chmod(pfad, modus, **kwargs)

    def beschraenktes_fchmod(fd: int, modus: int) -> None:
        if modus & (stat.S_ISUID | stat.S_ISGID):
            raise PermissionError(errno.EPERM, "RestrictSUIDSGID")
        # Auch ein chmod ohne setgid wäre falsch: es verlöre die geerbte Gruppe für Kinder.
        assert stat.S_ISREG(os.fstat(fd).st_mode)
        dateimodi.append(modus)
        fchmod(fd, modus)

    monkeypatch.setattr(os, "chmod", beschraenktes_chmod)
    monkeypatch.setattr(os, "fchmod", beschraenktes_fchmod)
    return dateimodi


def test_upload_mit_restrictsuidsgid(umgebung: Welt, monkeypatch: pytest.MonkeyPatch) -> None:
    dateimodi = _restrictsuidsgid(monkeypatch)
    vorher = os.umask(0o077)
    try:
        u = umgebung.hochladen(umgebung.c["admin"], {"tiefer/unter/modell.glb": GLB})
    finally:
        os.umask(vorher)
    assert u["status"] == "abgeschlossen"
    pfad = umgebung.wurzel / u["id"] / "tiefer/unter/modell.glb"
    assert pfad.read_bytes() == GLB
    assert stat.S_IMODE(pfad.stat().st_mode) == 0o640
    assert dateimodi == [0o640]
    for ordner in (pfad.parent, pfad.parent.parent, pfad.parent.parent.parent):
        assert stat.S_IMODE(ordner.stat().st_mode) == 0o2750
        assert ordner.stat().st_gid == umgebung.wurzel.stat().st_gid


def test_ablage_mit_restrictsuidsgid(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Dieselbe Ablagekette ohne ASGI: Anlage, Stücke, Hash, Signatur und Abschluss in SQLite."""
    wurzel = tmp_path / "uploads"
    wurzel.mkdir(mode=0o2750)
    wurzel.chmod(0o2750)
    subprocess.run(["setfacl", "-d", "-m", "u::rwx,g::r-x,o::---", str(wurzel)], check=True)
    conn = db.connect(tmp_path / "db")
    db.migrate(conn)
    conn.execute("INSERT INTO users (id, email, name, created_at) VALUES (1,?,?,0)",
                 ("test@example.test", "Test"))
    uid, pfad = U.neue_id(), "tiefer/unter/modell.glb"
    teile = U.pruefe_pfade([pfad])[0]
    dateimodi = _restrictsuidsgid(monkeypatch)
    vorher = os.umask(0o077)
    try:
        U.eintragen(conn, uid, 1, "browser", [(pfad, len(GLB))], 0)
        U.anlegen(wurzel, uid, [teile])
        for a in range(0, len(GLB), 1024):
            block = GLB[a:a + 1024]
            w = U.Schreiber(wurzel, uid, teile, a)
            w.schreiben(block)
            assert w.fertig(hashlib.sha256(block).digest())
            assert U.stand_setzen(conn, uid, 0, a, a + len(block), 1)
        sha, kopf = U.sha256_und_kopf(wurzel, uid, teile, len(GLB))
        U.abschliessen(conn, uid, {0: (sha, U.signatur(pfad, kopf, len(GLB)))}, 2)
        u = U.lesen(conn, uid)
        assert u is not None and u.status == "abgeschlossen"
        assert u.dateien[0].sha256 == hashlib.sha256(GLB).hexdigest()
        assert u.dateien[0].stand == len(GLB) and u.dateien[0].art == "glb"
        assert (wurzel / uid / pfad).read_bytes() == GLB
        assert dateimodi == [0o640]
        for ordner in (wurzel / uid, wurzel / uid / "tiefer", wurzel / uid / "tiefer/unter"):
            assert stat.S_IMODE(ordner.stat().st_mode) == 0o2750
            assert ordner.stat().st_gid == wurzel.stat().st_gid
    finally:
        os.umask(vorher)
        conn.close()


@pytest.mark.parametrize("fehlt", ["setgid", "acl"])
def test_ablage_ohne_vererbung(tmp_path: Path, fehlt: str) -> None:
    tmp_path.chmod(0o750 if fehlt == "setgid" else 0o2750)
    if fehlt == "setgid":
        subprocess.run(["setfacl", "-d", "-m", "u::rwx,g::r-x,o::---", str(tmp_path)],
                       check=True)
    vorher = os.umask(0o077)
    try:
        with pytest.raises(U.UploadFehler, match=r"einrichten\.sh erneut"):
            U.anlegen(tmp_path, U.neue_id(), [("modell.glb",)])
    finally:
        os.umask(vorher)


@pytest.mark.parametrize("fehlt", ["setgid", "acl"])
def test_upload_ohne_vererbung_meldet_betreiberfehler(umgebung: Welt, fehlt: str) -> None:
    if fehlt == "setgid":
        umgebung.wurzel.chmod(0o750)
    else:
        subprocess.run(["setfacl", "-k", str(umgebung.wurzel)], check=True)
    vorher = os.umask(0o077)
    try:
        r = umgebung.anlegen(umgebung.c["admin"], {"modell.glb": GLB})
    finally:
        os.umask(vorher)
    assert r.status_code == 422, r.text
    assert "einrichten.sh erneut" in r.json()["fehler"]
    assert list(umgebung.wurzel.iterdir()) == []
    with umgebung.conn() as conn:
        assert conn.execute("SELECT count(*) FROM uploads").fetchone()[0] == 0
