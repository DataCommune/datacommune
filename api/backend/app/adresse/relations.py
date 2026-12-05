"""Parcel relation of an address: the parcel that contains the BAN point.

One rule shared by the identity and every enrichment of the address page
(Ianis, 2026-10-02, N-02): the parcel is the one containing the BAN point,
read through :func:`app.cadastre.queries.parcelle_par_point` (every
candidate, no ``LIMIT 1``). The nearest-parcel fallback of ``/v1/resolve``
is never used here.

``ETAPES_PARCELLE`` is an ordered tuple of step functions. A step returns a
conclusive relation, or ``None`` for « no candidate »; when every step
returns ``None`` the relation is ``point_hors_parcelle``.

P-PARCELLE (open, Ianis): a step « parcel declared by the BAN » would be
appended after :func:`etape_point` with its own ``rattachement`` value;
nothing of it is coded in phase 4.
"""

import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Literal

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.adresse.blocs import lire_bloc
from app.adresse.schemas import RelationParcelle
from app.cadastre.queries import parcelle_par_point
from app.resolve import telemetry
from app.scope.dependencies import RouteHosting

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class PointBan:
    """Internal BAN point of an address; never serialized."""

    lon: float
    lat: float


EtapeParcelle = Callable[[AsyncSession, PointBan], Awaitable[RelationParcelle | None]]


async def etape_point(
    session: AsyncSession, point: PointBan
) -> RelationParcelle | None:
    """Parcels containing the BAN point: one, several, or no candidate."""
    candidats = await parcelle_par_point(session, point.lat, point.lon)
    if not candidats:
        return None
    if len(candidats) == 1:
        return RelationParcelle(
            etat="unique",
            id_parcelle=candidats[0]["id_parcelle"],
            nombre_candidats=1,
            rattachement="parcelle_du_point",
        )
    return RelationParcelle(
        etat="ambigue", nombre_candidats=len(candidats), motif="parcelles_multiples"
    )


ETAPES_PARCELLE: tuple[EtapeParcelle, ...] = (etape_point,)


async def resoudre_parcelle(
    session: AsyncSession, point: PointBan, hosting: RouteHosting
) -> RelationParcelle:
    """Parcel relation of *point*, cadastre read only where it is hosted.

    The steps run in a savepoint: a cadastre failure gives ``indisponible``
    and never breaks the identity.
    """
    cadastre = hosting.hostings["cadastre"]
    if cadastre.etat != "heberge":
        return RelationParcelle(etat="hors_couverture", motif=cadastre.motif)
    try:
        async with session.begin_nested():
            for etape in ETAPES_PARCELLE:
                relation = await etape(session, point)
                if relation is not None:
                    return relation
    except Exception as exc:  # noqa: BLE001
        telemetry.emit_resolve_event(
            logger,
            "address_parcel_read_failed",
            level=logging.WARNING,
            error_code=telemetry.error_code_for(exc),
        )
        return RelationParcelle(etat="indisponible")
    return RelationParcelle(etat="point_hors_parcelle", motif="point_hors_parcelle")


@dataclass(frozen=True)
class BatimentsParcelle:
    """Buildings on one parcel: all of them, and those not declared annexes."""

    total: int
    hors_annexe: int


# A building is on the parcel when the parcel covers its point on surface
# (same rule as block J of ``scripts/mesure_dpe_documents.py``). Every
# building is counted, without LIMIT; an unknown use (NULL) is not an annex
# (P-D110-NULL, Ianis 2026-10-02). ``batiments_par_point`` (nearest, LIMIT)
# is never used for a count. The buildings partition is taken from the bound
# ``:department``, never from the CTE: through the CTE the planner keeps the
# 103 partitions of ``batiments`` (and locks them with their indexes), which
# saturated the CPU and the lock table in the k6 firing of 2026-11-02.
_BATIMENTS_SUR_PARCELLE = text("""
    WITH parcelle AS (
        SELECT p.geometrie
        FROM parcelles AS p
        WHERE p.id_parcelle = :id_parcelle
          AND p.code_departement = :department
    )
    SELECT (SELECT count(*) FROM parcelle) AS parcelles,
           count(b.cleabs) AS total,
           count(b.cleabs) FILTER (
               WHERE b.usage_1 IS DISTINCT FROM 'Annexe'
           ) AS hors_annexe
    FROM parcelle AS p
    JOIN batiments AS b
      ON b.code_departement = :department
     AND ST_Intersects(b.geometrie, p.geometrie)
     AND ST_Covers(p.geometrie, ST_PointOnSurface(b.geometrie))
""")


def departement_de_parcelle(id_parcelle: str) -> str:
    """Partition of a parcel id: three characters overseas, else two."""
    return id_parcelle[:3] if id_parcelle.startswith("97") else id_parcelle[:2]


async def batiments_sur_parcelle(
    session: AsyncSession, id_parcelle: str
) -> BatimentsParcelle | None:
    """Count of the buildings on *id_parcelle*; None when the parcel is not
    one row of the cadastre (unknown, never zero).

    Call it inside its own savepoint (``app.adresse.blocs.lire_bloc``): a
    failure of the buildings relation must leave the other blocks served.
    Reused by 04-06 (« {n} bâtiments sur la parcelle »).
    """
    result = await session.execute(
        _BATIMENTS_SUR_PARCELLE,
        {
            "id_parcelle": id_parcelle,
            "department": departement_de_parcelle(id_parcelle),
        },
    )
    rows = result.mappings().all()
    if len(rows) != 1 or rows[0]["parcelles"] != 1:
        return None
    return BatimentsParcelle(
        total=int(rows[0]["total"]), hors_annexe=int(rows[0]["hors_annexe"])
    )


# A3 (Gemini P1-4, 2026-12-03): the parcel of the one building the RNB links to
# the BAN key, read for the report when the point names no usable parcel.
# Measured on CT 102 (1 % of the points of 44 and 85): the principal parcel of
# that building is within 5 m of the point in 95-97 % of the cases, within
# 15 m in 98-99 %. Beyond the bound, nothing is retained.
BORNE_RNB_M = 15.0

RaisonRnb = Literal["point_hors_parcelle", "parcelle_sans_batiment"]


@dataclass(frozen=True)
class ParcelleDuBatimentRnb:
    """The parcel of the building the RNB links to the address, retained in
    place of the parcel of the point, and why; never served as the identity.
    """

    id_parcelle: str
    id_rnb: str
    distance_m: float
    raison: RaisonRnb
    parcelle_du_point: str | None

    def relation(self) -> RelationParcelle:
        # Read by the report themes only: the served identity keeps the
        # strict relation of the point (N-02), so no new ``rattachement``.
        return RelationParcelle(
            etat="unique", id_parcelle=self.id_parcelle, nombre_candidats=1
        )


# Exactly one RNB building linked to the key, of any status: two rows are
# enough to know the link is not one (same rule as the RNB field, C52).
_LIEN_RNB_DE_LA_CLE = text("""
    SELECT id_rnb, statut, parcelles[1] AS principale
    FROM rnb_liens
    WHERE cle_ban = :ban_id
    ORDER BY id_rnb
    LIMIT 2
""")

_DISTANCE_PARCELLE = text("""
    SELECT ST_Distance(
        p.geometrie::geography,
        ST_SetSRID(ST_MakePoint(:lon, :lat), 4326)::geography
    ) AS distance_m
    FROM parcelles AS p
    WHERE p.id_parcelle = :id_parcelle
      AND p.code_departement = :department
""")


def raison_rnb(
    relation: RelationParcelle | None, batiments: BatimentsParcelle | None
) -> RaisonRnb | None:
    """Why the parcel of the point is not usable as the parcel of the address:
    no parcel under the point, or a parcel without any building; None
    otherwise (several parcels stay ambiguous, an outage stays one)."""
    if relation is None:
        return None
    if relation.etat == "point_hors_parcelle":
        return "point_hors_parcelle"
    if relation.etat == "unique" and batiments is not None and batiments.total == 0:
        return "parcelle_sans_batiment"
    return None


async def parcelle_du_batiment_rnb(
    session: AsyncSession,
    ban_id: str,
    point: PointBan,
    relation: RelationParcelle,
    raison: RaisonRnb,
) -> ParcelleDuBatimentRnb | None:
    """The principal parcel of the one constructed building the RNB links to
    *ban_id*, when it is another parcel than the one of the point and lies
    within :data:`BORNE_RNB_M` of the point; None otherwise.

    Call it inside a guarded block of ``rnb`` and ``cadastre``.
    """
    liens = (await session.execute(_LIEN_RNB_DE_LA_CLE, {"ban_id": ban_id})).all()
    if len(liens) != 1:
        return None
    id_rnb, statut, principale = liens[0]
    if statut != "constructed" or not principale:
        return None
    if principale == relation.id_parcelle:
        return None
    distances = (
        await session.execute(
            _DISTANCE_PARCELLE,
            {
                "lon": point.lon,
                "lat": point.lat,
                "id_parcelle": principale,
                "department": departement_de_parcelle(principale),
            },
        )
    ).all()
    if len(distances) != 1 or distances[0][0] is None:
        return None
    distance_m = float(distances[0][0])
    if distance_m > BORNE_RNB_M:
        return None
    return ParcelleDuBatimentRnb(
        id_parcelle=principale,
        id_rnb=id_rnb,
        distance_m=distance_m,
        raison=raison,
        parcelle_du_point=relation.id_parcelle,
    )


async def retenir_parcelle_rnb(
    session: AsyncSession,
    ban_id: str,
    point: PointBan | None,
    relation: RelationParcelle | None,
    hosting: RouteHosting,
) -> ParcelleDuBatimentRnb | None:
    """The A3 parcel retained in place of the parcel of the point, or None.

    The one rule of the report themes of the parcel and of the sales list of
    the address page (D3 of the 2026-12-05 recipe, Ianis : « Aligner »), so
    both read the same parcel. Read under the guards of ``batiments``, ``rnb``
    and ``cadastre``; a source not hosted, not declared by the route, or in
    outage keeps the strict relation, never a guess.
    """
    hostings = hosting.hostings

    def heberge(cle: str) -> bool:
        return cle in hostings and hostings[cle].etat == "heberge"

    if relation is None or point is None:
        return None
    if not (heberge("rnb") and heberge("cadastre")):
        return None
    batiments = None
    if relation.etat == "unique" and relation.id_parcelle:
        if not heberge("batiments"):
            return None
        id_parcelle = relation.id_parcelle
        bloc_batiments = await lire_bloc(
            session,
            ["batiments", "cadastre"],
            lambda: batiments_sur_parcelle(session, id_parcelle),
        )
        batiments = bloc_batiments.valeur
    raison = raison_rnb(relation, batiments)
    if raison is None:
        return None
    bloc = await lire_bloc(
        session,
        ["rnb", "cadastre"],
        lambda: parcelle_du_batiment_rnb(session, ban_id, point, relation, raison),
    )
    return bloc.valeur
