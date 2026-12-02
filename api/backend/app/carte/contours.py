"""Contours of the national map, read in ``v_carte_contours`` (04.11-03).

A tile of contours carries the geometry, code, name, level and label point of
each place whose contour, simplified for the zoom, touches the tile, whole and
never cut (as the parcels of 04.10): no value, so that no filter reloads a
tile (D-08). The view and its tolerances live in
:mod:`app.commune.matview_ddl`; this module only reads it.

The version of the contours is the fingerprint the view carries on every row
(D-09). A tile is keyed by it: the asked version is compared with the current
one before anything is served (:class:`VersionPerimeeError`, 404), and the
tile is read in one statement that also reads the version, so a tile of
another referential is never served under the asked version (I-7). The
contours depend on no journalized source (``app/commune/dependencies.py``): no
publication guard.

The paths of the image (:func:`lire_metropole`) are those of metropolitan
France, in Lambert-93, for the server of the site that draws the shareable
image (plan 04.11-10); the same version keys them.

Served tiles are kept in memory for the current version only, bounded in
bytes, and the paths of the current version only; one reading of the view
runs per key at a time.
"""

import asyncio
import json
import math
from collections.abc import Awaitable, Callable, Hashable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from cachetools import LRUCache  # type: ignore[import-untyped]
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.carte.schemas import (
    CollectionContours,
    ContoursMetropole,
    EmpriseImage,
    TuileContours,
)
from app.common.schemas import MetaReponse, ReponseApi, SourceAttribution
from app.commune.matview_ddl import (
    CARTE_CONTOURS_VIEW,
    DECIMALES_POINT,
    DECIMALES_Z5_9,
    DECIMALES_Z10_11,
    DECIMALES_Z12_13,
    GRILLE_IMAGE_M,
    SRID_IMAGE,
    TOLERANCE_IMAGE_M,
)
from app.config import settings

# Zooms served by the tiles of contours (D-22): departements from 5 to 9,
# communes and arrondissements from 10 to 13; the site reads the tile of zoom
# 13 at zooms 14 and 15.
ZOOM_MIN = 5
ZOOM_MAX = 13
# A version is the md5 the view computes, as PostgreSQL prints it.
VERSION_PATTERN = r"^[0-9a-f]{32}$"
# The paths of the image: their projection and the cells of a row.
PROJECTION_IMAGE = f"EPSG:{SRID_IMAGE}"
COLONNES_METROPOLE: tuple[str, ...] = ("code", "niveau", "chemin")

# The referential, outside the catalog of sources: what
# scripts/import_geo_boundaries.py states of it (entry referentiel-communes of
# app/openapi_sources.py).
ATTRIBUTION = SourceAttribution(
    nom=(
        "Référentiel des communes, arrondissements et départements (tables "
        "geo_communes, geo_arrondissements et geo_departements)"
    ),
    licence="Non déclarée dans le dépôt (source hors du catalogue)",
    url="https://geo.api.gouv.fr",
    producteur=(
        "geo.api.gouv.fr pour les communes et arrondissements ; dépôt "
        "gregoiredavid/france-geojson pour les départements de métropole"
    ),
)

# Missing relation or column, cancelled statement: the view is being replaced
# or is not the one of this code; an availability failure, never an empty tile.
_SQLSTATES_INDISPONIBLES = frozenset({"42P01", "42703", "57014"})


class ContoursIndisponiblesError(Exception):
    """The view cannot be read, or holds no contour: an outage (503)."""


class VersionPerimeeError(Exception):
    """The asked version is not the current one of the contours (404)."""


@dataclass(frozen=True)
class Groupe:
    """What the tiles of a group of zooms read: a column, its decimals, levels."""

    colonne: str
    decimales: int
    niveaux: tuple[str, ...]


# From zoom 10, the departements are in the tile as the boundaries drawn over
# the communes (UI-SPEC 2.3).
_TOUS = ("departement", "commune", "arrondissement")
_DEPARTEMENTS = Groupe("geom_z5_9", DECIMALES_Z5_9, ("departement",))
_COMMUNES_Z10_11 = Groupe("geom_z10_11", DECIMALES_Z10_11, _TOUS)
_COMMUNES_Z12_13 = Groupe("geom_z12_13", DECIMALES_Z12_13, _TOUS)


def groupe(z: int) -> Groupe:
    """The group of zoom *z* (D-22)."""
    if not ZOOM_MIN <= z <= ZOOM_MAX:
        raise ValueError("zoom hors des tuiles de contours")
    if z <= 9:
        return _DEPARTEMENTS
    return _COMMUNES_Z10_11 if z <= 11 else _COMMUNES_Z12_13


Cle = tuple[str, int, int, int]
# Served tiles by (version, z, x, y), bounded by their total size; purged of
# any other version as soon as the current one changes. Single event loop, no
# await between a lookup and a store: no lock needed.
CACHE: LRUCache = LRUCache(
    maxsize=settings.carte_nationale_contours_cache_octets, getsizeof=len
)
# Tiles being read right now: concurrent requests for one key wait for the
# first one instead of each reading the view. Removed when it ends.
EN_COURS: dict[Cle, asyncio.Future[bytes]] = {}
# The paths of the image by version, current version only (one entry), and
# the reading under way.
METROPOLE: dict[str, bytes] = {}
EN_COURS_METROPOLE: dict[str, asyncio.Future[bytes]] = {}

_VERSION = text(f"SELECT version FROM {CARTE_CONTOURS_VIEW} LIMIT 1")

# The tile in the coordinates of the view (4326). Its edges follow meridians
# and parallels, so its four transformed corners are the exact tile.
_ENVELOPPE_SQL = """ST_Transform(
            ST_TileEnvelope(CAST(:z AS integer), CAST(:x AS integer),
                            CAST(:y AS integer)), 4326)"""


def _lecture(g: Groupe):
    """One statement: the current version and every place of the tile.

    Column and decimals come from :data:`_GROUPES`, never from the request.
    """
    return text(f"""
        WITH courante AS (SELECT version FROM {CARTE_CONTOURS_VIEW} LIMIT 1)
        SELECT c.version, t.code, t.niveau, t.nom, t.lon, t.lat, t.geometrie
        FROM courante c
        LEFT JOIN LATERAL (
            SELECT k.code, k.niveau, k.nom,
                   ST_X(k.point) AS lon, ST_Y(k.point) AS lat,
                   ST_AsGeoJSON(k.{g.colonne}, {g.decimales}) AS geometrie
            FROM {CARTE_CONTOURS_VIEW} k
            WHERE k.niveau = ANY(CAST(:niveaux AS text[]))
              AND ST_Intersects(k.{g.colonne}, {_ENVELOPPE_SQL})
        ) t ON true
        ORDER BY t.niveau, t.code
    """)


_GROUPES = (_DEPARTEMENTS, _COMMUNES_Z10_11, _COMMUNES_Z12_13)
_LECTURES = {g: _lecture(g) for g in _GROUPES}

# One statement: the current version, the extent of the metropolitan
# departements in the projection of the image, and every metropolitan path.
_METROPOLE = text(f"""
    WITH courante AS (SELECT version FROM {CARTE_CONTOURS_VIEW} LIMIT 1),
    cadre AS (
        SELECT ST_Extent(ST_Transform(geom_z10_11, {SRID_IMAGE})) AS e
        FROM {CARTE_CONTOURS_VIEW}
        WHERE niveau = 'departement' AND svg_metropole IS NOT NULL
    )
    SELECT c.version,
           ST_XMin(f.e) AS ouest, ST_YMin(f.e) AS sud,
           ST_XMax(f.e) AS est, ST_YMax(f.e) AS nord,
           t.code, t.niveau, t.chemin
    FROM courante c
    CROSS JOIN cadre f
    LEFT JOIN LATERAL (
        SELECT k.code, k.niveau, k.svg_metropole AS chemin
        FROM {CARTE_CONTOURS_VIEW} k
        WHERE k.svg_metropole <> ''
    ) t ON true
    ORDER BY t.niveau, t.code
""")


async def _lire(session: AsyncSession, statement, params: Mapping[str, Any]):
    """Rows of *statement*, or :class:`ContoursIndisponiblesError`."""
    try:
        return (await session.execute(statement, dict(params))).mappings().all()
    except DBAPIError as exc:
        if getattr(exc.orig, "sqlstate", None) not in _SQLSTATES_INDISPONIBLES:
            raise
        raise ContoursIndisponiblesError from exc


async def version_courante(session: AsyncSession) -> str:
    """The version of the contours; an outage when the view holds none."""
    lignes = await _lire(session, _VERSION, {})
    if not lignes or lignes[0]["version"] is None:
        raise ContoursIndisponiblesError
    return lignes[0]["version"]


def _oublier_sauf(version: str) -> None:
    for cle in [cle for cle in CACHE if cle[0] != version]:
        del CACHE[cle]
    for autre in [autre for autre in METROPOLE if autre != version]:
        del METROPOLE[autre]


async def _une_lecture(
    session: AsyncSession,
    en_cours: dict,
    cle: Hashable,
    produire: Callable[[], Awaitable[bytes]],
) -> bytes:
    """The body of *cle*: the reading under way for it, or one reading."""
    attente = en_cours.get(cle)
    if attente is not None:
        # Read-only so far: give the connection back before waiting.
        await session.rollback()
        return await asyncio.shield(attente)
    futur: asyncio.Future[bytes] = asyncio.get_running_loop().create_future()
    en_cours[cle] = futur
    try:
        corps = await produire()
    except BaseException as exc:
        futur.set_exception(
            exc if isinstance(exc, Exception) else ContoursIndisponiblesError()
        )
        futur.exception()  # nobody may be waiting: mark the error as retrieved
        raise
    else:
        futur.set_result(corps)
        return corps
    finally:
        en_cours.pop(cle, None)


async def lire_tuile(
    session: AsyncSession, version: str, z: int, x: int, y: int
) -> bytes:
    """The serialized tile *z/x/y* of *version*, the current version only.

    In order: the current version (the memory of any other is dropped); the
    refusal of another version; the kept tile, or the reading under way for
    this key, or one reading of the view.
    """
    g = groupe(z)
    courante = await version_courante(session)
    _oublier_sauf(courante)
    if version != courante:
        raise VersionPerimeeError
    cle = (version, z, x, y)
    corps = CACHE.get(cle)
    if corps is None:
        corps = await _une_lecture(
            session, EN_COURS, cle, lambda: _produire(session, g, cle)
        )
        CACHE[cle] = corps
    return corps


async def lire_metropole(session: AsyncSession, version: str) -> bytes:
    """The serialized paths of the image for *version*, the current one only."""
    courante = await version_courante(session)
    _oublier_sauf(courante)
    if version != courante:
        raise VersionPerimeeError
    corps = METROPOLE.get(version)
    if corps is None:
        corps = await _une_lecture(
            session,
            EN_COURS_METROPOLE,
            version,
            lambda: _produire_metropole(session, version),
        )
        METROPOLE[version] = corps
    return corps


def _compact(valeur: object) -> str:
    return json.dumps(valeur, ensure_ascii=False, separators=(",", ":"))


def _entite(ligne: Mapping[str, Any]) -> str:
    """One feature, its geometry as PostGIS wrote it (never parsed again)."""
    proprietes = {
        "code": ligne["code"],
        "niveau": ligne["niveau"],
        "nom": ligne["nom"],
        "point": [
            round(ligne["lon"], DECIMALES_POINT),
            round(ligne["lat"], DECIMALES_POINT),
        ],
    }
    return (
        '{"type":"Feature","id":'
        + _compact(ligne["code"])
        + ',"geometry":'
        + ligne["geometrie"]
        + ',"properties":'
        + _compact(proprietes)
        + "}"
    )


def corps_de_tuile(
    version: str, z: int, x: int, y: int, entites: Sequence[str]
) -> bytes:
    """The served envelope of a tile, its features written in place.

    The envelope is the one of :class:`TuileContours`; only the list of
    features, already serialized, is put in its place.
    """
    vide = TuileContours(
        version=version, z=z, x=x, y=y, collection=CollectionContours()
    )
    enveloppe = ReponseApi[TuileContours](
        donnees=vide, meta=MetaReponse(source=[ATTRIBUTION])
    ).model_dump_json()
    debut, fin = enveloppe.split('"features":[]', 1)
    return (debut + '"features":[' + ",".join(entites) + "]" + fin).encode()


async def _produire(session: AsyncSession, g: Groupe, cle: Cle) -> bytes:
    """One reading of the view: the tile, or a stale version refused."""
    version, z, x, y = cle
    lignes = await _lire(
        session, _LECTURES[g], {"niveaux": list(g.niveaux), "z": z, "x": x, "y": y}
    )
    if not lignes:
        raise ContoursIndisponiblesError
    if lignes[0]["version"] != version:
        # The referential changed between the two reads: never served.
        raise VersionPerimeeError
    entites = [_entite(ligne) for ligne in lignes if ligne["code"] is not None]
    return corps_de_tuile(version, z, x, y, entites)


def _vers_la_grille(valeur: float, arrondi: Callable[[float], int]) -> int:
    return arrondi(valeur / GRILLE_IMAGE_M) * GRILLE_IMAGE_M


def _emprise(ligne: Mapping[str, Any]) -> EmpriseImage | None:
    """The extent of the departements, widened by the tolerance of the paths
    and rounded outwards to their grid, so that it holds every path."""
    if ligne["ouest"] is None:
        return None
    marge = TOLERANCE_IMAGE_M
    return EmpriseImage(
        ouest=_vers_la_grille(ligne["ouest"] - marge, math.floor),
        sud=_vers_la_grille(ligne["sud"] - marge, math.floor),
        est=_vers_la_grille(ligne["est"] + marge, math.ceil),
        nord=_vers_la_grille(ligne["nord"] + marge, math.ceil),
    )


async def _produire_metropole(session: AsyncSession, version: str) -> bytes:
    """One reading of the view: the paths of the image, or a stale version."""
    lignes = await _lire(session, _METROPOLE, {})
    if not lignes:
        raise ContoursIndisponiblesError
    if lignes[0]["version"] != version:
        raise VersionPerimeeError
    donnees = ContoursMetropole(
        version=version,
        projection=PROJECTION_IMAGE,
        emprise=_emprise(lignes[0]),
        tolerance_m=TOLERANCE_IMAGE_M,
        colonnes=list(COLONNES_METROPOLE),
        lignes=[
            [ligne["code"], ligne["niveau"], ligne["chemin"]]
            for ligne in lignes
            if ligne["code"] is not None
        ],
    )
    return (
        ReponseApi[ContoursMetropole](
            donnees=donnees, meta=MetaReponse(source=[ATTRIBUTION])
        )
        .model_dump_json()
        .encode()
    )
