"""Place names the analyser reads: departements, regions and communes (D-05).

Departements, regions and former regions come from the static referential of
:mod:`app.recherche.territoires`. Commune names come from ``geo_communes`` (the
referential, not a published dataset): about 35 000 names, loaded once per
process and kept for an hour, the referential changing once a year.
"""

import time
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.recherche.territoires import ANCIENNES_REGIONS, DEPARTEMENTS_NOMS, REGIONS

# Departement names that are also common words: read only after a scope
# preposition (« dans le Cher », never « pas cher »).
NOMS_COURANTS = frozenset(
    {
        "cher",
        "lot",
        "var",
        "ain",
        "nord",
        "eure",
        "orne",
        "loire",
        "aube",
        "aude",
        "paris",
        "manche",
        "vienne",
        "marne",
        "somme",
        "indre",
        "landes",
        "meuse",
        "jura",
        "centre",
    }
)

DUREE_CACHE_S = 3600


def normaliser(texte: str) -> str:
    """Lower case, no accent, apostrophes and hyphens as spaces, single spaces."""
    texte = unicodedata.normalize("NFKD", texte.lower())
    texte = "".join(c for c in texte if not unicodedata.combining(c))
    for signe in (
        "\N{RIGHT SINGLE QUOTATION MARK}",
        "'",
        "-",
        "\N{HYPHEN}",
        "\N{EN DASH}",
        "_",
    ):
        texte = texte.replace(signe, " ")
    return " ".join(texte.split())


@dataclass(frozen=True)
class Commune:
    code_insee: str
    nom: str
    departement: str
    population: int


@dataclass(frozen=True)
class Territoire:
    """A scope name: ``dep`` (code), ``region`` (code) or ``anciennes`` (name)."""

    genre: str
    code: str


def _territoires() -> dict[str, Territoire]:
    noms: dict[str, Territoire] = {}
    for nom in ANCIENNES_REGIONS:
        noms[normaliser(nom)] = Territoire("anciennes", nom)
    for code, (nom, _) in REGIONS.items():
        if len(REGIONS[code][1]) > 1:  # an overseas region is its departement
            noms[normaliser(nom)] = Territoire("region", code)
    for code, nom in DEPARTEMENTS_NOMS.items():
        noms[normaliser(nom)] = Territoire("dep", code)
    noms["ile de france"] = Territoire("region", "11")
    noms["hauts de france"] = Territoire("region", "32")
    noms["paca"] = Territoire("region", "93")
    noms["reunion"] = Territoire("dep", "974")
    return noms


TERRITOIRES: dict[str, Territoire] = _territoires()


class Referentiel:
    """Normalised commune name -> its communes, the most populated first."""

    def __init__(self, communes: Iterable[Commune]):
        index: dict[str, list[Commune]] = {}
        for commune in communes:
            index.setdefault(normaliser(commune.nom), []).append(commune)
        for homonymes in index.values():
            homonymes.sort(key=lambda c: (-c.population, c.code_insee))
        self.index = index
        self.max_mots = max((len(nom.split()) for nom in index), default=1)

    def __len__(self) -> int:
        return sum(len(liste) for liste in self.index.values())


_cache: tuple[float, Referentiel] | None = None

_COMMUNES_SQL = text(
    "SELECT code, nom, departement_code, coalesce(population, 0) AS population "
    "FROM geo_communes"
)


async def referentiel_communes(db: AsyncSession) -> Referentiel:
    """The commune names of the referential, read at most once an hour."""
    global _cache
    if _cache is not None and time.monotonic() - _cache[0] < DUREE_CACHE_S:
        return _cache[1]
    lignes = (await db.execute(_COMMUNES_SQL)).all()
    referentiel = Referentiel(
        Commune(code, nom, departement, population)
        for code, nom, departement, population in lignes
    )
    _cache = (time.monotonic(), referentiel)
    return referentiel
