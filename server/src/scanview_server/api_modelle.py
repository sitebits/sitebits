"""Antwortmodelle der API v1 — nur Beschreibung, kein Verhalten.

Die Routen liefern ihre Antworten weiter selbst als `JSONResponse`; diese Modelle stehen nur in
`responses={…}` der Routen und damit in der OpenAPI-Beschreibung (`openapi_v1`). FastAPI
validiert oder filtert damit nichts. Damit die Beschreibung nicht von der Wirklichkeit abweicht,
prüft `tests/test_api_modelle.py` echte Antworten gegen diese Modelle — eigene Felder streng
(`extra="forbid"`), fremde Inhalte (Paketdaten, Prüferausgabe) offen.

Feldnamen genau wie in den Antworten (gemischt deutsch/camelCase, wie gewachsen).
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from . import fehlercodes, genauigkeit
from .teilen import Profil


class _Streng(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _Offen(BaseModel):
    model_config = ConfigDict(extra="allow")


# --- Fehler ---------------------------------------------------------------------------------

class Fehler(_Streng):
    """Jede Fehlerantwort (4xx): Dienstkennung, ein Satz für Menschen, ein fester Code und,
    wo vorhanden, ein Hinweis, was stattdessen ginge."""

    dienst: str
    fehler: str = Field(description="Satz für Menschen; der Wortlaut kann sich ändern.")
    code: str = Field(
        description="Fester Fehlercode, auf den ein Programm verzweigen kann. Codes werden nur "
                    "ergänzt, nie umbenannt; Liste: docs/public/fehlercodes.md.",
        json_schema_extra={"enum": [c.name for c in fehlercodes.alle()]},
    )
    hinweis: str | None = Field(default=None, description="Was stattdessen ginge.")
    aktuell: Any = Field(
        default=None,
        description="Nur bei 409 nach Bearbeitungskonflikt: der aktuelle Stand des Objekts.",
    )


# --- Sitzung und Version --------------------------------------------------------------------

class SitzungNutzer(_Streng):
    id: int
    name: str
    email: str
    admin: bool


class Sitzung(_Streng):
    dienst: str
    nutzer: SitzungNutzer
    import_: bool = Field(alias="import", description=(
        "Darf dieses Konto Uploads und neue Projekte anlegen? Nur Admins, nur mit eingeschaltetem "
        "Import (SCANVIEW_IMPORT=1)."))
    quelltext_url: str | None = Field(description="Quelltext-Link der Instanz oder null")


class Version(_Streng):
    version: str


# --- Projekte -------------------------------------------------------------------------------

class Genauigkeit(_Streng):
    """Genauigkeitsnachweis einer Ebene (Punktwolke oder Mesh)."""

    ebene: str
    titel: str
    art: str
    zeilen: list[str]
    nachweis: dict[str, Any] | None = Field(description="Status und Kennzahlen, maschinenlesbar")


class Einstellungen(_Streng):
    vorlage: str | None = Field(description="null = Projekt noch nicht eingerichtet")
    rueckmeldungen: bool
    exportBearbeiter: bool
    befundFaeden: bool
    nurLeseLinks: bool
    panoramenNurFreigegeben: bool
    benachrichtigung: bool
    ansichtsprofil: Profil = Field(
        description="Standardprofil neuer Nur-Lese-Links (ansehen, messen, arbeiten)")


class Kategorie(_Streng):
    name: str
    aktiv: bool


class ProjektBasis(_Streng):
    """Projektkarte (Antwort auf PATCH /projekte/{pid})."""

    id: str
    titel: str
    beschreibung: str
    punkte: int | None
    standpunkte: int | None
    ausdehnung: list[float] | None = Field(description="Ausdehnung [x, y, z] in m")
    crs: str
    scandatum: str | None
    groesseBytes: int
    einheit: str = Field(description="Koordinaten- und Höhensystem wie im CSV-Kopf")
    draufsicht: bool
    vorschau: bool = Field(description="Vorschaubild vorschau.webp im Paket (sonst Draufsicht)")
    ansichten2d: bool = Field(
        False, json_schema_extra={"x-stabilitaet": "experimentell"},
        description="Experimentell (nicht Teil des eingefrorenen v1-Vertrags): Das Paket "
        "hat 2D-Ansichten (Hinweis views2d in project.json und gültiges ansichten2d.json mit "
        "mindestens einem Blatt; Orthofotos ohne Freigabe zählen mit); Inhalt über "
        "GET /projekte/{pid}/paket, Feld ansichten2d")
    rolle: str = Field(description="Eigene Rolle im Projekt")
    genauigkeit: list[Genauigkeit]
    version: int = Field(description="Version der Metadaten (für PATCH)")
    einstellungen: Einstellungen
    befund_faeden: bool


class Projektkarte(ProjektBasis):
    """Eintrag der Projektliste."""

    ueberfaellig_meine: int = Field(description="Überfällige Befunde, für die ich zuständig bin")


class Projektliste(_Streng):
    projekte: list[Projektkarte]


class Projekt(ProjektBasis):
    """Ein Projekt mit seinen Kategorien."""

    kategorien: list[Kategorie]
    panoramen_sichtbar: bool = Field(description="Panoramen für diese Rolle freigegeben (F20)")
    orthofotos_sichtbar: bool = Field(
        False, json_schema_extra={"x-stabilitaet": "experimentell"},
        description="Experimentell: Orthofotos der 2D-Ansichten für diese Rolle "
        "freigegeben (F20); Pläne sind immer sichtbar")


class GeojsonGeometrie(_Streng):
    type: Literal["Point", "LineString", "Polygon"]
    coordinates: list[Any]


class GeojsonFeature(_Streng):
    type: Literal["Feature"]
    id: str
    geometry: GeojsonGeometrie
    properties: dict[str, Any]


class GeojsonSammlung(_Streng):
    type: Literal["FeatureCollection"]
    features: list[GeojsonFeature]
    properties: dict[str, Any]
    crs: dict[str, Any] | None = None


# --- POIs und Messungen ---------------------------------------------------------------------

class Punktquelle(_Streng):
    source: str = Field(description="pointcloud oder mesh")
    layerId: str


class Erfassung(_Streng):
    art: Literal["vr"] = Field(
        description="vr; nur durch Viewer-Sitzungen setzbar, nicht per Token")
    zeigeunsicherheitM: list[Annotated[float, Field(ge=0, le=5, allow_inf_nan=False)]] = Field(
        description="RMS in Weltmetern je Eckpunkt (POI: ein Wert), "
        "endlich, 0 bis 0,05 mal massstab Weltmeter")
    massstab: Literal[1, 100] = Field(description="Erfassungsmaßstab: 1 oder 100 (Tischmodell)")


class PoiDaten(_Streng):
    title: str
    category: str
    note: str
    position: list[float] = Field(description="Weltkoordinaten [x, y, z] in m")
    station: str | None
    positionSource: Punktquelle | None = None
    erfassung: Erfassung | None = Field(
        default=None, json_schema_extra={"x-stabilitaet": "experimentell"})


class Zustaendig(_Streng):
    gewerk_id: int | None
    nutzer_id: int | None


class Stand(_Streng):
    """Stand eines Befunds (nur wenn das Projekt Befund-Fäden nutzt)."""

    status: str
    zustaendig: Zustaendig | None
    frist: str | None
    version: int


class _Eintrag(_Streng):
    id: str
    version: int
    paketRevision: int | None
    erstelltVon: int | None
    erstelltAm: int
    geaendertVon: int | None
    geaendertVonName: str | None
    geaendertAm: int
    erstelltVonName: str | None
    herkunft: str = Field(description="mensch oder ki")
    pruefstand: str = Field(description="gueltig, vorschlag oder verworfen")
    loeschenVorgeschlagen: int | None
    grundlage: str | None = Field(
        default=None,
        description="Worauf die Koordinaten beruhen: gemessen (von einem Menschen im Viewer in "
                    "einer Ebene des Pakets gewählt, Maßstab geprüft), ungeprueft (wie gemessen, "
                    "Maßstab einer Quell-Ebene nicht geprüft), angegeben (ohne Punktquelle oder "
                    "über ein Token gesetzt), unbekannt (Quell-Ebene nicht mehr im Paket).",
        json_schema_extra={"enum": list(genauigkeit.GRUNDLAGEN)},
    )


class Poi(_Eintrag):
    daten: PoiDaten
    stand: Stand | None = None


class _Messdaten(_Offen):
    """Nur Antwortbeschreibung, keine zweite Eingangsprüfung: inhalte.messung_pruefen.

    Optionale Metadaten fehlen in Altdaten. Keine heutigen Koordinatengrenzen auf alte
    Antworten anwenden; zusätzliche historische Felder beim Lesen erhalten.
    """

    points: list[list[float]] = Field(description="Weltkoordinaten [x, y, z] in Metern")
    pointSources: list[Punktquelle | None] | None = None
    erfassung: Erfassung | None = Field(
        default=None, json_schema_extra={"x-stabilitaet": "experimentell"})


class StreckeDaten(_Messdaten):
    """distance: genau 2 Punkte; Strecke zwischen den Weltkoordinaten."""

    kind: Literal["distance"] = Field(
        json_schema_extra={"enum": ["distance"], "x-erweiterbar": True})


class PolylinieDaten(_Messdaten):
    """polyline: 2 bis 1000 Punkte; offene Folge von Weltkoordinaten."""

    kind: Literal["polyline"] = Field(
        json_schema_extra={"enum": ["polyline"], "x-erweiterbar": True})


class FlaecheDaten(_Messdaten):
    """area: 3 bis 1000 Punkte; geschlossener Umring in Weltkoordinaten."""

    kind: Literal["area"] = Field(
        json_schema_extra={"enum": ["area"], "x-erweiterbar": True})
    areaM2: float | None = Field(default=None, description="Fläche in Quadratmetern")
    planarityM: float | None = Field(default=None, description="Ebenheitsabweichung in Metern")


class HoeheDaten(_Messdaten):
    """height: genau 2 Punkte; Höhenunterschied zwischen den Weltkoordinaten."""

    kind: Literal["height"] = Field(
        json_schema_extra={"enum": ["height"], "x-erweiterbar": True})


class WinkelDaten(_Messdaten):
    """angle: genau 3 Punkte, Scheitel ist der mittlere; Innenwinkel in Grad (0 bis 180)."""

    kind: Literal["angle"] = Field(
        json_schema_extra={"enum": ["angle"], "x-erweiterbar": True})


Messdaten = Annotated[
    StreckeDaten | PolylinieDaten | FlaecheDaten | HoeheDaten | WinkelDaten,
    Field(discriminator="kind", json_schema_extra={"x-erweiterbar": True}),
]


class Messung(_Eintrag):
    daten: Messdaten


class PoiListe(_Streng):
    pois: list[Poi]


class MessungListe(_Streng):
    messungen: list[Messung]


# --- Auswertungen ---------------------------------------------------------------------------

class Auswertung(_Streng):
    id: str
    typ: str
    optionen: dict[str, str]
    status: str = Field(description="wartend, laufend, fertig, fehlgeschlagen oder abgebrochen")
    erstelltAm: int
    erstelltVon: int | None
    erstelltVonName: str | None
    kanal: str
    begonnenAm: int | None
    beendetAm: int | None
    warteplatz: int | None
    urteil: str | None
    zaehlung: dict[str, int] | None
    fehler: str | None
    freigegeben: bool
    ergebnis: str | None = Field(description="Pfad des Ergebnisses, sobald fertig")
    bericht: str | None = Field(description="Pfad des Berichts, sobald fertig")


class AuswertungMitWorker(Auswertung):
    worker: str = Field(description="Zustand des Workers: aktiv, still oder aus")


class Auswertungsliste(_Streng):
    auswertungen: list[Auswertung]
    worker: str


class ErgebnisKatalog(_Offen):
    titel: str
    sha256: str


class ErgebnisGesamt(_Offen):
    urteil: str = Field(description="erfüllt, nicht erfüllt oder erfüllt, soweit prüfbar")
    zaehlung: dict[str, int]
    entschieden: int


class ErgebnisZeile(_Offen):
    id: str
    urteil: str = Field(description="erfüllt, nicht erfüllt oder nicht prüfbar")
    anforderung: str | None = None
    pruefart: str | None = None
    parameter: dict[str, Any] | None = None
    grund: str | None = None
    belege: list[str] | None = None


class Ergebnis(_Offen):
    """ergebnis.json des Prüfers (`auswerten_pruefen`); weitere Felder möglich."""

    katalog: ErgebnisKatalog
    gesamt: ErgebnisGesamt
    zeilen: list[ErgebnisZeile]


def antwort(modell: type[BaseModel], status: int = 200) -> dict[int | str, dict[str, Any]]:
    """`responses=` einer Route: nur Beschreibung der Erfolgsantwort."""
    return {status: {"model": modell}}


#: App-weit: jede 4xx-Antwort hat dieselbe Form (ersetzt FastAPIs eigenes 422-Schema, das
#: diese App nie liefert).
FEHLERANTWORTEN: dict[int | str, dict[str, Any]] = {
    "4XX": {"model": Fehler, "description": "Fehler"},
}

#: Für Routen mit eigener Antwortklasse (CSV, XLSX, JSON Lines, HTML). FastAPI hängt das Modell
#: aus `FEHLERANTWORTEN` unter den Medientyp der Antwortklasse — dort stünde dann `text/csv` mit
#: dem Fehler-Schema. Die Fehler kommen aber als JSON (`web.fehler`). Diese Fassung ersetzt „4XX“
#: auf Routenebene, ohne `model` (sonst käme der Medientyp der Antwortklasse wieder dazu), und
#: nennt `application/json` ausdrücklich. `tests/test_medientypen.py` prüft gesendete gegen
#: beschriebene Typen.
FEHLER_ALS_JSON: dict[int | str, dict[str, Any]] = {
    "4XX": {
        "description": "Fehler",
        "content": {"application/json": {
            "schema": {"$ref": f"#/components/schemas/{Fehler.__name__}"}}},
    },
}

#: Für HEAD-Routen: Fehler tragen nur Status und Kopfzeilen, nie einen Körper (HTTP). Deshalb
#: „4XX“ ohne `content` — sonst erwartete die Beschreibung ein JSON-Fehlerobjekt, das bei HEAD
#: nie ankommt.
FEHLER_OHNE_KOERPER: dict[int | str, dict[str, Any]] = {
    "4XX": {"description": "Fehler (HEAD: nur Status und Kopfzeilen, kein Körper)"},
}
