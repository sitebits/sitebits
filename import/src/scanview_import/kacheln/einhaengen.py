"""Gepackte Kachelebene (``kacheln --packen``) atomar in ein vorhandenes Schema-2-Paket hängen.

Die Kacheldateien werden per Hardlink übernommen (JSON kopiert, siehe ``mesh_mobil.hardlink_baum``),
nie an Ort und Stelle beschrieben. Erst nach Etikettenabgleich, räumlichem Tor (Kachelhülle in der
Vereinigung der belegten Ebenenhüllen, sonst erklärte Begründung) und bestandener Paketprüfung
der neuen Ebene wird veröffentlicht: Ordner per ``rename``, dann das Manifest mit ``revision`` + 1.
"""

from __future__ import annotations

import copy
import json
import os
import shutil
import tempfile
from pathlib import Path
from typing import Any

import numpy as np

from ..manifest_io import read_manifest
from ..mesh_convert import ebenen_ordner
from .paket import LOKAL, _rahmen, pruefen

STANDARD_EBENE = "kacheln"


def _kachelebene(m: dict[str, Any]) -> dict[str, Any]:
    if m.get("schemaVersion") != 2:
        raise ValueError("Kachelpaket benötigt Schema 2")
    ebenen: list[dict[str, Any]] = [
        lay for lay in m.get("layers", []) if lay.get("kind") == "mesh-tiles"
    ]
    if len(m.get("layers", [])) != 1 or len(ebenen) != 1:
        raise ValueError("Kachelpaket muss genau eine mesh-tiles-Ebene tragen (kacheln --packen)")
    return ebenen[0]


def _rahmen_abgleichen(ziel: dict[str, Any], layer: dict[str, Any]) -> None:
    """Die Etiketten der Ebene müssen wörtlich zum Zielrahmen passen (wie ``paket._rahmen``)."""
    if ziel["frame"].get("unit") != "m":
        raise ValueError("Zielpaket muss metrisch sein")
    try:
        _rahmen(ziel, layer)
    except ValueError as exc:
        rahmen = ziel["frame"]["crs"]
        soll = (
            f"{LOKAL}/{LOKAL}"
            if rahmen.get("wkt") is None
            else f"{rahmen.get('wkt')}/{rahmen.get('verticalDatum')}"
        )
        raise ValueError(
            f"Rahmen passt nicht: Kacheln {layer.get('crs')}/{layer.get('heightSystem')}, "
            f"Zielpaket erwartet {soll} (Kacheln mit --lage-von ZIELPAKET bzw. --lokal packen)"
        ) from exc


def _huelle_von(lay: dict[str, Any]) -> np.ndarray | None:
    """Gültige ``boundsWorld`` einer Ebene als (2, 3)-Feld, sonst ``None``."""
    try:
        box = np.asarray(lay.get("boundsWorld"), dtype=np.float64)
    except (TypeError, ValueError):
        return None
    if box.shape != (2, 3) or not np.isfinite(box).all() or np.any(box[0] > box[1]):
        return None
    return box


#: Toleranz der Überdeckung: 0,5 m, bei großen Kachelhüllen 5 % ihrer größten Ausdehnung.
TOLERANZ_MIN_M = 0.5
TOLERANZ_ANTEIL = 0.05


def toleranz_fuer(box: np.ndarray) -> float:
    """Überdeckungstoleranz für eine Hülle: ``max(0,5 m, 5 % der größten Ausdehnung)``."""
    return max(TOLERANZ_MIN_M, TOLERANZ_ANTEIL * float(np.max(box[1] - box[0])))


def ungedeckter_punkt(
    box: np.ndarray, anker: list[np.ndarray], toleranz: float
) -> np.ndarray | None:
    """Erster Punkt von ``box``, den keine um ``toleranz`` erweiterte Ankerhülle enthält.

    ``None`` heißt: ``box`` liegt vollständig in der Vereinigung (x, y und z). Exakt für
    achsparallele Hüllen: Die Kanten aller Ankerhüllen zerlegen ``box`` in Zellen, in denen die
    Zugehörigkeit konstant ist; geprüft wird je Zelle der Mittelpunkt, dazu die Ecken von
    ``box`` selbst. Eine Lücke zwischen zwei Ankern, die sich nicht überdecken, fällt damit auf.
    """
    lo, hi = box
    erweitert = [(a[0] - toleranz, a[1] + toleranz) for a in anker]
    achsen = []
    for ax in range(3):
        kanten = {float(lo[ax]), float(hi[ax])}
        for a_lo, a_hi in erweitert:
            kanten |= {float(v) for v in (a_lo[ax], a_hi[ax]) if lo[ax] < v < hi[ax]}
        k = np.array(sorted(kanten))
        # Zellmitten plus die Ränder von box (eine Hülle kann genau an ihnen enden).
        achsen.append(np.unique(np.concatenate([k, (k[:-1] + k[1:]) / 2])))
    gitter = np.stack(np.meshgrid(*achsen, indexing="ij"), axis=-1).reshape(-1, 3)
    gedeckt = np.zeros(len(gitter), dtype=bool)
    for a_lo, a_hi in erweitert:
        gedeckt |= np.all((gitter >= a_lo) & (gitter <= a_hi), axis=1)
    offen = gitter[~gedeckt]
    return offen[0] if len(offen) else None


def ist_anker(lay: dict[str, Any]) -> bool:
    """Trägt die Ebene einen belegten Rahmen, an dem sich eine neue Ebene messen darf?

    - Punktwolke: ja, sie ist die Referenz des Pakets.
    - Ebene mit ``frameCheck.ok: true``, nicht erklärt (``declared``), nicht Planmodell: ja.
      Das ist ein Messbeleg gegen die Wolke (``mesh_frame``: Oberflächenabstand, ``againstLayer``).
      Auch ein Mesh aus derselben Aufnahme wie die Wolke zählt: Der Beleg sagt, dass es dort liegt,
      wo die Wolke liegt; seine Autorität ist die der Wolke, nicht die gemeinsame Herkunft.
    - Ausgenommen sind reine Hüllenbelege (``method: boundsWorld``, also ``add-kacheln``): Sie
      erben ihre Lage von ihren Ankern. Als Anker würde jede weitere Ebene um eine Toleranz weiter
      wandern dürfen; die ursprünglichen Anker stehen ohnehin noch im Paket.
    - Kein Anker: ``frameCheck`` fehlt oder ist ``null`` (Paket ohne Wolke, Rahmen nur behauptet),
      ``"keine Wolke"``, ``declared: true`` und Planmodelle (``provenance.kind: "design"``).
    - Kein Anker sind Splat-Ebenen: Ihre ``boundsWorld`` umfasst alle Zentren samt Floatern und
      Umgebung, belegt sind aber nur die deckenden Oberflächen-Splats im Wolkengrundriss.
    """
    if lay.get("kind") == "pointcloud":
        return True
    if (lay.get("provenance") or {}).get("kind") == "design" or lay.get("kind") == "splats":
        return False
    check = lay.get("frameCheck")
    return (
        isinstance(check, dict)
        and check.get("ok") is True
        and check.get("declared") is not True
        and check.get("method") != "boundsWorld"
    )


def erklaerung(rahmen_erklaert: str) -> str:
    """Begründung eines erklärten Rahmens: 1 bis 500 druckbare Zeichen."""
    grund = rahmen_erklaert.strip()
    if not grund or len(grund) > 500 or not grund.isprintable():
        raise ValueError("--rahmen-erklaert braucht eine Begründung (1 bis 500 Zeichen)")
    return grund


def _raeumliches_tor(
    ziel: dict[str, Any], layer: dict[str, Any], rahmen_erklaert: str | None
) -> dict[str, Any]:
    """Räumlicher Beleg der neuen Ebene gegen das Ziel; Ergebnis wird ``frameCheck`` der Ebene.

    Das Etikett (LOKAL oder CRS) sagt nur, dass beide Seiten dasselbe behaupten. Belegt wird
    räumlich: Die Kachelhülle muss vollständig in der Vereinigung der ``boundsWorld`` aller
    Anker liegen (``ist_anker``), in x, y und z, mit der Toleranz ``toleranz_fuer`` (0,5 m bzw.
    5 % der Ausdehnung). Berühren genügt nicht, eine Lücke zwischen zwei Ankern auch nicht.
    Ohne Anker oder bewusst ohne Beleg nur mit Begründung (``rahmen_erklaert``), vermerkt als
    ``declared``; trägt das Ziel eine Wolke mit Hülle, ist die Erklärung nicht zulässig.
    """
    kachel_box = _huelle_von(layer)
    if kachel_box is None:
        raise ValueError("Kachelebene ohne gültige boundsWorld")
    wolke = any(
        lay.get("kind") == "pointcloud" and _huelle_von(lay) is not None for lay in ziel["layers"]
    )
    if rahmen_erklaert is not None:
        grund = erklaerung(rahmen_erklaert)
        if wolke:
            raise ValueError(
                "Ziel trägt eine Wolke: der Rahmen wird über das Hüllentor belegt, "
                "--rahmen-erklaert ist hier nicht zulässig"
            )
        return {"declared": True, "reason": grund}
    anker = [
        (lay["id"], box) for lay in ziel["layers"]
        if ist_anker(lay) and (box := _huelle_von(lay)) is not None
    ]
    if not anker:
        raise ValueError(
            "Ziel ohne belegte Ebenenhülle (Punktwolke oder Ebene mit bestandenem frameCheck, "
            "jeweils mit boundsWorld): Lage der Kacheln nicht prüfbar; "
            'bewusst ohne Beleg nur mit --rahmen-erklaert "<Begründung>"'
        )
    toleranz = toleranz_fuer(kachel_box)
    punkt = ungedeckter_punkt(kachel_box, [box for _, box in anker], toleranz)
    lo, hi = kachel_box
    if punkt is not None:
        raise ValueError(
            f"Hüllentor: Kachelhülle {lo.round(1).tolist()} bis {hi.round(1).tolist()} liegt "
            f"nicht in den belegten Ebenenhüllen des Ziels ({', '.join(e for e, _ in anker)}; "
            f"Toleranz {toleranz:g} m), z. B. {punkt.round(1).tolist()} außerhalb; "
            'Koordinaten und Höhensystem prüfen oder --rahmen-erklaert "<Begründung>"'
        )
    # Nur die Anker, deren erweiterte Hülle die Kacheln schneidet, haben etwas belegt.
    beteiligt = [
        ebene for ebene, (a_lo, a_hi) in anker
        if np.all(lo <= a_hi + toleranz) and np.all(hi >= a_lo - toleranz)
    ]
    return {"ok": True, "method": "boundsWorld", "against": beteiligt, "toleranceM": toleranz}


def add_kacheln(
    kachel_pkg: Path,
    ziel_pkg: Path,
    ebene: str = STANDARD_EBENE,
    *,
    titel: str | None = None,
    rahmen_erklaert: str | None = None,
) -> dict[str, Any]:
    """Kachelebene aus ``kachel_pkg`` als ``layers/<ebene>`` in ``ziel_pkg`` einhängen.

    ``titel`` ist der Anzeigename (Standard: Titel der Quelle, bei Gleichstand im Ziel um die
    Ebenen-ID ergänzt). ``rahmen_erklaert`` hängt ohne räumlichen Beleg ein (Begründung Pflicht,
    vermerkt in ``frameCheck``); siehe ``_raeumliches_tor``.
    """
    from ..mesh_convert import ebenen_titel
    from ..mesh_mobil import hardlink_baum
    from ..verweise import pruefe_paket

    ordner = ebenen_ordner(ebene)
    titel = ebenen_titel(titel)
    quelle_m = read_manifest(kachel_pkg)
    quelle_layer = _kachelebene(quelle_m)
    # Die Quelle selbst muss bestehen, bevor etwas kopiert wird.
    pruefe_paket(kachel_pkg, quelle_m)
    pruefen(kachel_pkg, quelle_m)
    url = Path(str(quelle_layer["url"]))
    if len(url.parts) != 3 or url.parts[0] != "layers" or url.name != "tileset.json":
        raise ValueError("Kachelebene muss unter layers/<id>/tileset.json liegen")
    quell_ordner = kachel_pkg / url.parent

    roh = (ziel_pkg / "project.json").read_bytes()
    ziel = json.loads(roh)
    if ziel.get("schemaVersion") != 2:
        raise ValueError("add-kacheln benötigt ein Schema-2-Zielpaket")
    if any(lay.get("id") == ebene for lay in ziel["layers"]):
        raise ValueError(f"Ebene {ebene} existiert bereits")
    if (ziel_pkg / ordner).exists() or (ziel_pkg / ordner).is_symlink():
        raise FileExistsError(f"{ordner} existiert bereits")
    layer = copy.deepcopy(quelle_layer)
    layer["id"] = ebene
    layer["url"] = f"{ordner}/tileset.json"
    _rahmen_abgleichen(ziel, layer)
    layer["frameCheck"] = _raeumliches_tor(ziel, layer, rahmen_erklaert)
    if titel is None:
        titel = str(layer.get("title") or "Mesh")
        if any(lay.get("title") == titel for lay in ziel["layers"]):
            titel = f"{titel} ({ebene})"
    layer["title"] = titel

    work = Path(tempfile.mkdtemp(prefix=".kacheln-", dir=ziel_pkg))
    try:
        (work / ordner).mkdir(parents=True)
        dateien = hardlink_baum(quell_ordner, work / ordner)
        # Prüfung der neuen Ebene an ihrem neuen Ort, gegen den Rahmen des Ziels.
        probe = {"schemaVersion": 2, "frame": ziel["frame"], "layers": [layer]}
        pruefe_paket(work, probe)
        bericht = pruefen(work, probe, ebene)
        neu = copy.deepcopy(ziel)
        neu["layers"].append(layer)
        neu["revision"] = int(ziel.get("revision") or 0) + 1
        manifest_tmp = work / "project.json"
        manifest_tmp.write_text(json.dumps(neu, indent=2, ensure_ascii=False, allow_nan=False))
        if (ziel_pkg / "project.json").read_bytes() != roh:
            raise ValueError("Paketmanifest während add-kacheln geändert; keine Veröffentlichung")
        (ziel_pkg / "layers").mkdir(exist_ok=True)
        os.rename(work / ordner, ziel_pkg / ordner)
        os.replace(manifest_tmp, ziel_pkg / "project.json")
        return {
            "ebene": ebene,
            "url": layer["url"],
            "revision": neu["revision"],
            "titel": titel,
            "frameCheck": layer["frameCheck"],
            "pruefung": bericht,
            "dateien": dateien,
        }
    finally:
        shutil.rmtree(work, ignore_errors=True)
