"""Models of the four routes of the interactive map: the frozen contract of 04.10.

Under ``/v1/carte/``, reached by the browser on the site origin as ``/carte/…``:

- ``{ban_id}/contexte`` -> :class:`ContexteCarte` (plan 02);
- ``parcelles/{z}/{x}/{y}`` -> :class:`TuileParcelles` (plan 02);
- ``fond/{z}/{x}/{y}.png`` -> a PNG, no model (plan 04);
- ``{ban_id}/parcelle/{id_parcelle}/ventes`` -> :class:`VentesParcelleCarte`
  (plan 05).

And the routes of the national map (04.11-02, 04.11-03):

- ``nationale/generation`` -> :class:`GenerationCarte`, the pointer;
- ``nationale/valeurs/{generation}/{periode}.json`` -> :class:`ValeursCarte`;
- ``nationale/contours/{version}/{z}/{x}/{y}.json`` -> :class:`TuileContours`;
- ``nationale/contours/{version}/metropole.json`` -> :class:`ContoursMetropole`.

Zero, missing, out of coverage and outage stay four answers (I-4): a state is
``value`` even when it counts nothing; what was not read is null, never zero.
Any answer carrying a ``temporary_error`` state is served ``no-store``.
"""

from datetime import date, datetime
from typing import Literal, Self

from pydantic import BaseModel, Field, model_validator

from app.adresse.schemas import CarteVente
from app.common.schemas import ProblemDetail

# Longitude then latitude, WGS 84, as GeoJSON orders them.
LonLat = tuple[float, float]


class EtatParcelles(BaseModel):
    """Whether the parcels of the asked place are served.

    ``value``: every parcel of our base there is in the answer, zero included.
    With a ``motif``, part of the place lies in a departement we do not host:
    the served parcels are those of the hosted side only. ``out_of_coverage``:
    the cadastre is not hosted there (``motif`` says why); nothing was read.
    A failed read is never a state: the route answers 503.
    """

    etat: Literal["value", "out_of_coverage"]
    motif: str | None = None


class EtatVentes(BaseModel):
    """Whether the sales of the served parcels are counted, and over which period.

    ``value``: the counts are read; ``periode`` is the DVF period as the import
    declared it and ``annee_debut`` the year of the first imported sale (both
    null when unknown, never invented). With a ``motif``, DVF does not cover
    every departement of the place: the parcels it does not cover carry no
    count. ``out_of_coverage``: DVF is not hosted there. ``temporary_error``:
    refused publication or failed read; the parcels are served without counts.
    """

    etat: Literal["value", "out_of_coverage", "temporary_error"]
    motif: str | None = None
    periode: str | None = None
    annee_debut: int | None = None


class CentreCarte(BaseModel):
    """The BAN point of the address: where the map opens."""

    lon: float
    lat: float


class EmpriseCarte(BaseModel):
    """Bounds the map may be moved within, in degrees to six decimals.

    A square in the projection of the map, centred on the address: it holds the
    widest view of the dialog at zoom 16, whatever the latitude.
    """

    ouest: float
    sud: float
    est: float
    nord: float


class ParcelleAdresse(BaseModel):
    """The parcel that contains the BAN point; never the nearest one.

    ``value``: one parcel (``id_parcelle``). ``not_available``: the point
    designates no single parcel (``motif`` ``point_hors_parcelle``, or
    ``parcelles_multiples`` with ``nombre_parcelles``). ``out_of_coverage``:
    cadastre not hosted for the departement of the address, not read.
    ``temporary_error``: the cadastre read failed (``motif``
    ``lecture_indisponible``).
    """

    etat: Literal["value", "not_available", "out_of_coverage", "temporary_error"]
    id_parcelle: str | None = None
    motif: str | None = None
    nombre_parcelles: int | None = None


class FondCarte(BaseModel):
    """Credit of the base map, as the licence asks for it."""

    attribution: str
    licence: str


class ContexteCarte(BaseModel):
    """What the map of one address opens on.

    ``parcelles`` and ``ventes`` are the states for the departement of the
    address, with the period and the vintage a tile of that place serves.
    """

    centre: CentreCarte
    emprise: EmpriseCarte
    parcelle_adresse: ParcelleAdresse
    parcelles: EtatParcelles
    ventes: EtatVentes
    cadastre_millesime: str | None = None
    fond: FondCarte


class GeometrieMultiPolygone(BaseModel):
    """GeoJSON geometry of a parcel, whole, to six decimals."""

    type: Literal["MultiPolygon"] = "MultiPolygon"
    coordinates: list[list[list[list[float]]]]


class ProprietesParcelle(BaseModel):
    """What the map says of one parcel.

    ``contenance``: the cadastral surface in square metres, null when the
    cadastre gives none (missing, never zero). ``etiquette``: a point inside
    the parcel. ``ventes``: its number of distinct DVF sales over the period,
    zero included; null when it was not counted (the ``ventes`` state of the
    answer is not ``value``, or DVF does not cover the departement of this
    parcel). Never a price, a date or a sale identifier.
    """

    id_parcelle: str
    contenance: int | None = None
    etiquette: LonLat
    ventes: int | None = None


class EntiteParcelle(BaseModel):
    """GeoJSON feature of one parcel; ``id`` is its ``id_parcelle``."""

    type: Literal["Feature"] = "Feature"
    id: str
    geometry: GeometrieMultiPolygone
    properties: ProprietesParcelle


class CollectionParcelles(BaseModel):
    """GeoJSON collection, ordered by ``id_parcelle``, without any cap."""

    type: Literal["FeatureCollection"] = "FeatureCollection"
    features: list[EntiteParcelle] = Field(default_factory=list)


class TuileParcelles(BaseModel):
    """Every parcel of our base that touches one tile, each one whole.

    A parcel astride two tiles is served by both, with the same geometry: the
    reader of several tiles deduplicates on ``id``. An empty collection under
    ``parcelles.etat`` ``value`` is a place without any parcel.
    """

    parcelles: EtatParcelles
    ventes: EtatVentes
    cadastre_millesime: str | None = None
    collection: CollectionParcelles


class ParcelleDuGroupe(BaseModel):
    """One parcel of a sale, drawn with the group it was sold in."""

    id_parcelle: str
    geometry: GeometrieMultiPolygone
    etiquette: LonLat


class GroupeVendu(BaseModel):
    """The parcels sold together in one sale: a dated fact, never an owner.

    ``total`` counts the parcels of the sale, the asked one included;
    ``autres`` is ``total`` minus one. ``absentes_du_cadastre``: those of them
    the current cadastre no longer holds. ``hors_emprise``: those in the
    cadastre but outside the bounds of the address, never drawn.
    ``sans_surface``: those in the cadastre without a surface, said to the
    visitor when the total is null for them alone (review of 2026-11-15).
    ``surface_totale_m2`` is null as soon as one parcel is absent from the
    cadastre or has no surface: never a partial sum. ``parcelles``: those in
    the cadastre and inside the bounds, the asked one included; null beyond
    the cap of the sales route.
    """

    total: int
    autres: int
    absentes_du_cadastre: int
    hors_emprise: int
    sans_surface: int
    surface_totale_m2: int | None = None
    parcelles: list[ParcelleDuGroupe] | None = None


class VentesParcelleCarte(BaseModel):
    """One page of the sales of a parcel of the map, five per page.

    ``value``: the distinct sales of the parcel, latest first, over the whole
    imported DVF period (zero is ``total`` 0). ``out_of_coverage``: DVF not
    hosted there. An outage is a 503, never a state. ``ventes`` are the cards
    of the address page, unchanged and unidentified: a withheld price never
    leaves the API. ``groupes`` has the length and the order of ``ventes``:
    null for a sale of this parcel alone. ``generation`` is carried by the
    page links.
    """

    etat: Literal["value", "out_of_coverage"]
    motif: str | None = None
    periode: str | None = None
    annee_debut: int | None = None
    total: int | None = None
    page: int
    pages: int | None = None
    par_page: int
    generation: str | None = None
    ventes: list[CarteVente] = Field(default_factory=list)
    groupes: list[GroupeVendu | None] = Field(default_factory=list)

    @model_validator(mode="after")
    def _un_groupe_par_vente(self) -> Self:
        if len(self.groupes) != len(self.ventes):
            raise ValueError("groupes has one entry per sale, in the same order")
        return self


# --- National map (04.11-02) ---------------------------------------------------


# The periods of the files of values: five closed years, twelve months, DPE.
Periode = Literal["5ans", "12m", "dpe"]


class PeriodeCarte(BaseModel):
    """Bounds of one period of the national map, as dates and years.

    ``debut`` and ``fin`` are both included. ``annee_debut`` and ``annee_fin``
    are set for the closed calendar years only. All null when the base holds
    nothing to bound (no sale, no document): never invented.
    """

    debut: date | None = None
    fin: date | None = None
    annee_debut: int | None = None
    annee_fin: int | None = None


class SeuilsCarte(BaseModel):
    """Published thresholds: no median under ``ventes`` sales, no share under
    ``dpe`` documents of known class. A visitor may raise them, never lower."""

    ventes: int
    dpe: int


class SousLeSeuil(BaseModel):
    """Communes and arrondissements of metropolitan France with at least one
    but fewer than ``seuils.ventes`` retained sales, per period (all
    dwellings). A commune without any sale or out of coverage is not counted."""

    periode_5ans: int
    periode_12m: int


MotifOrphelin = Literal[
    "hors_referentiel",
    "scission_ou_retablissement",
    "sans_passage",
    "passage_non_charge",
]


class OrphelinCarte(BaseModel):
    """A code of value without a contour in the referential of the map (D-06).

    Served in the files all the same; absent from the map, listed here.
    ``nom`` is read in the referential, in the census or in the passage of the
    INSEE codes, null otherwise. ``motif`` says why it has no commune of the
    map (D-23): ``hors_referentiel``, a level or a commune of today outside the
    referential of the map; ``scission_ou_retablissement``, a split or a
    restoration, never shared out; ``sans_passage``, no commune of today known
    to the INSEE for the millesime of the passage; ``passage_non_charge``, the
    passage of the INSEE codes was never loaded.
    """

    code: str
    niveau: Literal["departement", "commune", "arrondissement"]
    nom: str | None = None
    motif: MotifOrphelin


class RattachementCarte(BaseModel):
    """A former code of a merged commune, counted in its commune of today.

    ``n_5ans`` and ``n_12m`` are its retained sales of each period, ``n_dpe``
    its DPE documents of known class: what it adds to ``code_actuel`` and to
    its departement (never a median of its own).
    """

    code_ancien: str
    nom_ancien: str | None = None
    code_actuel: str
    n_5ans: int
    n_12m: int
    n_dpe: int


class RattachementsCarte(BaseModel):
    """What the passage of the INSEE codes attached on the map (D-23, I-4).

    ``millesime`` of the events on the communes of the COG the view read (null
    when the passage was never loaded); ``generation`` and ``publie_le`` of its
    latest publication. ``codes``, ``ventes_5ans``, ``ventes_12m`` and ``dpe``
    are the sums of ``liste``, one entry per former code, ordered by code.
    """

    millesime: int | None = None
    generation: str | None = None
    publie_le: datetime | None = None
    codes: int
    ventes_5ans: int
    ventes_12m: int
    dpe: int
    liste: list[RattachementCarte] = Field(default_factory=list)


class ContoursSansValeur(BaseModel):
    """Contours of the referential of the map without any row in the files,
    per level: drawn as not filled in, counted here."""

    departement: int
    commune: int
    arrondissement: int


class GenerationCarte(BaseModel):
    """Pointer of the national map: what the files of values are keyed on.

    ``generation`` keys the three files of values: a UUID derived from every
    input of their content (the generations of DVF, DPE and the census, the
    version of the contours, the form of the files); any of them changes, it
    changes. ``generation_dvf`` and ``generation_dpe`` are the generations of
    the latest publication of each source (``etl_publications``), which
    survive a dump and a restore; ``publie_le_*`` is when that publication
    completed. ``version_contours``
    keys the tiles of contours and the paths of the image: a fingerprint of the
    referential as they serve it. ``periode_5ans``: up to five complete calendar
    years (four with an October delivery); ``periode_12m``: the twelve months
    up to the latest sale;
    ``periode_dpe``: the dates of the documents read. ``rattachements``: the
    former codes of merged communes counted in their commune of today;
    ``orphelins``: the codes of value left without a contour, each with why.
    """

    generation: str
    generation_dvf: str
    generation_dpe: str
    publie_le_dvf: datetime | None = None
    publie_le_dpe: datetime | None = None
    version_contours: str
    periode_5ans: PeriodeCarte
    periode_12m: PeriodeCarte
    periode_dpe: PeriodeCarte
    seuils: SeuilsCarte
    sous_le_seuil: SousLeSeuil
    rattachements: RattachementsCarte
    orphelins: list[OrphelinCarte] = Field(default_factory=list)
    contours_sans_valeur: ContoursSansValeur


class ValeursCarte(BaseModel):
    """One file of values of the national map: one compact row per code.

    ``colonnes`` names the cells of each row of ``lignes``, in order. A row
    gives the code, its level and, per type, the state, the value and the
    count it was computed on: the count always travels with the value. The
    states are ``valeur``, ``insuffisant`` (fewer than ``seuil``, no value),
    ``zero`` (no sale or document) and ``hors_couverture`` (the source does
    not cover the departement, ``motif`` says why; value and count null).
    """

    generation: str
    periode: Periode
    bornes: PeriodeCarte
    seuil: int
    colonnes: list[str]
    lignes: list[list[str | int | float | None]]


NiveauContour = Literal["departement", "commune", "arrondissement"]


class GeometrieContour(BaseModel):
    """The contour of a place, simplified for the zoom of its tile (WGS 84)."""

    type: Literal["MultiPolygon"] = "MultiPolygon"
    coordinates: list[list[list[LonLat]]]


class ProprietesContour(BaseModel):
    """What a tile says of a place: no value, so no filter reloads a tile (D-08).

    ``point`` is a point inside the contour, where its label goes.
    """

    code: str
    niveau: NiveauContour
    nom: str | None = None
    point: LonLat


class EntiteContour(BaseModel):
    """One place of a tile, whole, never cut to the tile; ``id`` is its code."""

    type: Literal["Feature"] = "Feature"
    id: str
    geometry: GeometrieContour
    properties: ProprietesContour


class CollectionContours(BaseModel):
    """The places whose contour touches the tile, ordered by level then code."""

    type: Literal["FeatureCollection"] = "FeatureCollection"
    features: list[EntiteContour] = Field(default_factory=list)


class TuileContours(BaseModel):
    """One tile of contours of the national map, immutable for its version.

    Zooms 5 to 9: the departements. Zooms 10 to 13: the communes and
    arrondissements, and the departements they lie in as their boundaries
    (``niveau: departement``). A tile at sea is an empty collection.
    """

    version: str
    z: int
    x: int
    y: int
    collection: CollectionContours


class EmpriseImage(BaseModel):
    """Bounds of the paths of the image, in metres of its projection."""

    ouest: float
    sud: float
    est: float
    nord: float


class ContoursMetropole(BaseModel):
    """The paths of metropolitan France for the shareable image (D-19).

    One compact row per place (``colonnes`` names its cells): its code, its
    level and its SVG path in ``projection`` (Lambert-93), simplified to
    ``tolerance_m`` metres and rounded to 100 m. SVG paths count their
    ordinates downwards: a point of northing ``n`` is drawn at ``-n``.
    Communes and arrondissements, and the departements for their boundaries.
    """

    version: str
    projection: str
    emprise: EmpriseImage | None = None
    tolerance_m: int
    colonnes: list[str]
    lignes: list[list[str]]


class ProblemeCarte(ProblemDetail):
    """RFC 9457 problem of the national map with a constant ``code``.

    ``generation_perimee``: the asked generation is not the current one of its
    source; ``version_perimee``: the asked version of the contours is not the
    current one. The pointer gives the current ones. Nothing of the input is
    reflected.
    """

    code: Literal["generation_perimee", "version_perimee"]
