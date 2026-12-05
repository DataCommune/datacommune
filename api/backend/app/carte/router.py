"""``GET /v1/carte/{ban_id}/{couche}.png``: IGN map of an address, same origin.

Public route, mounted beside the health routes: an ``<img>`` tag carries no API
key. It takes no parameter of the visitor beyond the BAN key and the layer
name; any query string is ignored. The point comes from the BAN, as for the
report; the IGN request is built by :mod:`app.carte.proxy` alone.

``GET /v1/carte/parcelles/{z}/{x}/{y}`` (04.10-02): the parcels of one tile of
the interactive map, read in our base by :mod:`app.carte.parcelles`. Public
too, with a per-visitor bucket of its own: the middleware skips this prefix,
so a route declared here has no limit unless it spends one. The tile indices
are the only input; they are bounded and never reflected.

``GET /v1/carte/{ban_id}/contexte`` (04.10-02): where the map of an address
opens (BAN point, bounds, parcel of the point). Same bucket; never stored.

``GET /v1/carte/fond/{z}/{x}/{y}.png`` (04.10-04): one Plan IGN tile of the base
map, relayed by :mod:`app.carte.tuiles`. Public, with a third per-visitor
bucket. The indices are the only input; the tile is asked to the IGN only when
it lies in the hosted territory, so the route is not an open relay.

``GET /v1/carte/{ban_id}/parcelle/{id_parcelle}/ventes`` (04.10-05): the sales
of one parcel of the map of an address, read by :mod:`app.carte.ventes` with
the price rule of the address page. Public, with a fourth per-visitor bucket,
tighter than the others: the map must not become an export of DVF. It answers
only for a parcel around the address of the path; anything else is one
constant 404.

``GET /v1/carte/nationale/generation`` and
``GET /v1/carte/nationale/valeurs/{generation}/{periode}.json`` (04.11-02): the
pointer of the national map and its file of values for one period, read in
``v_carte_valeurs`` by :mod:`app.carte.nationale` behind the publication guard
of DVF and DPE. Public, each with its own per-visitor bucket. A file is
immutable for its generation; an outage is a 503, never kept by a cache.

``GET /v1/carte/nationale/contours/{version}/{z}/{x}/{y}.json`` (04.11-03): one
tile of contours of the national map, read in ``v_carte_contours`` by
:mod:`app.carte.contours`, immutable for the version of the contours the
pointer gives. Public, with its own per-visitor bucket; no publication guard
(the referential is journalized by no publication).
``GET /v1/carte/nationale/contours/{version}/metropole.json`` (04.11-03): the
Lambert-93 paths of metropolitan France for the shareable image, same version,
its own tighter bucket.
"""

import asyncio
import re
from typing import Annotated, Any, Literal, cast

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.adresse.documents import GenerationChangeeError, PageHorsLimitesError
from app.adresse.router import (
    BAN_ID_MAX_LENGTH,
    BAN_ID_PATTERN,
    GENERATION_PATTERN,
    NO_STORE,
    _probleme_doc,
    _probleme_ou_validation_doc,
    departement_de_la_cle,
    probleme,
)
from app.adresse.service import (
    AdresseInconnueError,
    AdresseIndisponibleError,
    VoieSansNumeroError,
    point_de_la_cle,
)
from app.adresse.ventes import VentesIndisponiblesError
from app.carte import contours, nationale, proxy, tuiles
from app.carte.parcelles import (
    ParcellesIndisponiblesError,
    lire_contexte,
    lire_tuile,
)
from app.carte.schemas import (
    ContexteCarte,
    ContoursMetropole,
    GenerationCarte,
    Periode,
    ProblemeCarte,
    TuileContours,
    TuileParcelles,
    ValeursCarte,
    VentesParcelleCarte,
)
from app.carte.ventes import lire_ventes_de_la_parcelle
from app.common.exceptions import ErreurApiError
from app.common.publication_readiness import guard_publication
from app.common.schemas import MetaReponse, ProblemDetail, ReponseApi
from app.common.sources import get_meta_sources
from app.config import settings
from app.database import get_db
from app.middleware import _get_client_ip, cle_visiteur
from app.quota_refusal import MAP_UPSTREAM, MAP_VISITOR, QuotaRefusal
from app.rate_limit import _check_rate
from app.scope.dependencies import RouteHosting, get_instance_scope, hosted_datasets
from app.scope.model import InstanceScope

carte_router = APIRouter(prefix="/v1", tags=["Adresse"])

IP_BUCKET_PREFIX = "carte:ip:"
# Apart from the bucket of the images: a map view is several tiles.
PARCELLES_BUCKET_PREFIX = "carte:parcelles:ip:"
# Apart from both: the tiles of the base map are images asked by the dozen.
FOND_BUCKET_PREFIX = "carte:fond:ip:"
# Apart from the three: the sales of a parcel, the tightest of them.
VENTES_BUCKET_PREFIX = "carte:ventes:ip:"
# The national map: one bucket per route (04.11-02).
NATIONALE_GENERATION_BUCKET_PREFIX = "carte:nationale:generation:ip:"
NATIONALE_VALEURS_BUCKET_PREFIX = "carte:nationale:valeurs:ip:"
NATIONALE_CONTOURS_BUCKET_PREFIX = "carte:nationale:contours:ip:"
NATIONALE_METROPOLE_BUCKET_PREFIX = "carte:nationale:metropole:ip:"
AMONT_BUCKET = "carte:amont"
RESOLUTION_BUCKET = "carte:resolution"

_ENTETES_IMAGE = {
    "Cache-Control": "public, max-age=86400",
    "X-Content-Type-Options": "nosniff",
}
_PROBLEME_GENERIQUE = ProblemDetail.model_json_schema()
# Lowest and highest zoom of the interactive map; a tile index is below 2**z.
ZOOM_MIN = 16
ZOOM_MAX = 19
# Lowest zoom of the base map alone: the national map shows it from zoom 5
# (04.11-04); the parcels never go below ZOOM_MIN (D-21, 4.10).
FOND_ZOOM_MIN = 5
_INDICE_MAX = 2**ZOOM_MAX - 1
# Title of the validation problem of the API (app/common/exceptions.py): an
# index beyond the grid of its zoom is refused as a path parameter is.
_TITRE_VALIDATION = "Erreur de validation des donnees"


def _trop_de_demandes(refus: QuotaRefusal) -> ErreurApiError:
    return ErreurApiError(
        429,
        "Trop de demandes",
        "Reessayez dans quelques minutes.",
        headers={"Cache-Control": "no-store", "Retry-After": str(refus.retry_after)},
        quota=refus,
    )


def _seau_visiteur(request: Request, prefixe: str, limite: int) -> None:
    """One token of the visitor's bucket of a map route, or its 429."""
    visiteur = cle_visiteur(_get_client_ip(request))
    allowed, _, reset = _check_rate(f"{prefixe}{visiteur}", limite)
    if not allowed:
        raise _trop_de_demandes(QuotaRefusal(MAP_VISITOR, limite, 60, reset))


async def limite_carte(request: Request) -> None:
    """Per-visitor bucket of the route (60 a minute), spent before any read."""
    _seau_visiteur(request, IP_BUCKET_PREFIX, settings.carte_rate_limit_per_ip)


async def limite_parcelles(request: Request) -> None:
    """Per-visitor bucket of the JSON routes of the map, spent before any read.

    Their only limit: the navigation ceiling skips ``/v1/carte/`` and these
    routes are outside the quota of the address page (Q7).
    """
    _seau_visiteur(
        request, PARCELLES_BUCKET_PREFIX, settings.carte_parcelles_rate_limit_per_ip
    )


async def limite_fond(request: Request) -> None:
    """Per-visitor bucket of the base map tiles, spent before any read.

    Their only limit on the visitor's side, outside the quota of the address
    page (Q7) and apart from the buckets of the static images and of the
    parcels: a view is a dozen tiles and each move asks for more.
    """
    _seau_visiteur(request, FOND_BUCKET_PREFIX, settings.carte_fond_rate_limit_per_ip)


async def limite_ventes_carte(request: Request) -> None:
    """Per-visitor bucket of the sales of a parcel, spent before any read.

    Their only limit, outside the quota of the address page (Q7) and apart
    from the three other buckets of the map. Counted per visitor, whatever the
    address and the parcel: it is the walk from parcel to parcel it slows down.
    """
    _seau_visiteur(
        request, VENTES_BUCKET_PREFIX, settings.carte_ventes_rate_limit_per_ip
    )


def _probleme_constant(request: Request, statut: int, titre: str) -> JSONResponse:
    """Constant problem of a map route: nothing of the input is reflected."""
    gabarit = getattr(request.scope.get("route"), "path", None) or "/v1/carte"
    corps = ProblemDetail(title=titre, status=statut, instance=gabarit).model_dump(
        exclude_none=True
    )
    return JSONResponse(
        status_code=statut,
        content=corps,
        media_type="application/problem+json",
        headers=NO_STORE,
    )


def _carte_indisponible(request: Request) -> JSONResponse:
    """Constant 503: no body of image, nothing of the input reflected."""
    return _probleme_constant(request, 503, "Carte momentanement indisponible")


@carte_router.get(
    "/carte/{ban_id}/{couche}.png",
    dependencies=[Depends(limite_carte)],
    response_class=Response,
    responses={
        200: {
            "description": (
                "Image PNG de 448 x 448 px (300 m au sol autour de l'adresse)."
            ),
            "content": {
                "image/png": {"schema": {"type": "string", "format": "binary"}}
            },
        },
        404: _probleme_doc("Adresse inconnue, voie sans numero ou hors couverture."),
        429: {
            "description": "Trop de demandes (par visiteur, ou appels a la source).",
            "content": {"application/problem+json": {"schema": _PROBLEME_GENERIQUE}},
        },
        503: {
            "description": "Lecture de l'adresse ou source de la carte indisponible.",
            "content": {"application/problem+json": {"schema": _PROBLEME_GENERIQUE}},
        },
    },
    summary="Carte d'une adresse : plan ou parcelles (image)",
    description=(
        "Image PNG de 448 x 448 px centree sur l'adresse BAN, 300 m au sol, "
        "tiree du plan IGN (`plan`) ou du parcellaire cadastral (`parcelles`). "
        "Route publique, sans cle : la source est interrogee par le serveur, "
        "jamais par le visiteur, et rien du visiteur ne lui est transmis. Aucun "
        "autre parametre n'est lu. L'image est gardee 21 jours cote serveur. "
        "Source indisponible : 503 sans image."
    ),
)
async def lire_carte(
    request: Request,
    hosting: Annotated[
        RouteHosting,
        Depends(hosted_datasets("ban", departement=departement_de_la_cle)),
    ],
    db: Annotated[AsyncSession, Depends(get_db)],
    ban_id: Annotated[
        str,
        Path(
            max_length=BAN_ID_MAX_LENGTH,
            pattern=BAN_ID_PATTERN,
            description="Cle BAN servie (ex. 85191_0420_00012)",
        ),
    ],
    couche: Annotated[
        Literal["plan", "parcelles"],
        Path(description="Couche : `plan` (Plan IGN) ou `parcelles` (cadastre)"),
    ],
) -> Response:
    """The PNG of one (key, layer), from the cache or from one IGN call.

    The coverage of the BAN is checked first, hit or not: an address that left
    the scope is no longer served from the cache. The scope is read by the
    dependency, but a hit reads no address row. Known 404s are answered from
    the short negative cache before any read.
    """
    if hosting.hostings["ban"].etat != "heberge":
        return _introuvable(request, "adresse_inconnue")
    image = proxy.CACHE.get((ban_id, couche))
    if image is None:
        code = proxy.NEGATIF.get(ban_id)
        if code is not None:
            return _introuvable(request, code)
        try:
            image = await _obtenir(db, hosting, ban_id, couche)
        except VoieSansNumeroError:
            return _introuvable(request, "voie_sans_numero")
        except AdresseInconnueError:
            return _introuvable(request, "adresse_inconnue")
        except AdresseIndisponibleError:
            return probleme(
                request,
                503,
                "adresse_indisponible",
                "Adresse momentanement indisponible",
            )
        except proxy.CarteAmontIndisponibleError:
            return _carte_indisponible(request)
    return Response(content=image, media_type="image/png", headers=_ENTETES_IMAGE)


def _introuvable(
    request: Request, code: Literal["adresse_inconnue", "voie_sans_numero"]
):
    titre = "Voie sans numero" if code == "voie_sans_numero" else "Adresse inconnue"
    return probleme(request, 404, code, titre)


async def _obtenir(
    db: AsyncSession, hosting: RouteHosting, ban_id: str, couche: str
) -> bytes:
    """The image of a missed key; concurrent requests on one key share one call.

    The first request does the work; the others wait for its outcome, image or
    error, instead of each spending a resolution and an IGN call. The entry is
    dropped when the work ends, whatever the outcome, so nothing outlives it.
    """
    cle = (ban_id, couche)
    en_cours = proxy.EN_COURS.get(cle)
    if en_cours is not None:
        # The scope was read in this session: give the connection back before
        # waiting for another request's IGN call.
        await db.rollback()
        return await asyncio.shield(en_cours)
    futur: asyncio.Future[bytes] = asyncio.get_running_loop().create_future()
    proxy.EN_COURS[cle] = futur
    try:
        image = await _produire(db, hosting, ban_id, couche)
    except BaseException as exc:
        futur.set_exception(
            exc if isinstance(exc, Exception) else proxy.CarteAmontIndisponibleError()
        )
        futur.exception()  # nobody may be waiting: mark the error as retrieved
        raise
    else:
        futur.set_result(image)
        return image
    finally:
        proxy.EN_COURS.pop(cle, None)


async def _produire(
    db: AsyncSession, hosting: RouteHosting, ban_id: str, couche: str
) -> bytes:
    """Resolve the point, release the transaction, call the IGN, keep the image."""
    _depenser(RESOLUTION_BUCKET, settings.carte_rate_limit_resolution)
    try:
        point = await point_de_la_cle(db, ban_id, hosting)
    except VoieSansNumeroError:
        proxy.NEGATIF[ban_id] = "voie_sans_numero"
        raise
    except AdresseInconnueError:
        proxy.NEGATIF[ban_id] = "adresse_inconnue"
        raise
    if point is None:
        proxy.NEGATIF[ban_id] = "adresse_inconnue"
        raise AdresseInconnueError
    # Read-only so far: give the connection back before waiting for the IGN, as
    # the report does (app/rapport/service.py).
    await db.rollback()
    _depenser(AMONT_BUCKET, settings.carte_rate_limit_amont)
    image = await proxy.telecharger_carte(couche, point.lon, point.lat)
    proxy.CACHE[(ban_id, couche)] = image
    return image


def _depenser(seau: str, limite: int) -> None:
    """One token of a global bucket, or the 429 of the route."""
    allowed, _, reset = _check_rate(seau, limite)
    if not allowed:
        raise _trop_de_demandes(QuotaRefusal(MAP_UPSTREAM, limite, 60, reset))


def _entetes_donnees(*etats: str) -> dict[str, str]:
    """Cache header of a JSON answer of the map, chosen from its states.

    Stable states (a value, out of coverage) make an answer every visitor may
    share for a while. One ``temporary_error`` and it is never stored: a cached
    outage would outlive the outage (T-04.10-36).
    """
    if "temporary_error" in etats:
        return {**NO_STORE, "X-Content-Type-Options": "nosniff"}
    return {
        "Cache-Control": f"public, max-age={settings.carte_parcelles_cache_secondes}",
        "X-Content-Type-Options": "nosniff",
    }


@carte_router.get(
    "/carte/parcelles/{z}/{x}/{y}",
    dependencies=[Depends(limite_parcelles)],
    response_model=ReponseApi[TuileParcelles],
    responses={
        422: {
            "description": "Zoom hors de 16 a 19, ou indice hors de la grille du zoom.",
            "content": {"application/problem+json": {"schema": _PROBLEME_GENERIQUE}},
        },
        429: {
            "description": "Trop de demandes (par visiteur) ; en-tete Retry-After.",
            "content": {"application/problem+json": {"schema": _PROBLEME_GENERIQUE}},
        },
        503: {
            "description": "Lecture du cadastre indisponible.",
            "content": {"application/problem+json": {"schema": _PROBLEME_GENERIQUE}},
        },
    },
    summary="Parcelles cadastrales d'une tuile de la carte (GeoJSON)",
    description=(
        "Toutes les parcelles de la base qui touchent la tuile `z/x/y` (grille "
        "Web Mercator, zoom 16 a 19), chacune entiere, sans plafond : surface "
        "cadastrale (nulle si absente), point d'etiquette dans la parcelle et "
        "nombre de ventes DVF distinctes sur la periode servie. Une parcelle a "
        "cheval sur deux tuiles est servie par les deux. Route publique, sans "
        "cle, avec sa propre limite par visiteur. Hors couverture, aucune "
        "parcelle, surface absente et panne sont quatre reponses distinctes ; "
        "une panne des ventes laisse les parcelles servies, sans comptes, et "
        "la reponse n'est alors pas mise en cache. Ni prix, ni date, ni "
        "identifiant de vente."
    ),
)
async def lire_parcelles_tuile(
    request: Request,
    hosting: Annotated[RouteHosting, Depends(hosted_datasets("cadastre", "dvf"))],
    scope: Annotated[InstanceScope, Depends(get_instance_scope)],
    db: Annotated[AsyncSession, Depends(get_db)],
    z: Annotated[
        int, Path(ge=ZOOM_MIN, le=ZOOM_MAX, description="Zoom de la tuile, 16 a 19")
    ],
    x: Annotated[
        int, Path(ge=0, le=_INDICE_MAX, description="Colonne, inferieure a 2^z")
    ],
    y: Annotated[
        int, Path(ge=0, le=_INDICE_MAX, description="Ligne, inferieure a 2^z")
    ],
) -> JSONResponse:
    """The parcels of one tile; the bucket is spent before, then the reader runs."""
    if max(x, y) >= 2**z:
        return _probleme_constant(request, 422, _TITRE_VALIDATION)
    try:
        tuile = await lire_tuile(db, scope, hosting, z, x, y)
    except ParcellesIndisponiblesError:
        return _probleme_constant(request, 503, "Parcelles momentanement indisponibles")
    meta = MetaReponse.model_validate(get_meta_sources(["cadastre", "dvf"]))
    corps = ReponseApi(donnees=tuile, meta=meta)
    return JSONResponse(
        content=corps.model_dump(mode="json"),
        headers=_entetes_donnees(tuile.parcelles.etat, tuile.ventes.etat),
    )


@carte_router.get(
    "/carte/{ban_id}/contexte",
    dependencies=[Depends(limite_parcelles)],
    response_model=ReponseApi[ContexteCarte],
    responses={
        404: _probleme_doc("Adresse inconnue, voie sans numero ou hors couverture."),
        422: {
            "description": "Cle BAN mal formee.",
            "content": {"application/problem+json": {"schema": _PROBLEME_GENERIQUE}},
        },
        429: {
            "description": "Trop de demandes (par visiteur) ; en-tete Retry-After.",
            "content": {"application/problem+json": {"schema": _PROBLEME_GENERIQUE}},
        },
        503: _probleme_doc("Lecture de l'adresse indisponible."),
    },
    summary="Contexte de la carte d'une adresse : centre, emprise, parcelle",
    description=(
        "Ce sur quoi s'ouvre la carte interactive d'une adresse : le point BAN "
        "(centre), l'emprise dans laquelle la carte se deplace (un carre "
        "autour du point, qui contient la vue la plus large au zoom 16), la "
        "parcelle cadastrale qui contient le point (jamais la plus proche ; "
        "point hors parcelle et parcelles multiples sont des etats types), "
        "l'etat des parcelles et des ventes pour le departement de l'adresse, "
        "la periode des ventes, le millesime du cadastre et le credit du fond "
        "de carte. Route publique, sans cle, sur la limite par visiteur des "
        "tuiles de parcelles. Jamais mise en cache."
    ),
)
async def lire_contexte_carte(
    request: Request,
    hosting: Annotated[
        RouteHosting,
        Depends(
            hosted_datasets("ban", "cadastre", "dvf", departement=departement_de_la_cle)
        ),
    ],
    db: Annotated[AsyncSession, Depends(get_db)],
    ban_id: Annotated[
        str,
        Path(
            max_length=BAN_ID_MAX_LENGTH,
            pattern=BAN_ID_PATTERN,
            description="Cle BAN servie (ex. 85191_0420_00012)",
        ),
    ],
) -> JSONResponse:
    """The context of one address; the same constant 404s as its static map."""
    try:
        contexte = await lire_contexte(db, hosting, ban_id)
    except VoieSansNumeroError:
        return _introuvable(request, "voie_sans_numero")
    except AdresseInconnueError:
        return _introuvable(request, "adresse_inconnue")
    except AdresseIndisponibleError:
        return probleme(
            request, 503, "adresse_indisponible", "Adresse momentanement indisponible"
        )
    if contexte is None:
        return _introuvable(request, "adresse_inconnue")
    meta = MetaReponse.model_validate(get_meta_sources(["ban", "cadastre", "dvf"]))
    corps = ReponseApi(donnees=contexte, meta=meta)
    return JSONResponse(
        content=corps.model_dump(mode="json"),
        headers={**NO_STORE, "X-Content-Type-Options": "nosniff"},
    )


@carte_router.get(
    "/carte/fond/{z}/{x}/{y}.png",
    dependencies=[Depends(limite_fond)],
    response_class=Response,
    responses={
        200: {
            "description": "Tuile PNG de 256 x 256 px du Plan IGN.",
            "content": {
                "image/png": {"schema": {"type": "string", "format": "binary"}}
            },
        },
        404: {
            "description": "Tuile hors du territoire servi.",
            "content": {"application/problem+json": {"schema": _PROBLEME_GENERIQUE}},
        },
        422: {
            "description": "Zoom hors de 5 a 19, ou indice hors de la grille du zoom.",
            "content": {"application/problem+json": {"schema": _PROBLEME_GENERIQUE}},
        },
        429: {
            "description": (
                "Trop de demandes (par visiteur, ou appels a la source) ; "
                "en-tete Retry-After."
            ),
            "content": {"application/problem+json": {"schema": _PROBLEME_GENERIQUE}},
        },
        503: {
            "description": "Lecture du territoire ou source du fond indisponible.",
            "content": {"application/problem+json": {"schema": _PROBLEME_GENERIQUE}},
        },
    },
    summary="Fond de la carte : une tuile du Plan IGN (image)",
    description=(
        "Tuile PNG de 256 x 256 px du Plan IGN, grille Web Mercator `z/x/y`, "
        "zoom 5 a 19 : le fond de la carte nationale et de la carte interactive. "
        "Route publique, sans "
        "cle, avec sa propre limite par visiteur. La tuile est demandee a la "
        "source par le serveur, jamais par le visiteur, et rien du visiteur ne "
        "lui est transmis ; la couche est fixe et aucun autre parametre n'est "
        "lu. Seules les tuiles du territoire heberge sont relayees : ailleurs, "
        "404 sans appel a la source. La tuile est gardee 21 jours cote "
        "serveur. Source indisponible : 503 sans image, jamais une tuile vide."
    ),
)
async def lire_fond(
    request: Request,
    hosting: Annotated[RouteHosting, Depends(hosted_datasets("ban"))],
    scope: Annotated[InstanceScope, Depends(get_instance_scope)],
    db: Annotated[AsyncSession, Depends(get_db)],
    z: Annotated[
        int,
        Path(ge=FOND_ZOOM_MIN, le=ZOOM_MAX, description="Zoom de la tuile, 5 a 19"),
    ],
    x: Annotated[
        int, Path(ge=0, le=_INDICE_MAX, description="Colonne, inferieure a 2^z")
    ],
    y: Annotated[
        int, Path(ge=0, le=_INDICE_MAX, description="Ligne, inferieure a 2^z")
    ],
) -> Response:
    """One tile of the base map, from the cache or from one IGN call.

    The scope is read by the dependency; beyond it a kept tile reads nothing.
    A missed one costs one read of the referential, which decides the
    territory before anything is asked, then the connection is given back
    before the wait. Refusal (404), limit (429) and outage (503) never merge,
    and none of them is an image.
    """
    if max(x, y) >= 2**z:
        return _probleme_constant(request, 422, _TITRE_VALIDATION)
    # Coverage first, kept tile or not: nothing is relayed once the BAN left
    # the scope.
    if not hosting.hosts("ban"):
        return _hors_territoire(request)
    image = tuiles.CACHE.get((z, x, y))
    if image is None:
        try:
            if not await tuiles.dans_le_territoire(db, scope, z, x, y):
                return _hors_territoire(request)
        except tuiles.TerritoireIndisponibleError:
            return _carte_indisponible(request)
        # Read-only so far: give the connection back before waiting for the
        # IGN, or for the request that is already asking it for this tile.
        await db.rollback()
        try:
            image = await tuiles.obtenir_tuile(z, x, y)
        except tuiles.BudgetAmontEpuiseError as exc:
            limite = settings.carte_fond_rate_limit_amont
            refus = QuotaRefusal(MAP_UPSTREAM, limite, 60, exc.reset)
            raise _trop_de_demandes(refus) from exc
        except proxy.CarteAmontIndisponibleError:
            return _carte_indisponible(request)
    return Response(content=image, media_type="image/png", headers=_ENTETES_IMAGE)


def _hors_territoire(request: Request) -> JSONResponse:
    """Constant 404: the sea and a land we do not host answer the same."""
    return _probleme_constant(request, 404, "Tuile hors du territoire servi")


@carte_router.get(
    "/carte/{ban_id}/parcelle/{id_parcelle}/ventes",
    dependencies=[Depends(limite_ventes_carte)],
    response_model=ReponseApi[VentesParcelleCarte],
    responses={
        404: _probleme_ou_validation_doc(
            "Parcelle introuvable autour de cette adresse (meme reponse pour une "
            "adresse inconnue, une parcelle inconnue et une parcelle hors de "
            "l'emprise, sans `code`) ; page hors limites (`page_hors_limites`)."
        ),
        409: _probleme_doc("Generation DVF changee : revenir a la page 1."),
        422: {
            "description": "Cle BAN, identifiant de parcelle, page ou jeton invalide.",
            "content": {"application/problem+json": {"schema": _PROBLEME_GENERIQUE}},
        },
        429: {
            "description": "Trop de demandes (par visiteur) ; en-tete Retry-After.",
            "content": {"application/problem+json": {"schema": _PROBLEME_GENERIQUE}},
        },
        503: _probleme_doc("Ventes indisponibles (publication DVF non validee)."),
    },
    summary="Ventes DVF d'une parcelle de la carte d'une adresse",
    description=(
        "Mutations DVF distinctes d'une parcelle cadastrale choisie sur la "
        "carte interactive d'une adresse, 5 par page, de la plus recente a la "
        "plus ancienne, au format des ventes de la fiche adresse et avec la "
        "meme regle : le prix d'une vente isolee recente (24 mois avant la "
        "derniere date DVF importee) n'est jamais servi. La route ne repond "
        "que pour une parcelle qui touche l'emprise de deplacement de la carte "
        "de l'adresse nommee, calculee par le serveur ; ailleurs, un seul 404, "
        "qui ne dit pas si l'adresse ou la parcelle existent. Aucune vente "
        "n'est identifiee ni rattachee a un logement. `groupes` suit `ventes` "
        "rang pour rang. Zero vente, hors couverture et panne (503) sont trois "
        "reponses distinctes. Route publique, sans cle, avec sa propre limite "
        "par visiteur, plus serree que celle des tuiles. Le jeton `vg` de la "
        "reponse est repris par les liens de page ; un jeton perime est refuse "
        "(409). Jamais mise en cache."
    ),
)
async def lire_ventes_parcelle_carte(
    request: Request,
    hosting: Annotated[
        RouteHosting,
        Depends(
            hosted_datasets("ban", "cadastre", "dvf", departement=departement_de_la_cle)
        ),
    ],
    scope: Annotated[InstanceScope, Depends(get_instance_scope)],
    db: Annotated[AsyncSession, Depends(get_db)],
    ban_id: Annotated[
        str,
        Path(
            max_length=BAN_ID_MAX_LENGTH,
            pattern=BAN_ID_PATTERN,
            description="Cle BAN servie (ex. 85191_0420_00012)",
        ),
    ],
    id_parcelle: Annotated[
        str,
        Path(
            pattern=r"^[0-9A-Z]{14}$",
            description="Identifiant cadastral de la parcelle, 14 caracteres",
        ),
    ],
    page: Annotated[
        int, Query(ge=1, le=100_000, description="Page (5 ventes par page)")
    ] = 1,
    vg: Annotated[
        str | None,
        Query(
            max_length=16,
            pattern=GENERATION_PATTERN,
            description="Jeton de generation DVF repris des liens de page",
        ),
    ] = None,
) -> JSONResponse:
    """The sales of one parcel around one address; constant problems.

    The bucket is spent before, then the reader decides whether the pair of
    the path is served. Nothing else of the request is read: no bounds, no
    page size, no parcel list comes from the visitor.
    """
    try:
        resultat = await lire_ventes_de_la_parcelle(
            db, scope, hosting, ban_id, id_parcelle, page, vg
        )
    except GenerationChangeeError:
        return probleme(request, 409, "generation_changee", "Ventes DVF mises a jour")
    except PageHorsLimitesError:
        return probleme(request, 404, "page_hors_limites", "Page hors limites")
    except VentesIndisponiblesError:
        return probleme(
            request, 503, "ventes_indisponibles", "Ventes momentanement indisponibles"
        )
    if resultat is None:
        return _probleme_constant(
            request, 404, "Parcelle introuvable autour de cette adresse"
        )
    meta = MetaReponse.model_validate(get_meta_sources(["dvf", "cadastre"]))
    corps = ReponseApi(donnees=resultat, meta=meta)
    return JSONResponse(
        content=corps.model_dump(mode="json"),
        headers={**NO_STORE, "X-Content-Type-Options": "nosniff"},
    )


# --- National map (04.11-02) ---------------------------------------------------

_NOSNIFF = {"X-Content-Type-Options": "nosniff"}
# A file of values never changes for its key: a new key is a new
# URL, given by the pointer.
_IMMUABLE = {"Cache-Control": "public, max-age=31536000, immutable", **_NOSNIFF}
# How long a client waits before asking again during an outage of the map.
RETRY_PANNE_SECONDES = 60
# Generations are the UUIDs of ``etl_publications``, as PostgreSQL prints them.
GENERATION_UUID_PATTERN = (
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"
)
_GENERATION_UUID = re.compile(GENERATION_UUID_PATTERN)
_PROBLEME_CARTE = ProblemeCarte.model_json_schema()


def _probleme_nationale(
    request: Request,
    statut: int,
    titre: str,
    *,
    code: Literal["generation_perimee", "version_perimee"] | None = None,
    retry_after: int | None = None,
) -> JSONResponse:
    """Constant problem of the national map, never stored, nothing reflected."""
    gabarit = getattr(request.scope.get("route"), "path", None) or "/v1/carte"
    modele = (
        ProblemeCarte(title=titre, status=statut, instance=gabarit, code=code)
        if code is not None
        else ProblemDetail(title=titre, status=statut, instance=gabarit)
    )
    entetes = {**NO_STORE, **_NOSNIFF}
    if retry_after is not None:
        entetes["Retry-After"] = str(retry_after)
    return JSONResponse(
        status_code=statut,
        content=modele.model_dump(exclude_none=True),
        media_type="application/problem+json",
        headers=entetes,
    )


def _carte_nationale_en_panne(request: Request) -> JSONResponse:
    """503 of an outage: no value at all, never kept, retried after a minute."""
    return _probleme_nationale(
        request,
        503,
        "Carte nationale momentanement indisponible",
        retry_after=RETRY_PANNE_SECONDES,
    )


# The pointer and the files of values serve the three sources the view reads
# (DATA-03); the contours serve the referential alone, outside the catalogue.
_SOURCES_NATIONALES = hosted_datasets(*nationale.SOURCES_DE_LA_VUE)


def _hors_couverture_nationale(request: Request) -> JSONResponse:
    """404 of an instance hosting none of the sources of the map: nothing read."""
    return _probleme_nationale(
        request, 404, "Carte nationale hors couverture de cette instance"
    )


def _limite_nationale(request: Request, prefixe: str, limite: int):
    client_ip = _get_client_ip(request)
    allowed, _, reset = _check_rate(f"{prefixe}{cle_visiteur(client_ip)}", limite)
    if not allowed:
        raise ErreurApiError(
            429,
            "Trop de demandes",
            "Reessayez dans quelques minutes.",
            headers={
                "Cache-Control": "no-store",
                "Retry-After": str(reset),
                **_NOSNIFF,
            },
            quota=QuotaRefusal(MAP_VISITOR, limite, 60, reset),
        )


async def limite_generation(request: Request) -> None:
    """Per-visitor bucket of the pointer, spent before any read.

    Its only limit: the navigation ceiling skips ``/v1/carte/``.
    """
    _limite_nationale(
        request,
        NATIONALE_GENERATION_BUCKET_PREFIX,
        settings.carte_nationale_generation_rate_limit_per_ip,
    )


async def limite_valeurs(request: Request) -> None:
    """Per-visitor bucket of the files of values, spent before any read."""
    _limite_nationale(
        request,
        NATIONALE_VALEURS_BUCKET_PREFIX,
        settings.carte_nationale_valeurs_rate_limit_per_ip,
    )


async def limite_contours(request: Request) -> None:
    """Per-visitor bucket of the tiles of contours, spent before any read."""
    _limite_nationale(
        request,
        NATIONALE_CONTOURS_BUCKET_PREFIX,
        settings.carte_nationale_contours_rate_limit_per_ip,
    )


async def limite_contours_metropole(request: Request) -> None:
    """Per-visitor bucket of the paths of the image, spent before any read."""
    _limite_nationale(
        request,
        NATIONALE_METROPOLE_BUCKET_PREFIX,
        settings.carte_nationale_contours_metropole_rate_limit_per_ip,
    )


def _en_panne(exc: HTTPException) -> bool:
    """Whether *exc* is the refusal of the publication guard (a 503)."""
    return exc.status_code == 503


_REPONSES_NATIONALES: dict[int | str, dict[str, Any]] = {
    404: {
        "description": (
            "Instance qui n'heberge aucune des sources de la carte (DVF, DPE, "
            "recensement) : aucune lecture, aucune valeur."
        ),
        "content": {"application/problem+json": {"schema": _PROBLEME_GENERIQUE}},
    },
    429: {
        "description": "Trop de demandes (par visiteur) ; en-tete Retry-After.",
        "content": {"application/problem+json": {"schema": _PROBLEME_GENERIQUE}},
    },
    503: {
        "description": (
            "Publication DVF ou DPE non validee, ou valeurs illisibles : aucune "
            "valeur ; en-tete Retry-After."
        ),
        "content": {"application/problem+json": {"schema": _PROBLEME_GENERIQUE}},
    },
}


# The four routes of the national map answer but stay out of the public schema
# and /docs until the /carte page is published (Ianis, 2026-11-29: « Les
# retirer de la doc »). Lift it here, then regenerate contracts/openapi.v1.json;
# tests/test_carte_nationale.py holds the decision.
NATIONALE_DANS_LE_SCHEMA = False


@carte_router.get(
    "/carte/nationale/generation",
    include_in_schema=NATIONALE_DANS_LE_SCHEMA,
    dependencies=[Depends(limite_generation)],
    response_model=ReponseApi[GenerationCarte],
    responses=_REPONSES_NATIONALES,
    summary="Carte nationale : generation courante des valeurs",
    description=(
        "Pointeur de la carte nationale : `generation`, cle des trois fichiers "
        "de valeurs, qui change avec chacune de leurs entrees (publications "
        "DVF, DPE et du recensement, table des codes de l'Insee, version des "
        "contours) ; la generation de "
        "la derniere publication DVF et DPE et leur date ; la version des "
        "contours, cle des tuiles ; les bornes des periodes en "
        "dates et en annees, les seuils publies (pas de mediane sous 5 "
        "ventes, pas de part sous 30 documents de classe connue), le nombre "
        "de communes de metropole qui ont des ventes mais moins que le seuil, "
        "les anciens codes de communes fusionnees comptes dans leur commune "
        "actuelle (`rattachements` : millesime des evenements sur les communes "
        "du Code officiel geographique de l'Insee, generation de leur "
        "publication, ventes et DPE rattaches, liste ancien code vers code "
        "actuel), les codes de valeur sans contour (listes, avec leur nom quand "
        "une table le donne, et leur `motif` : `hors_referentiel`, "
        "`scission_ou_retablissement`, `sans_passage`, `passage_non_charge`) "
        "et le nombre de contours sans valeur par niveau. "
        "Route publique, sans cle, avec sa propre limite par visiteur ; "
        "reponse publique pour une minute. Publication non validee ou valeurs "
        "illisibles : 503 sans valeur."
    ),
)
async def lire_generation_nationale(
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
    hosting: Annotated[RouteHosting, Depends(_SOURCES_NATIONALES)],
) -> JSONResponse:
    """The pointer, read behind the guard of both sources."""
    if hosting.none_hosted:
        return _hors_couverture_nationale(request)
    try:
        await guard_publication(db, list(nationale.SOURCES))
        pointeur = await nationale.lire_pointeur(db)
    except nationale.ValeursIndisponiblesError:
        return _carte_nationale_en_panne(request)
    except HTTPException as exc:
        if not _en_panne(exc):
            raise
        return _carte_nationale_en_panne(request)
    meta = nationale.meta_de_la_carte(list(nationale.SOURCES))
    corps = ReponseApi(donnees=pointeur, meta=meta)
    return JSONResponse(
        content=corps.model_dump(mode="json"),
        headers={
            "Cache-Control": (
                f"public, max-age={settings.carte_nationale_pointeur_cache_secondes}"
            ),
            **_NOSNIFF,
        },
    )


@carte_router.get(
    "/carte/nationale/valeurs/{generation}/{periode}.json",
    include_in_schema=NATIONALE_DANS_LE_SCHEMA,
    dependencies=[Depends(limite_valeurs)],
    response_model=ReponseApi[ValeursCarte],
    responses={
        404: {
            "description": (
                "Generation inconnue ou qui n'est plus la courante "
                "(`generation_perimee`) : relire le pointeur. Sans code : "
                "instance qui n'heberge aucune des sources de la carte, "
                "aucune lecture."
            ),
            "content": {"application/problem+json": {"schema": _PROBLEME_CARTE}},
        },
        422: {
            "description": "Generation mal formee ou periode inconnue.",
            "content": {"application/problem+json": {"schema": _PROBLEME_GENERIQUE}},
        },
        429: _REPONSES_NATIONALES[429],
        503: _REPONSES_NATIONALES[503],
    },
    summary="Carte nationale : valeurs de tous les lieux pour une periode",
    description=(
        "Fichier national des valeurs d'une periode, cle par la `generation` "
        "donnee par le pointeur : une ligne compacte par code (commune, "
        "arrondissement, Paris, Lyon et Marseille entiers, departement), dont "
        "les cellules sont nommees par `colonnes`. Chaque valeur voyage avec "
        "son effectif et son etat : `valeur`, `insuffisant` (effectif sous le "
        "seuil, valeur nulle), `zero`, `hors_couverture` (avec son `motif`). "
        "Derniere cellule, `n_rattaches` : ventes de la periode ou DPE de "
        "classe connue de la ligne venus d'anciens codes de communes "
        "fusionnees (nulle hors couverture). "
        "Un contour sans ligne n'est pas dans le fichier. Reponse immuable "
        "pour sa cle ; une cle qui n'est plus la courante est refusee (404), "
        "jamais servie avec les donnees d'une autre. Route "
        "publique, sans cle, avec sa propre limite par visiteur."
    ),
)
async def lire_valeurs_nationales(
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
    generation: Annotated[
        str,
        Path(
            description="Cle des fichiers (`generation` du pointeur)",
            json_schema_extra={"pattern": GENERATION_UUID_PATTERN},
        ),
    ],
    periode: Annotated[
        str,
        Path(
            description="Periode du fichier",
            json_schema_extra={"enum": list(nationale.PERIODES)},
        ),
    ],
    hosting: Annotated[RouteHosting, Depends(_SOURCES_NATIONALES)],
) -> Response:
    """One file of values; the bucket is spent before, the guard runs first.

    The path is checked here, not by the framework, so that a refusal carries
    the headers of every answer of the map and reflects nothing.
    """
    if not _GENERATION_UUID.fullmatch(generation) or periode not in nationale.PERIODES:
        return _probleme_nationale(request, 422, _TITRE_VALIDATION)
    if hosting.none_hosted:
        return _hors_couverture_nationale(request)
    try:
        await guard_publication(db, list(nationale.SOURCES))
        corps = await nationale.lire_valeurs(db, generation, cast(Periode, periode))
    except nationale.GenerationPerimeeError:
        return _probleme_nationale(
            request, 404, "Generation perimee", code="generation_perimee"
        )
    except nationale.ValeursIndisponiblesError:
        return _carte_nationale_en_panne(request)
    except HTTPException as exc:
        if not _en_panne(exc):
            raise
        return _carte_nationale_en_panne(request)
    return Response(content=corps, media_type="application/json", headers=_IMMUABLE)


_VERSION_CONTOURS = re.compile(contours.VERSION_PATTERN)
_REPONSES_CONTOURS: dict[int | str, dict[str, Any]] = {
    404: {
        "description": (
            "Version des contours inconnue ou qui n'est plus la courante "
            "(`version_perimee`) : relire le pointeur."
        ),
        "content": {"application/problem+json": {"schema": _PROBLEME_CARTE}},
    },
    422: {
        "description": "Version mal formee, zoom hors de 5 a 13 ou indice hors grille.",
        "content": {"application/problem+json": {"schema": _PROBLEME_GENERIQUE}},
    },
    429: _REPONSES_NATIONALES[429],
    503: {
        "description": "Contours illisibles : aucun contour ; en-tete Retry-After.",
        "content": {"application/problem+json": {"schema": _PROBLEME_GENERIQUE}},
    },
}


@carte_router.get(
    "/carte/nationale/contours/{version}/{z}/{x}/{y}.json",
    include_in_schema=NATIONALE_DANS_LE_SCHEMA,
    dependencies=[Depends(limite_contours)],
    response_model=ReponseApi[TuileContours],
    responses=_REPONSES_CONTOURS,
    summary="Carte nationale : contours d'une tuile (GeoJSON)",
    description=(
        "Contours des lieux dont la geometrie simplifiee pour le zoom touche la "
        "tuile `z/x/y` (grille Web Mercator), chacun entier : departements aux "
        "zooms 5 a 9 ; communes et arrondissements aux zooms 10 a 13, avec les "
        "departements ou ils se trouvent comme limites. Chaque lieu porte son "
        "code, son nom, son niveau et un point d'etiquette, jamais une valeur. "
        "Tuile en mer : collection vide. Reponse immuable pour la version des "
        "contours donnee par le pointeur ; une version qui n'est plus la "
        "courante est refusee (404). Route publique, sans cle, avec sa propre "
        "limite par visiteur."
    ),
)
async def lire_contours_tuile(
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
    version: Annotated[
        str,
        Path(
            description="Version des contours, donnee par le pointeur",
            json_schema_extra={"pattern": contours.VERSION_PATTERN},
        ),
    ],
    z: Annotated[
        int,
        Path(
            ge=contours.ZOOM_MIN,
            le=contours.ZOOM_MAX,
            description="Zoom de la tuile, 5 a 13",
        ),
    ],
    x: Annotated[int, Path(ge=0, description="Colonne, inferieure a 2^z")],
    y: Annotated[int, Path(ge=0, description="Ligne, inferieure a 2^z")],
) -> Response:
    """One tile of contours; the bucket is spent before, then the reader runs."""
    if not _VERSION_CONTOURS.fullmatch(version) or max(x, y) >= 2**z:
        return _probleme_nationale(request, 422, _TITRE_VALIDATION)
    try:
        corps = await contours.lire_tuile(db, version, z, x, y)
    except contours.VersionPerimeeError:
        return _probleme_nationale(
            request, 404, "Version perimee", code="version_perimee"
        )
    except contours.ContoursIndisponiblesError:
        return _carte_nationale_en_panne(request)
    return Response(content=corps, media_type="application/json", headers=_IMMUABLE)


@carte_router.get(
    "/carte/nationale/contours/{version}/metropole.json",
    include_in_schema=NATIONALE_DANS_LE_SCHEMA,
    dependencies=[Depends(limite_contours_metropole)],
    response_model=ReponseApi[ContoursMetropole],
    responses={
        **_REPONSES_CONTOURS,
        422: {
            "description": "Version mal formee.",
            "content": {"application/problem+json": {"schema": _PROBLEME_GENERIQUE}},
        },
    },
    summary="Carte nationale : chemins de la France metropolitaine (image)",
    description=(
        "Chemins SVG de la France metropolitaine pour l'image partageable de "
        "la carte : une ligne compacte par lieu (code, niveau, chemin), "
        "communes, arrondissements et departements pour leurs limites, en "
        "Lambert-93 (`projection`), simplifies a `tolerance_m` metres et "
        "arrondis a 100 m ; l'ordonnee d'un chemin SVG compte vers le bas. "
        "`emprise` contient tous les chemins. Aucune valeur. Reponse immuable "
        "pour la version des contours donnee par le pointeur ; une version "
        "qui n'est plus la courante est refusee (404). Route publique, sans "
        "cle, avec sa propre limite par visiteur."
    ),
)
async def lire_contours_metropole(
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
    version: Annotated[
        str,
        Path(
            description="Version des contours, donnee par le pointeur",
            json_schema_extra={"pattern": contours.VERSION_PATTERN},
        ),
    ],
) -> Response:
    """The paths of the image; the bucket is spent before, then the reader runs."""
    if not _VERSION_CONTOURS.fullmatch(version):
        return _probleme_nationale(request, 422, _TITRE_VALIDATION)
    try:
        corps = await contours.lire_metropole(db, version)
    except contours.VersionPerimeeError:
        return _probleme_nationale(
            request, 404, "Version perimee", code="version_perimee"
        )
    except contours.ContoursIndisponiblesError:
        return _carte_nationale_en_panne(request)
    return Response(content=corps, media_type="application/json", headers=_IMMUABLE)
