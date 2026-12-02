"""Benchmark of each searchable indicator: median and served communes (plan 04.14-10).

For each of the nineteen whitelisted indicators: the median of the communes of
the scope that serve a value, how many serve one, and how many communes the
scope holds. One statement on ``v_commune_synthese``, behind the same
publication barrier as the search, each value masked where the source of its
indicator is not hosted, as the search and the fiche mask it. An indicator
hosted nowhere in the scope, or served by no commune, has no benchmark: never a
zero. A class indicator (zone ABC, DPE class) has a count, no median.

The arrondissements of Paris, Lyon and Marseille are not counted (the join on
the referential, as the search lists them). Kept per publication: the current
generation of each commune source and the served departements make the key,
so a new publication is read again and nothing else is.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.commune.queries import synthese_sous_barriere
from app.recherche.criteres import INDICATEURS

_TERRITOIRE = (
    "CASE WHEN v.code_insee LIKE '97%' THEN left(v.code_insee, 3) "
    "ELSE left(v.code_insee, 2) END"
)
_GENERATIONS = text(
    "SELECT dataset_name, max(id) AS publication FROM etl_publications "
    "WHERE dataset_name = ANY(CAST(:sources AS text[])) GROUP BY dataset_name"
)
# One entry per key; a new publication or scope adds one (a handful at most).
_CACHE: dict[tuple, dict[str, "Repere | None"]] = {}
_CACHE_MAX = 8


@dataclass(frozen=True)
class Repere:
    mediane: float | None
    communes_servies: int
    communes: int


def construire_sql(heberges: Mapping[str, Sequence[str]]) -> tuple[str, dict[str, Any]]:
    """The select of the benchmarks; *heberges*: key -> territories hosting it."""
    params: dict[str, Any] = {}
    colonnes, agregats = [], ["'communes', count(*)"]
    for i, (cle, definition) in enumerate(INDICATEURS.items()):
        params[f"h{i}"] = list(heberges.get(cle, ()))
        colonnes.append(
            f"CASE WHEN {_TERRITOIRE} = ANY(:h{i}) THEN v.{definition.colonne} "
            f"END AS c{i}"
        )
        agregats.append(f"'n{i}', count(c{i})")
        if definition.numerique:
            agregats.append(
                f"'m{i}', percentile_cont(0.5) WITHIN GROUP (ORDER BY c{i})"
            )
    select = f"""
        , base AS MATERIALIZED (
            SELECT {", ".join(colonnes)}
            FROM v_commune_synthese v
            JOIN geo_communes g ON g.code = v.code_insee
            WHERE (SELECT ready FROM readiness) AND {_TERRITOIRE} = ANY(:territoires)
        )
        SELECT r.ready,
            CASE WHEN r.ready THEN (
                SELECT jsonb_build_object({", ".join(agregats)}) FROM base
            ) END AS reperes
        FROM readiness r
    """
    return select, params


def _arrondi(valeur: float | None) -> float | None:
    return None if valeur is None else round(float(valeur), 2)


def lire_reperes(
    brut: Mapping[str, Any] | None, heberges: Mapping[str, Sequence[str]]
) -> dict[str, Repere | None]:
    """Key -> benchmark, None where the indicator is hosted or served nowhere."""
    brut = brut or {}
    communes = int(brut.get("communes") or 0)
    sortie: dict[str, Repere | None] = {}
    for i, (cle, definition) in enumerate(INDICATEURS.items()):
        servies = int(brut.get(f"n{i}") or 0)
        if not heberges.get(cle) or servies == 0:
            sortie[cle] = None
            continue
        mediane = _arrondi(brut.get(f"m{i}")) if definition.numerique else None
        sortie[cle] = Repere(mediane, servies, communes)
    return sortie


async def reperes(
    db: AsyncSession,
    servis: Sequence[str],
    heberges: Mapping[str, Sequence[str]],
    sources: Sequence[str],
) -> dict[str, Repere | None]:
    """The benchmarks of the served departements, read once per publication."""
    if not servis or not sources:
        return dict.fromkeys(INDICATEURS)
    generations = (
        (await db.execute(_GENERATIONS, {"sources": list(sources)})).mappings().all()
    )
    cle = (
        tuple(sorted((g["dataset_name"], g["publication"]) for g in generations)),
        tuple(servis),
        tuple((k, tuple(v)) for k, v in sorted(heberges.items())),
    )
    if cle in _CACHE:
        return _CACHE[cle]
    select, params = construire_sql(heberges)
    params["territoires"] = list(servis)
    ligne = await synthese_sous_barriere(db, sources, select, params)
    lus = lire_reperes(ligne["reperes"], heberges)
    if len(_CACHE) >= _CACHE_MAX:
        _CACHE.clear()
    _CACHE[cle] = lus
    return lus
