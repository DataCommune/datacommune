"""Values of the national map, read in ``v_carte_valeurs`` (04.11-02).

Two readings, both made by the routes after ``guard_publication`` of DVF and
DPE, in the same guarded transaction (I-7):

- :func:`lire_pointeur`: the current generations (``etl_publications``, the
  UUID of the latest publication of each source, never an OID token) and what
  the page needs before any file: the bounds of the periods, the published
  thresholds, the communes under the threshold (T-07), the codes of value
  without a contour and the contours without a value (D-06);
- :func:`lire_valeurs`: the file of one period, keyed by :func:`cle_des_valeurs`:
  one UUID derived from every input that can change what the files serve (the
  generations of the publications whose tables the view reads, the version of
  the contours, the definition of the view and the form of the files). A key
  that is not the current one is refused (:class:`GenerationPerimeeError`): a
  URL never serves the data of another state. The serialized body is kept in
  memory for the current key only, and one reading of the view runs per key at
  a time.

The states are derived here from the counts and the coverage the view serves,
with the published thresholds; no departement is named in this module.
"""

import asyncio
import hashlib
import logging
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.carte import contours
from app.carte.schemas import (
    ContoursSansValeur,
    GenerationCarte,
    OrphelinCarte,
    Periode,
    PeriodeCarte,
    RattachementCarte,
    RattachementsCarte,
    SeuilsCarte,
    SousLeSeuil,
    ValeursCarte,
)
from app.common.schemas import MetaReponse, ReponseApi, SourceAttribution
from app.common.sources import get_meta_sources
from app.commune.dependencies import COMMUNE_SOURCES
from app.commune.matview_ddl import (
    CARTE_CONTOURS_VIEW,
    CARTE_VALEURS_CREATE_SQL,
    CARTE_VALEURS_VIEW,
    SEUIL_DPE_CARTE,
)
from app.dvf.couverture import SEUIL_ND_COMMUNE
from app.etl_cog import config as config_cog

logger = logging.getLogger(__name__)

# The sources whose publications guard the map, and the one of each period.
SOURCES: tuple[str, ...] = ("dvf", "dpe")
PERIODES: tuple[Periode, ...] = ("5ans", "12m", "dpe")
SOURCE_DE_LA_PERIODE: dict[Periode, str] = {"5ans": "dvf", "12m": "dvf", "dpe": "dpe"}

# The cells of a row of a DVF file, in order: per type, the state, the median
# and the count it was computed on. A DPE file: the state, the share, the count.
# Last, ``n_rattaches``: the sales of the period (all types) or the documents of
# known class of the row that came from former codes of merged communes (D-23),
# null out of coverage like every count.
TYPES_DVF: tuple[str, ...] = ("", "_maison", "_appartement")
COLONNES_DVF: tuple[str, ...] = (
    "code",
    "niveau",
    "motif",
    *(f"{cellule}{type_}" for type_ in TYPES_DVF for cellule in ("etat", "prix", "n")),
    "n_rattaches",
)
COLONNES_DPE: tuple[str, ...] = (
    "code",
    "niveau",
    "motif",
    "etat",
    "part_fg",
    "n",
    "n_rattaches",
)

# The datasets whose tables the view reads: a publication of any of them
# rebuilds the view and can change every file (the census brings the codes
# without a sale, so it changes the DPE file too). The view must depend on
# their current relations, or it is a view of another publication (the barrier
# of the commune pages). The referential is replaced in place, never swapped:
# the version of the contours stands for it in the key of the files.
SOURCES_DE_LA_VUE: tuple[str, ...] = ("dvf", "dpe", "demographie")
_SOURCES_DE_LA_VUE: tuple[str, ...] = tuple(
    COMMUNE_SOURCES[source] for source in SOURCES_DE_LA_VUE
)
# The referentials of codes the view reads, journaled under their own name but
# outside the catalogue (04.11-13): the passage of the INSEE codes attaches the
# former codes of merged communes to the commune of today (D-23). Never a
# declared source of the routes; its publication changes what the files serve.
REFERENTIELS_DE_LA_VUE: tuple[str, ...] = ("cog_passage",)
# Its table: the view must depend on its current relation too (a swap of the
# passage without the rebuild of the chain is an outage, never a file).
_REFERENTIELS_DE_LA_VUE: tuple[str, ...] = (config_cog.PASSAGE_TABLE,)
# Credited on the pointer and on every file, besides their declared sources.
ATTRIBUTION_COG = SourceAttribution(
    nom=config_cog.NOM_SOURCE,
    licence=config_cog.LICENCE,
    url=config_cog.PAGE_URL,
    producteur=config_cog.PRODUCTEUR,
)
# Raise it with any change of what a file serves for the same rows (columns,
# states, rounding): the key changes with it. The definition of the view is in
# the key by itself (a new migration, a new key).
FORME_DES_FICHIERS = 2
_FORME = hashlib.sha256(
    f"{FORME_DES_FICHIERS}|{CARTE_VALEURS_CREATE_SQL}".encode()
).hexdigest()
# Namespace of the keys of the files: a UUID, as a generation is.
_ESPACE_DES_CLES = uuid.UUID("2f6d4c8e-1a3b-4e5f-9c7d-0b1a2c3d4e5f")
# Missing relation or column, cancelled statement: the view is being replaced
# or is not the one of this code; an availability failure, never hidden data.
_SQLSTATES_INDISPONIBLES = frozenset({"42P01", "42703", "57014"})
# Levels of the map: a commune of Paris, Lyon or Marseille is served whole
# but drawn by its arrondissements, so it is never an orphan.
NIVEAUX_DES_CONTOURS: tuple[str, ...] = ("departement", "commune", "arrondissement")


class ValeursIndisponiblesError(Exception):
    """The view or the journal cannot be read as a whole: an outage (503)."""


class GenerationPerimeeError(Exception):
    """The asked generation is not the current one of its source (404)."""


@dataclass(frozen=True)
class Generation:
    """The latest publication of one source."""

    generation: str
    publie_le: datetime | None


@dataclass(frozen=True)
class EtatCourant:
    """What the files of values are keyed on, read together."""

    generations: dict[str, Generation]
    version_contours: str
    cle: str


def cle_des_valeurs(
    generations: Mapping[str, str | None], version_contours: str
) -> str:
    """The key of the files of values: one UUID for every input of their content.

    The generation of each dataset of :data:`SOURCES_DE_LA_VUE` and of
    :data:`REFERENTIELS_DE_LA_VUE` (``-`` for one never published), the
    version of the contours (the referential: which code has a contour, which
    departement a commune is in), and the form of the files. Any of them
    changes, the key changes (I-7).
    """
    entrees = [
        f"{source}={generations.get(source) or '-'}"
        for source in (*SOURCES_DE_LA_VUE, *REFERENTIELS_DE_LA_VUE)
    ]
    entrees += [f"contours={version_contours}", f"forme={_FORME}"]
    return str(uuid.uuid5(_ESPACE_DES_CLES, ";".join(entrees)))


# Serialized files by (key, period), current key only: purged as soon as an
# input of the key changes. At most one entry per period.
CACHE: dict[tuple[str, Periode], bytes] = {}
# Files being read right now: concurrent requests for one key wait for the
# first one instead of each reading the view. Removed when it ends.
EN_COURS: dict[tuple[str, Periode], asyncio.Future[bytes]] = {}

_GENERATIONS = text("""
    SELECT DISTINCT ON (dataset_name)
        dataset_name, generation::text AS generation, completed_at
    FROM etl_publications
    WHERE dataset_name = ANY(CAST(:sources AS text[]))
    ORDER BY dataset_name, id DESC
""")

# The view depends on the current relation of each table it reads, and the
# last rebuild of the chain did not fail.
_LIAISONS = text(f"""
    SELECT NOT EXISTS (
        SELECT 1 FROM unnest(CAST(:sources AS text[])) AS s(source)
        WHERE NOT EXISTS (
            SELECT 1 FROM pg_depend dep
            JOIN pg_rewrite rw ON rw.oid = dep.objid
            WHERE dep.classid = 'pg_rewrite'::regclass
              AND dep.refclassid = 'pg_class'::regclass
              AND rw.ev_class = to_regclass('{CARTE_VALEURS_VIEW}')
              AND dep.refobjid = to_regclass(s.source)
        )
    ) AND NOT EXISTS (
        SELECT 1 FROM matview_metadata
        WHERE matview_name = 'v_commune_synthese'
          AND last_refresh_status IN ('failed', 'pending')
    ) AS prete
""")

# Bounds of the periods and, for T-07, the communes and arrondissements of
# metropolitan France (a departement of two characters) with fewer retained
# sales than the published threshold: a zero is not short, a code out of
# coverage has no count.
_RESUME = text(f"""
    SELECT
        min(debut_5ans) AS debut_5ans, min(fin_5ans) AS fin_5ans,
        min(debut_12m) AS debut_12m, min(fin_12m) AS fin_12m,
        min(debut_dpe) AS debut_dpe, min(fin_dpe) AS fin_dpe,
        max(millesime_cog) AS millesime_cog,
        count(*) FILTER (
            WHERE niveau IN ('commune', 'arrondissement')
              AND char_length(departement) = 2 AND motif_dvf IS NULL
              AND n_5ans > 0 AND n_5ans < :seuil
        ) AS sous_le_seuil_5ans,
        count(*) FILTER (
            WHERE niveau IN ('commune', 'arrondissement')
              AND char_length(departement) = 2 AND motif_dvf IS NULL
              AND n_12m > 0 AND n_12m < :seuil
        ) AS sous_le_seuil_12m
    FROM {CARTE_VALEURS_VIEW}
""")

# Codes of value without a contour (D-06), the whole communes of Paris, Lyon
# and Marseille apart, each with why (D-23).
_ORPHELINS = text(f"""
    SELECT code, niveau, nom, motif_orphelin AS motif
    FROM {CARTE_VALEURS_VIEW}
    WHERE NOT a_contour AND niveau <> 'commune_plm'
    ORDER BY niveau, code
""")

# The former codes attached to a commune of today (D-23), one row each.
_RATTACHEMENTS = text(f"""
    SELECT
        e.ancien->>'code_ancien' AS code_ancien,
        e.ancien->>'nom_ancien' AS nom_ancien,
        v.code AS code_actuel,
        (e.ancien->>'n_5ans')::int AS n_5ans,
        (e.ancien->>'n_12m')::int AS n_12m,
        (e.ancien->>'n_dpe')::int AS n_dpe
    FROM {CARTE_VALEURS_VIEW} v
    CROSS JOIN LATERAL jsonb_array_elements(v.rattachements) AS e(ancien)
    WHERE v.niveau = 'commune' AND v.rattachements IS NOT NULL
    ORDER BY 1
""")

# Contours of the map without any row in the view of values: both views are
# rebuilt together, from the same referential.
_CONTOURS_SANS_VALEUR = text(f"""
    SELECT k.niveau, count(*) AS nombre
    FROM {CARTE_CONTOURS_VIEW} k
    WHERE NOT EXISTS (
        SELECT 1 FROM {CARTE_VALEURS_VIEW} v
        WHERE v.code = k.code
          AND (v.niveau = 'departement') = (k.niveau = 'departement')
    )
    GROUP BY k.niveau
""")


def _lignes_dvf(suffixe: str) -> str:
    colonnes = ", ".join(
        f"n_{suffixe}{type_} AS n{type_}, prix_{suffixe}{type_} AS prix{type_}"
        for type_ in TYPES_DVF
    )
    return f"""
        SELECT code, niveau, motif_dvf AS motif, {colonnes},
            n_rattaches_{suffixe} AS n_rattaches
        FROM {CARTE_VALEURS_VIEW}
        ORDER BY code, niveau
    """


_LIGNES: dict[Periode, Any] = {
    "5ans": text(_lignes_dvf("5ans")),
    "12m": text(_lignes_dvf("12m")),
    "dpe": text(f"""
        SELECT code, niveau, motif_dpe AS motif, n_dpe AS n, part_fg,
            n_rattaches_dpe AS n_rattaches
        FROM {CARTE_VALEURS_VIEW}
        ORDER BY code, niveau
    """),
}


async def _lire(session: AsyncSession, statement, params: Mapping[str, Any]):
    """Rows of *statement*, or :class:`ValeursIndisponiblesError` when unreadable."""
    try:
        return (await session.execute(statement, dict(params))).mappings().all()
    except DBAPIError as exc:
        if getattr(exc.orig, "sqlstate", None) not in _SQLSTATES_INDISPONIBLES:
            raise
        raise ValeursIndisponiblesError from exc


async def _generations(session: AsyncSession) -> dict[str, Generation]:
    """The current generation of each dataset of the view; an outage when DVF
    or DPE has none (the census may be unpublished on a new instance)."""
    lignes = await _lire(
        session,
        _GENERATIONS,
        {"sources": [*SOURCES_DE_LA_VUE, *REFERENTIELS_DE_LA_VUE]},
    )
    generations = {
        ligne["dataset_name"]: Generation(ligne["generation"], ligne["completed_at"])
        for ligne in lignes
    }
    if not set(SOURCES) <= set(generations):
        raise ValeursIndisponiblesError
    return generations


async def etat_courant(session: AsyncSession) -> EtatCourant:
    """The generations, the version of the contours and the key of the files."""
    generations = await _generations(session)
    try:
        version_contours = await contours.version_courante(session)
    except contours.ContoursIndisponiblesError as exc:
        raise ValeursIndisponiblesError from exc
    cle = cle_des_valeurs(
        {source: g.generation for source, g in generations.items()}, version_contours
    )
    return EtatCourant(generations, version_contours, cle)


async def _verifier_la_vue(session: AsyncSession) -> None:
    """The view is bound to the published tables, or an outage."""
    (ligne,) = await _lire(
        session,
        _LIAISONS,
        {"sources": [*_SOURCES_DE_LA_VUE, *_REFERENTIELS_DE_LA_VUE]},
    )
    if not ligne["prete"]:
        raise ValeursIndisponiblesError


def _periode(debut: date | None, fin: date | None, *, annees: bool) -> PeriodeCarte:
    if debut is None or fin is None:
        return PeriodeCarte()
    if not annees:
        return PeriodeCarte(debut=debut, fin=fin)
    return PeriodeCarte(
        debut=debut, fin=fin, annee_debut=debut.year, annee_fin=fin.year
    )


async def _resume(session: AsyncSession) -> tuple[dict[Periode, PeriodeCarte], dict]:
    (ligne,) = await _lire(session, _RESUME, {"seuil": SEUIL_ND_COMMUNE})
    bornes: dict[Periode, PeriodeCarte] = {
        "5ans": _periode(ligne["debut_5ans"], ligne["fin_5ans"], annees=True),
        "12m": _periode(ligne["debut_12m"], ligne["fin_12m"], annees=False),
        "dpe": _periode(ligne["debut_dpe"], ligne["fin_dpe"], annees=False),
    }
    return bornes, dict(ligne)


def etat(n: int | None, motif: str | None, seuil: int) -> str:
    """State of one count: out of coverage first, then zero, short, or a value."""
    if motif is not None:
        return "hors_couverture"
    if not n:
        return "zero"
    if n < seuil:
        return "insuffisant"
    return "valeur"


def _cellules(valeur, n: int | None, motif: str | None, seuil: int) -> list:
    """State, value and count of one type: the value only when it is one.

    Out of coverage, nothing is served: neither a value nor a count.
    """
    etat_ = etat(n, motif, seuil)
    if etat_ == "hors_couverture":
        return [etat_, None, None]
    if isinstance(valeur, Decimal):
        valeur = float(valeur)
    return [etat_, valeur if etat_ == "valeur" else None, n]


async def lire_pointeur(session: AsyncSession) -> GenerationCarte:
    """The pointer: generations, version of the contours, periods, thresholds,
    short communes, orphans."""
    courant = await etat_courant(session)
    generations = courant.generations
    await _verifier_la_vue(session)
    bornes, resume = await _resume(session)
    orphelins = await _lire(session, _ORPHELINS, {})
    rattachements = await _rattachements(session, generations, resume["millesime_cog"])
    sans_valeur = {
        ligne["niveau"]: ligne["nombre"]
        for ligne in await _lire(session, _CONTOURS_SANS_VALEUR, {})
    }
    return GenerationCarte(
        generation=courant.cle,
        generation_dvf=generations["dvf"].generation,
        generation_dpe=generations["dpe"].generation,
        publie_le_dvf=generations["dvf"].publie_le,
        publie_le_dpe=generations["dpe"].publie_le,
        version_contours=courant.version_contours,
        periode_5ans=bornes["5ans"],
        periode_12m=bornes["12m"],
        periode_dpe=bornes["dpe"],
        seuils=SeuilsCarte(ventes=SEUIL_ND_COMMUNE, dpe=SEUIL_DPE_CARTE),
        sous_le_seuil=SousLeSeuil(
            periode_5ans=resume["sous_le_seuil_5ans"],
            periode_12m=resume["sous_le_seuil_12m"],
        ),
        rattachements=rattachements,
        orphelins=[OrphelinCarte.model_validate(dict(ligne)) for ligne in orphelins],
        contours_sans_valeur=ContoursSansValeur(
            **{niveau: sans_valeur.get(niveau, 0) for niveau in NIVEAUX_DES_CONTOURS}
        ),
    )


async def _rattachements(
    session: AsyncSession,
    generations: Mapping[str, Generation],
    millesime: int | None,
) -> RattachementsCarte:
    """What the passage of the INSEE codes attached, summed from its list."""
    liste = [
        RattachementCarte.model_validate(dict(ligne))
        for ligne in await _lire(session, _RATTACHEMENTS, {})
    ]
    publication = generations.get("cog_passage")
    return RattachementsCarte(
        millesime=millesime,
        generation=publication.generation if publication else None,
        publie_le=publication.publie_le if publication else None,
        codes=len(liste),
        ventes_5ans=sum(r.n_5ans for r in liste),
        ventes_12m=sum(r.n_12m for r in liste),
        dpe=sum(r.n_dpe for r in liste),
        liste=liste,
    )


async def lire_valeurs(
    session: AsyncSession, generation: str, periode: Periode
) -> bytes:
    """The serialized file of *periode* for *generation*, the current key only.

    In order: the current key (the memory of any other is dropped); the
    refusal of another key; the binding of the view; the kept file, or the
    reading under way for this key, or one reading of the view, served only if
    the key is still the current one once the view is read.
    """
    courante = (await etat_courant(session)).cle
    for cle in [cle for cle in CACHE if cle[0] != courante]:
        del CACHE[cle]
    if generation != courante:
        raise GenerationPerimeeError
    await _verifier_la_vue(session)
    cle = (generation, periode)
    corps = CACHE.get(cle)
    if corps is not None:
        return corps
    en_cours = EN_COURS.get(cle)
    if en_cours is not None:
        # Read-only so far: give the connection back before waiting.
        await session.rollback()
        return await asyncio.shield(en_cours)
    futur: asyncio.Future[bytes] = asyncio.get_running_loop().create_future()
    EN_COURS[cle] = futur
    try:
        corps = await _produire(session, generation, periode)
        if (await etat_courant(session)).cle != generation:
            # An input changed while the view was read: never under this key.
            raise GenerationPerimeeError
    except BaseException as exc:
        futur.set_exception(
            exc if isinstance(exc, Exception) else ValeursIndisponiblesError()
        )
        futur.exception()  # nobody may be waiting: mark the error as retrieved
        raise
    else:
        futur.set_result(corps)
        CACHE[cle] = corps
        return corps
    finally:
        EN_COURS.pop(cle, None)


def _ligne(ligne: Mapping[str, Any], periode: Periode, seuil: int) -> list:
    """One compact row: code, level, reason, the cells of each type, then what
    came from former codes (null out of coverage)."""
    debut = [ligne["code"], ligne["niveau"], ligne["motif"]]
    rattaches = None if ligne["motif"] is not None else ligne["n_rattaches"]
    if periode == "dpe":
        cellules = _cellules(ligne["part_fg"], ligne["n"], ligne["motif"], seuil)
    else:
        cellules = [
            cellule
            for type_ in TYPES_DVF
            for cellule in _cellules(
                ligne[f"prix{type_}"], ligne[f"n{type_}"], ligne["motif"], seuil
            )
        ]
    return [*debut, *cellules, rattaches]


def meta_de_la_carte(sources: list[str]) -> MetaReponse:
    """The declared *sources*, then the passage of the INSEE codes (D-23)."""
    meta = MetaReponse.model_validate(get_meta_sources(sources))
    return meta.model_copy(
        update={"source": [*_attributions(meta.source), ATTRIBUTION_COG]}
    )


def _attributions(source: Any) -> list:
    if source is None:
        return []
    return list(source) if isinstance(source, list) else [source]


async def _produire(session: AsyncSession, generation: str, periode: Periode) -> bytes:
    """One reading of the view: the whole file of *periode*, serialized."""
    bornes, _ = await _resume(session)
    lignes = await _lire(session, _LIGNES[periode], {})
    seuil = SEUIL_DPE_CARTE if periode == "dpe" else SEUIL_ND_COMMUNE
    donnees = ValeursCarte(
        generation=generation,
        periode=periode,
        bornes=bornes[periode],
        seuil=seuil,
        colonnes=list(COLONNES_DPE if periode == "dpe" else COLONNES_DVF),
        lignes=[_ligne(ligne, periode, seuil) for ligne in lignes],
    )
    meta = meta_de_la_carte([SOURCE_DE_LA_PERIODE[periode]])
    return (
        ReponseApi[ValeursCarte](donnees=donnees, meta=meta).model_dump_json().encode()
    )
