"""The passage of the INSEE codes of communes: the file read, then resolved.

:func:`lire_fichier` reads the file of the events on the communes of the COG
(``v_mvt_commune_<millesime>.csv``) and refuses it whole on any header or
value outside the closed lists of :mod:`app.etl_cog.config`.
:func:`resolve_passages` follows each code seen as a commune to the commune of
the millesime it became (D-23 of phase 4.11). Pure functions: no database, no
network.

Command line of the cross-check (plan 04.11-13, task 4), from api/backend,
without database nor network::

    uv run python -m app.etl_cog.passage <v_mvt_commune_2026.csv>

writes ``code_ancien|code_actuel|chemin|motif`` per code, ordered, the chain
separated by commas; a refused file writes nothing and exits 2.
"""

from __future__ import annotations

import argparse
import csv
import re
import sys
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from app.etl_cog import config


class FichierCogInvalideError(ValueError):
    """The file is not the file of the events of the INSEE: refused whole."""


@dataclass(frozen=True)
class Evenement:
    """One line of the file: one code before, one code after, one event."""

    mod: str
    date_eff: date
    typecom_av: str
    com_av: str
    libelle_av: str
    typecom_ap: str
    com_ap: str
    libelle_ap: str


@dataclass(frozen=True)
class Resolution:
    """Where a code seen as a commune stands at the date of the millesime.

    ``code_actuel`` is the commune it became (itself when still current),
    ``chemin`` the codes reached after it, in order; with ``motif`` set, no
    commune is named (``code_actuel`` is None). ``nom_ancien`` is its name at
    its last exit, ``date_evenement`` the date of the last event followed.
    """

    code_ancien: str
    code_actuel: str | None
    chemin: tuple[str, ...]
    motif: str | None
    nom_ancien: str | None
    date_evenement: date | None


def verifier_entete(entete: list[str]) -> None:
    """Refuse any header but the expected one, in its order."""
    if entete != config.EXPECTED_COLUMNS:
        raise FichierCogInvalideError(
            f"fichier refusé : en-tête inattendu {entete!r}, "
            f"attendu {config.EXPECTED_COLUMNS!r}"
        )


_CODE = re.compile(config.CODE_PATTERN)
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


def _jour(brute: str) -> date | None:
    """The date of a line, or None when it is not a date AAAA-MM-JJ."""
    if not _DATE.fullmatch(brute):
        return None
    try:
        return date.fromisoformat(brute)
    except ValueError:
        return None


def _raison_du_refus(valeurs: dict[str, str]) -> str | None:
    """Why a line is outside the closed lists of the INSEE, or None."""
    mod = valeurs["MOD"]
    if mod not in config.MODS:
        return f"MOD {mod!r} hors de la liste fermée"
    for cote, admis in (
        ("AV", config.MODS_SANS_AVANT),
        ("AP", config.MODS_SANS_APRES),
    ):
        typecom, code = valeurs[f"TYPECOM_{cote}"], valeurs[f"COM_{cote}"]
        if typecom == "" and code == "" and mod in admis:
            continue
        if typecom not in config.TYPECOMS:
            return f"TYPECOM_{cote} {typecom!r} hors de la liste fermée"
        if not _CODE.fullmatch(code):
            return f"COM_{cote} {code!r} n'est pas un code de commune"
    jour = _jour(valeurs["DATE_EFF"])
    if jour is None:
        return f"DATE_EFF {valeurs['DATE_EFF']!r} n'est pas une date AAAA-MM-JJ"
    if jour > config.DATE_MILLESIME:
        return f"DATE_EFF {jour} après la date du millésime {config.DATE_MILLESIME}"
    return None


def _evenement(numero: int, cellules: list[str]) -> Evenement:
    """One line checked against the closed lists, or the whole file refused."""
    if len(cellules) != len(config.EXPECTED_COLUMNS):
        raison: str | None = (
            f"{len(cellules)} colonnes, attendu {len(config.EXPECTED_COLUMNS)} colonnes"
        )
    else:
        valeurs = dict(zip(config.EXPECTED_COLUMNS, cellules, strict=True))
        raison = _raison_du_refus(valeurs)
    if raison is not None:
        raise FichierCogInvalideError(f"fichier refusé, ligne {numero} : {raison}")
    jour = _jour(valeurs["DATE_EFF"])
    assert jour is not None  # checked by _raison_du_refus
    return Evenement(
        mod=valeurs["MOD"],
        date_eff=jour,
        typecom_av=valeurs["TYPECOM_AV"],
        com_av=valeurs["COM_AV"],
        libelle_av=valeurs["LIBELLE_AV"],
        typecom_ap=valeurs["TYPECOM_AP"],
        com_ap=valeurs["COM_AP"],
        libelle_ap=valeurs["LIBELLE_AP"],
    )


def lire_fichier(chemin: Path) -> list[Evenement]:
    """The events of the file, its header checked before any line.

    Any value outside the closed lists refuses the whole file: never a guess
    on a new kind of event, a new type of commune, a malformed code or a date
    after the millesime.
    """
    with chemin.open(encoding="utf-8-sig", newline="") as flux:
        lecteur = csv.reader(flux, delimiter=config.CSV_SEPARATOR)
        verifier_entete(next(lecteur, []))
        return [
            _evenement(numero, cellules)
            for numero, cellules in enumerate(lecteur, start=2)
            if cellules
        ]


@dataclass(frozen=True)
class _Groupe:
    """The lines of one code of commune before one event, at one date."""

    date_eff: date
    successeurs: frozenset[str]
    mods: frozenset[str]
    libelle_av: str


@dataclass(frozen=True)
class _Index:
    """What the resolver reads of the file, by code."""

    # Groups of a code of commune, by date: the communes it went to.
    groupes: dict[str, list[_Groupe]]
    # Dates of a creation, a restoration or a restoration of a delegated
    # commune naming the code, before or after, whatever its type.
    touches: dict[str, list[date]]
    # Dates the code arrives as a commune.
    arrivees: dict[str, list[date]]


def _indexer(evenements: list[Evenement]) -> _Index:
    lignes: dict[tuple[str, date], list[Evenement]] = defaultdict(list)
    touches: dict[str, list[date]] = defaultdict(list)
    arrivees: dict[str, list[date]] = defaultdict(list)
    for e in evenements:
        if e.mod in config.MODS_SANS_EFFET:
            continue
        if e.typecom_av == "COM":
            lignes[(e.com_av, e.date_eff)].append(e)
        if e.typecom_ap == "COM":
            arrivees[e.com_ap].append(e.date_eff)
        if e.mod in config.MODS_SCISSION:
            touches[e.com_av].append(e.date_eff)
            touches[e.com_ap].append(e.date_eff)
    groupes: dict[str, list[_Groupe]] = defaultdict(list)
    for (code, jour), groupe in sorted(lignes.items()):
        groupes[code].append(
            _Groupe(
                jour,
                frozenset(e.com_ap for e in groupe if e.typecom_ap == "COM"),
                frozenset(e.mod for e in groupe),
                groupe[0].libelle_av,
            )
        )
    return _Index(groupes, touches, arrivees)


def _resoudre(code: str, index: _Index) -> Resolution:
    """Rules 2 to 5 of plan 04.11-13 for one code."""
    actuel = Resolution(code, code, (), None, None, None)
    sorties = index.groupes.get(code, [])
    if not sorties:
        return actuel
    sortie = sorties[-1]
    # Kept by its last event, or given again after it: current.
    if code in sortie.successeurs or any(
        jour > sortie.date_eff for jour in index.arrivees.get(code, ())
    ):
        return actuel
    chemin: list[str] = []

    def fin(motif: str | None, jour: date, cible: str | None = None) -> Resolution:
        return Resolution(code, cible, tuple(chemin), motif, sortie.libelle_av, jour)

    groupe = sortie
    positions = {(code, sortie.date_eff)}
    vus = {(code, sortie.date_eff)}
    while True:
        if groupe.mods & config.MODS_SCISSION or len(groupe.successeurs) > 1:
            return fin(config.SCISSION, groupe.date_eff)
        if not groupe.successeurs:
            # Gone to no commune: none is guessed.
            return fin(config.SANS_PASSAGE, groupe.date_eff)
        (courant,) = groupe.successeurs
        jour = groupe.date_eff
        if (courant, jour) in positions or len(chemin) >= config.MAX_PAS:
            return fin(config.SANS_PASSAGE, jour)
        positions.add((courant, jour))
        chemin.append(courant)
        if any(touche >= jour for touche in index.touches.get(courant, ())):
            return fin(config.SCISSION, jour)
        suivant = next(
            (
                g
                for g in index.groupes.get(courant, [])
                if g.date_eff >= jour
                and (courant, g.date_eff) not in vus
                and g.successeurs != {courant}
            ),
            None,
        )
        if suivant is None:
            return fin(None, jour, courant)
        vus.add((courant, suivant.date_eff))
        groupe = suivant


def resolve_passages(evenements: Iterable[Evenement]) -> list[Resolution]:
    """One resolution per code seen as a commune, ordered by code.

    The order of the lines changes nothing (sorted by date, then code) and a
    line given twice is read once.
    """
    lues = sorted(
        set(evenements),
        key=lambda e: (e.date_eff, e.com_av, e.com_ap, e.mod, e.typecom_ap),
    )
    index = _indexer(lues)
    codes = {e.com_av for e in lues if e.typecom_av == "COM"} | {
        e.com_ap for e in lues if e.typecom_ap == "COM"
    }
    return [_resoudre(code, index) for code in sorted(codes)]


def ligne_de_sortie(resolution: Resolution) -> str:
    """``code_ancien|code_actuel|chemin|motif``, empty for what is absent."""
    return "|".join(
        (
            resolution.code_ancien,
            resolution.code_actuel or "",
            ",".join(resolution.chemin),
            resolution.motif or "",
        )
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("fichier", type=Path)
    chemin = parser.parse_args(argv).fichier
    try:
        evenements = lire_fichier(chemin)
    except FichierCogInvalideError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    for resolution in resolve_passages(evenements):
        print(ligne_de_sortie(resolution))
    return 0


if __name__ == "__main__":
    sys.exit(main())
