"""Whitelist of the searchable indicators and the parsing of criteria (D-01, D-08).

Only the keys below reach the SQL, each mapped to a fixed column of
``v_commune_synthese``; operators come from a closed list and values are
numbers within the plausible range of the ``fiche-fields`` contract, or
classes of a closed vocabulary. Anything else is a 422 naming the parameter,
never ignored: a criterion dropped in silence would give a list that looks
right and is not.
"""

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Literal

from app.common.exceptions import ErreurApiError
from app.common.semantic_contract import get_field
from app.recherche.territoires import DEPARTEMENTS_NOMS, REGIONS

Op = Literal["lt", "lte", "gt", "gte", "between", "in"]
Sens = Literal["asc", "desc"]

# D-08 caps.
MAX_CRITERES = 6
MAX_DEPARTEMENTS = 12
MAX_REGIONS = 3
PAR_PAGE_DEFAUT, PAR_PAGE_MAX = 50, 100
# A page past every commune of France: refused rather than scanned.
PAGE_MAX = 1000
# Longest accepted parameter value, before any parsing.
LONGUEUR_MAX = 64

ESPACE_FINE = "\N{NARROW NO-BREAK SPACE}"
ESPACE_INSECABLE = "\N{NO-BREAK SPACE}"

# A radius around a commune ([VI-4], Ianis, 2026-11-29: « Oui, borné à 50 km »).
RAYON_MIN_KM, RAYON_MAX_KM = 1, 50
RAYON_DEFAUT_KM = 20

PARAMETRES = frozenset({"f", "dep", "region", "rayon", "tri", "page", "par_page"})


@dataclass(frozen=True)
class Indicateur:
    """One searchable column of the commune synthesis.

    ``classes``: closed vocabulary, ordered from the first to the last class
    (ABC zones from the most to the least tense, DPE from A to G); empty for a
    number. ``effectif``: count column served next to the value (DVF medians).
    ``millesime``: path of the vintage of the value in the served row.
    """

    cle: str
    colonne: str
    field_id: str
    source: str
    nom: str
    feminin: bool
    unite: str
    classes: tuple[str, ...] = ()
    effectif: str | None = None
    millesime: tuple[str, ...] = ()
    annee: bool = False
    # Panel of the criteria (plan 04.14-10): theme and short label of a field.
    theme: str = ""
    libelle_court: str = ""

    @property
    def numerique(self) -> bool:
        return not self.classes


def _ind(cle: str, colonne: str, field_id: str, source: str, nom: str, **kw):
    return cle, Indicateur(cle, colonne, field_id, source, nom, **kw)


# The V1 list of 04.14-INDICATEURS.md (nineteen keys; the plan said sixteen).
INDICATEURS: dict[str, Indicateur] = dict(
    (
        _ind(
            "prix_maison",
            "prix_m2_median_maison",
            "dvf.prix_m2_median_maison",
            "dvf",
            "prix médian des maisons",
            feminin=False,
            theme="Prix d'achat",
            libelle_court="Maisons",
            unite="€/m²",
            effectif="nb_mutations_12m_maison",
        ),
        _ind(
            "prix_appartement",
            "prix_m2_median_appartement",
            "dvf.prix_m2_median_appartement",
            "dvf",
            "prix médian des appartements",
            feminin=False,
            theme="Prix d'achat",
            libelle_court="Appartements",
            unite="€/m²",
            effectif="nb_mutations_12m_appartement",
        ),
        _ind(
            "prix_m2",
            "prix_m2_median",
            "dvf.prix_m2_median",
            "dvf",
            "prix médian des logements (maisons et appartements)",
            feminin=False,
            theme="Prix d'achat",
            libelle_court="Tous logements",
            unite="€/m²",
            effectif="nb_mutations_12m",
        ),
        _ind(
            "ventes",
            "nb_mutations_12m",
            "dvf.nb_mutations_12m",
            "dvf",
            "nombre de ventes de logements sur 12 mois",
            feminin=False,
            theme="Prix d'achat",
            libelle_court="Ventes sur 12 mois",
            unite="",
        ),
        _ind(
            "loyer_appartement",
            "loyer_m2_appartement",
            "loyers.loyer_m2_appartement",
            "loyers",
            "loyer d'annonce des appartements",
            feminin=False,
            theme="Loyers",
            libelle_court="Appartements",
            unite="€/m²/mois",
            millesime=("loyers_appartement", "annee"),
        ),
        _ind(
            "loyer_maison",
            "loyer_m2_maison",
            "loyers.loyer_m2_maison",
            "loyers",
            "loyer d'annonce des maisons",
            feminin=False,
            theme="Loyers",
            libelle_court="Maisons",
            unite="€/m²/mois",
            millesime=("loyers_maison", "annee"),
        ),
        _ind(
            "population",
            "population",
            "demographie.population",
            "demographie",
            "population",
            feminin=True,
            theme="Habitants",
            libelle_court="Population",
            unite="habitants",
            millesime=("annee_demographie",),
        ),
        _ind(
            "densite",
            "densite",
            "demographie.densite",
            "demographie",
            "densité",
            feminin=True,
            theme="Habitants",
            libelle_court="Densité",
            unite="hab./km²",
            millesime=("annee_demographie",),
        ),
        _ind(
            "revenu_median",
            "revenu_median",
            "revenus.revenu_median",
            "revenus",
            "revenu médian par unité de consommation",
            feminin=False,
            theme="Habitants",
            libelle_court="Revenu médian",
            unite="€ par an",
            millesime=("annee_revenus",),
        ),
        _ind(
            "pauvrete",
            "taux_pauvrete",
            "revenus.taux_pauvrete",
            "revenus",
            "taux de pauvreté",
            feminin=False,
            theme="Habitants",
            libelle_court="Pauvreté",
            unite="%",
            millesime=("annee_revenus",),
        ),
        _ind(
            "taxe_fonciere",
            "taux_tfpb",
            "fiscalite.taux_tfpb",
            "fiscalite",
            "taux de taxe foncière sur le bâti",
            feminin=False,
            theme="Impôts locaux",
            libelle_court="Taxe foncière",
            unite="%",
            millesime=("annee_fiscalite",),
        ),
        _ind(
            "teom",
            "taux_teom",
            "fiscalite.taux_teom",
            "fiscalite",
            "taux de taxe d'enlèvement des ordures ménagères",
            feminin=False,
            theme="Impôts locaux",
            libelle_court="Ordures ménagères (TEOM)",
            unite="%",
            millesime=("annee_fiscalite",),
        ),
        _ind(
            "taxe_residence_secondaire",
            "taux_th_rs",
            "fiscalite.taux_th_rs",
            "fiscalite",
            "taux de taxe d'habitation des résidences secondaires",
            feminin=False,
            theme="Impôts locaux",
            libelle_court="Résidences secondaires",
            unite="%",
            millesime=("annee_fiscalite",),
        ),
        _ind(
            "zone_abc",
            "zone_abc",
            "zonage_abc.zone",
            "zonage_abc",
            "zone ABC",
            feminin=True,
            theme="Loyers",
            libelle_court="Zone ABC",
            unite="",
            classes=("Abis", "A", "B1", "B2", "C"),
        ),
        _ind(
            "vacance",
            "taux_vacance",
            "vacance.taux_vacance",
            "vacance",
            "taux de logements vacants du parc privé",
            feminin=False,
            theme="Énergie et logement",
            libelle_court="Logements vacants",
            unite="%",
            millesime=("annee_vacance",),
        ),
        _ind(
            "fibre",
            "fibre_pct",
            "connectivite.fibre_pct",
            "connectivite",
            "part des immeubles raccordables à la fibre",
            feminin=True,
            theme="Énergie et logement",
            libelle_court="Fibre",
            unite="%",
        ),
        _ind(
            "passoires",
            "dpe_passoires_pct",
            "dpe.dpe_passoires_pct",
            "dpe",
            "part des DPE classés F ou G",
            feminin=True,
            theme="Énergie et logement",
            libelle_court="Passoires (DPE F ou G)",
            unite="%",
        ),
        _ind(
            "dpe_median",
            "dpe_median",
            "dpe.dpe_median",
            "dpe",
            "classe DPE médiane",
            feminin=True,
            theme="Énergie et logement",
            libelle_court="DPE médian",
            unite="",
            classes=("A", "B", "C", "D", "E", "F", "G"),
        ),
        _ind(
            "annee_construction",
            "annee_construction_mediane",
            "dpe.annee_construction_mediane",
            "dpe",
            "année de construction médiane des logements diagnostiqués",
            feminin=True,
            theme="Énergie et logement",
            libelle_court="Année de construction",
            unite="",
            annee=True,
        ),
    )
)

# Order of the panel (plan 04.14-10), theme after theme: 4 + 3 + 5 + 4 + 3 keys.
ORDRE_CATALOGUE: tuple[str, ...] = (
    "prix_maison",
    "prix_appartement",
    "prix_m2",
    "ventes",
    "loyer_appartement",
    "loyer_maison",
    "zone_abc",
    "dpe_median",
    "passoires",
    "annee_construction",
    "vacance",
    "fibre",
    "population",
    "densite",
    "revenu_median",
    "pauvrete",
    "taxe_fonciere",
    "teom",
    "taxe_residence_secondaire",
)

_IDENTIFIANT = re.compile(r"^[a-z][a-z0-9_]*$")
# Column names are composed into SQL: static, checked once at import.
assert all(
    _IDENTIFIANT.match(i.colonne)
    and (i.effectif is None or _IDENTIFIANT.match(i.effectif))
    for i in INDICATEURS.values()
)

_NOMBRE = re.compile(r"^-?\d{1,9}(?:\.\d{1,4})?$")
_CLASSE_AFFICHEE = {"Abis": "A bis"}
_COTES: dict[str, tuple[str, ...]] = {
    "lt": ("haut",),
    "lte": ("haut",),
    "gt": ("bas",),
    "gte": ("bas",),
    "between": ("bas", "haut"),
    "in": ("bas", "haut"),
}


def _refus(parametre: str, motif: str) -> ErreurApiError:
    return ErreurApiError(
        422, "Critère de recherche invalide", f"{parametre} : {motif}"
    )


def _cite(valeur: str) -> str:
    return valeur if len(valeur) <= 40 else valeur[:40] + "…"


def format_nombre(valeur: Decimal | float | int, *, annee: bool = False) -> str:
    """French number: narrow no-break space between thousands, decimal comma."""
    nombre = Decimal(str(valeur))
    if annee or nombre == nombre.to_integral_value():
        entier = int(nombre)
        return str(entier) if annee else f"{entier:,}".replace(",", ESPACE_FINE)
    texte = f"{nombre.normalize():f}"
    partie_entiere, decimales = texte.split(".")
    return f"{int(partie_entiere):,}".replace(",", ESPACE_FINE) + "," + decimales


def nombre_json(valeur: Decimal) -> int | float:
    """A criterion value as JSON: an integer when it is one."""
    return int(valeur) if valeur == valeur.to_integral_value() else float(valeur)


def _texte_parametre(valeur: Decimal) -> str:
    return str(nombre_json(valeur))


@dataclass(frozen=True)
class Critere:
    """One whitelisted criterion: an indicator, an operator and its value."""

    indicateur: str
    op: Op
    valeur: Decimal | None = None
    bornes: tuple[Decimal, Decimal] | None = None
    classes: tuple[str, ...] = ()

    @property
    def definition(self) -> Indicateur:
        return INDICATEURS[self.indicateur]

    def parametre(self) -> str:
        """The canonical ``f`` value of the criterion."""
        if self.op == "between":
            assert self.bornes is not None
            bas, haut = self.bornes
            valeur = f"{_texte_parametre(bas)}..{_texte_parametre(haut)}"
        elif self.op == "in":
            valeur = ",".join(self.classes)
        else:
            assert self.valeur is not None
            valeur = _texte_parametre(self.valeur)
        return f"{self.indicateur}.{self.op}.{valeur}"

    def libelle(self) -> str:
        """The criterion said in French, as a chip says it."""
        definition = self.definition
        nom = definition.nom[0].upper() + definition.nom[1:]
        e = "e" if definition.feminin else ""

        def avec_unite(valeur: Decimal) -> str:
            texte = format_nombre(valeur, annee=definition.annee)
            return (
                f"{texte}{ESPACE_INSECABLE}{definition.unite}"
                if definition.unite
                else texte
            )

        if self.op == "in":
            noms = [_CLASSE_AFFICHEE.get(c, c) for c in self.classes]
            liste = (
                noms[0] if len(noms) == 1 else ", ".join(noms[:-1]) + " ou " + noms[-1]
            )
            return f"{nom} : {liste}"
        if self.op == "between":
            assert self.bornes is not None
            bas, haut = self.bornes
            debut = format_nombre(bas, annee=definition.annee)
            return f"{nom} entre {debut} et {avec_unite(haut)}"
        assert self.valeur is not None
        valeur = avec_unite(self.valeur)
        return {
            "lt": f"{nom} inférieur{e} à {valeur}",
            "lte": f"{nom} de {valeur} au plus",
            "gt": f"{nom} supérieur{e} à {valeur}",
            "gte": f"{nom} d'au moins {valeur}",
        }[self.op]


@dataclass(frozen=True)
class Tri:
    indicateur: str
    sens: Sens
    par_defaut: bool = False

    def parametre(self) -> str:
        return f"{self.indicateur}.{self.sens}"

    def libelle(self) -> str:
        definition = INDICATEURS[self.indicateur]
        sens = "croissant" if self.sens == "asc" else "décroissant"
        return f"Trié par {definition.nom}, ordre {sens}"


@dataclass(frozen=True)
class Rayon:
    """Communes whose point lies within *km* of the point of *code_insee*."""

    code_insee: str
    km: int

    def parametre(self) -> str:
        return f"{self.code_insee}.{self.km}"


@dataclass(frozen=True)
class Recherche:
    """A validated search: criteria, scope, sort and page."""

    criteres: tuple[Critere, ...] = ()
    departements: tuple[str, ...] = ()
    regions: tuple[str, ...] = ()
    tri: Tri = field(default_factory=lambda: Tri("population", "desc", True))
    page: int = 1
    par_page: int = PAR_PAGE_DEFAUT
    rayon: Rayon | None = None

    def perimetre_demande(self) -> tuple[str, ...]:
        """Departements named by ``dep`` and ``region``, without repetition."""
        codes = list(self.departements)
        for region in self.regions:
            codes.extend(REGIONS[region][1])
        return tuple(dict.fromkeys(codes))

    def indicateurs(self) -> tuple[str, ...]:
        """Keys whose value a listed commune must have: criteria, then the sort."""
        cles = [c.indicateur for c in self.criteres]
        if self.tri.indicateur not in cles:
            cles.append(self.tri.indicateur)
        return tuple(dict.fromkeys(cles))

    def requete(self, *, page: bool = True) -> str:
        """Canonical query string: criteria, scope, sort (when said), page."""
        parties = [("f", c.parametre()) for c in self.criteres]
        parties += [("dep", d) for d in self.departements]
        parties += [("region", r) for r in self.regions]
        if self.rayon is not None:
            parties.append(("rayon", self.rayon.parametre()))
        if not self.tri.par_defaut:
            parties.append(("tri", self.tri.parametre()))
        if page and self.page != 1:
            parties.append(("page", str(self.page)))
        if page and self.par_page != PAR_PAGE_DEFAUT:
            parties.append(("par_page", str(self.par_page)))
        return "&".join(f"{cle}={valeur}" for cle, valeur in parties)


def _decimal(parametre: str, texte: str) -> Decimal:
    if not _NOMBRE.match(texte):
        raise _refus(parametre, f"« {_cite(texte)} » n'est pas un nombre")
    try:
        return Decimal(texte)
    except InvalidOperation:  # pragma: no cover - the pattern forbids it
        raise _refus(parametre, f"« {_cite(texte)} » n'est pas un nombre") from None


def _dans_la_plage(parametre: str, definition: Indicateur, valeur: Decimal) -> None:
    contrat = get_field(definition.field_id)
    if contrat.range_min is not None and valeur < Decimal(str(contrat.range_min)):
        raise _refus(
            parametre,
            f"{format_nombre(valeur)} est sous la plus petite valeur plausible "
            f"({format_nombre(contrat.range_min)})",
        )
    if contrat.range_max is not None and valeur > Decimal(str(contrat.range_max)):
        raise _refus(
            parametre,
            f"{format_nombre(valeur)} dépasse la plus grande valeur plausible "
            f"({format_nombre(contrat.range_max)})",
        )


def _critere_numerique(
    parametre: str, definition: Indicateur, op: str, valeur: str
) -> Critere:
    if op == "between":
        bornes = valeur.split("..")
        if len(bornes) != 2:
            raise _refus(parametre, "un intervalle s'écrit bas..haut")
        bas, haut = (_decimal(parametre, b) for b in bornes)
        for borne in (bas, haut):
            _dans_la_plage(parametre, definition, borne)
        if bas > haut:
            raise _refus(parametre, "la borne basse dépasse la borne haute")
        return Critere(definition.cle, "between", bornes=(bas, haut))
    nombre = _decimal(parametre, valeur)
    _dans_la_plage(parametre, definition, nombre)
    return Critere(definition.cle, op, valeur=nombre)  # type: ignore[arg-type]


def _critere_classes(parametre: str, definition: Indicateur, valeur: str) -> Critere:
    demandees = valeur.split(",")
    inconnues = [c for c in demandees if c not in definition.classes]
    if inconnues or not valeur:
        raise _refus(
            parametre,
            f"classe « {_cite(','.join(inconnues))} » inconnue pour "
            f"{definition.cle} (classes : {', '.join(definition.classes)})",
        )
    classes = tuple(c for c in definition.classes if c in demandees)
    return Critere(definition.cle, "in", classes=classes)


def lire_critere(texte: str, parametre: str = "f") -> Critere:
    """``<indicateur>.<op>.<valeur>`` to a criterion, or a 422 naming *parametre*."""
    if len(texte) > LONGUEUR_MAX:
        raise _refus(parametre, "valeur trop longue")
    morceaux = texte.split(".", 2)
    if len(morceaux) != 3:
        raise _refus(
            parametre,
            f"« {_cite(texte)} » n'a pas la forme indicateur.opérateur.valeur",
        )
    cle, op, valeur = morceaux
    definition = INDICATEURS.get(cle)
    if definition is None:
        raise _refus(parametre, f"indicateur « {_cite(cle)} » inconnu")
    if definition.numerique and op in ("lt", "lte", "gt", "gte", "between"):
        return _critere_numerique(parametre, definition, op, valeur)
    if not definition.numerique and op == "in":
        return _critere_classes(parametre, definition, valeur)
    permis = "in" if not definition.numerique else "lt, lte, gt, gte, between"
    raise _refus(
        parametre, f"opérateur « {_cite(op)} » refusé pour {cle} (permis : {permis})"
    )


def lire_tri(texte: str) -> Tri:
    cle, _, sens = texte.partition(".")
    definition = INDICATEURS.get(cle)
    if definition is None or not definition.numerique:
        raise _refus(
            "tri", f"« {_cite(cle)} » ne se trie pas (indicateur inconnu ou classe)"
        )
    if sens not in ("asc", "desc"):
        raise _refus("tri", "le sens est asc ou desc")
    return Tri(cle, sens)  # type: ignore[arg-type]


def tri_par_defaut(criteres: Iterable[Critere]) -> Tri:
    """The first numeric criterion, in the order that puts its best match first.

    Under a ceiling, the lowest first; over a floor, the highest first.
    Without one, the most populated communes first (D-08).
    """
    for critere in criteres:
        if critere.definition.numerique:
            sens: Sens = "desc" if critere.op in ("gt", "gte") else "asc"
            return Tri(critere.indicateur, sens, par_defaut=True)
    return Tri("population", "desc", par_defaut=True)


def _entier(parametre: str, texte: str, bas: int, haut: int) -> int:
    if not texte.isdigit() or len(texte) > 6 or not bas <= int(texte) <= haut:
        raise _refus(parametre, f"un entier de {bas} à {haut} est attendu")
    return int(texte)


def _lire_criteres(textes: list[str]) -> tuple[Critere, ...]:
    if len(textes) > MAX_CRITERES:
        raise _refus("f", f"{MAX_CRITERES} critères au plus")
    criteres = tuple(lire_critere(t) for t in textes)
    pris: set[tuple[str, str]] = set()
    for critere in criteres:
        for cote in _COTES[critere.op]:
            if (critere.indicateur, cote) in pris:
                raise _refus(
                    "f", f"{critere.indicateur} est borné deux fois du même côté"
                )
            pris.add((critere.indicateur, cote))
    return criteres


def _lire_codes(
    parametre: str, codes: list[str], connus: Iterable[str], maximum: int
) -> tuple[str, ...]:
    if len(codes) > maximum:
        raise _refus(parametre, f"{maximum} valeurs au plus")
    permis = set(connus)
    for code in codes:
        if code.upper() not in permis:
            raise _refus(parametre, f"« {_cite(code)} » ne désigne aucun territoire")
    return tuple(dict.fromkeys(code.upper() for code in codes))


_CODE_INSEE = re.compile(r"^(?:\d{5}|2[AB]\d{3})$")


def lire_rayon(texte: str) -> Rayon:
    """``<code_insee>.<km>`` to a radius, or a 422 naming ``rayon``.

    The commune itself is checked against the referential by the search
    (an unknown code is a 422 there too).
    """
    code, _, km = texte.partition(".")
    if not _CODE_INSEE.match(code.upper()):
        raise _refus("rayon", f"« {_cite(code)} » n'est pas un code INSEE de commune")
    if not km.isdigit() or not RAYON_MIN_KM <= int(km) <= RAYON_MAX_KM:
        raise _refus(
            "rayon",
            f"la distance est un nombre entier de {RAYON_MIN_KM} à {RAYON_MAX_KM} km",
        )
    return Rayon(code.upper(), int(km))


def lire_recherche(parametres: Mapping[str, list[str]]) -> Recherche:
    """A whole query string (each name with its values) to a validated search."""
    inconnus = sorted(set(parametres) - PARAMETRES)
    if inconnus:
        raise _refus(
            _cite(inconnus[0]),
            f"paramètre non pris en charge (permis : {', '.join(sorted(PARAMETRES))})",
        )
    for nom in ("rayon", "tri", "page", "par_page"):
        if len(parametres.get(nom, [])) > 1:
            raise _refus(nom, "une seule valeur est permise")
    criteres = _lire_criteres(parametres.get("f", []))
    departements = _lire_codes(
        "dep", parametres.get("dep", []), DEPARTEMENTS_NOMS, MAX_DEPARTEMENTS
    )
    regions = _lire_codes("region", parametres.get("region", []), REGIONS, MAX_REGIONS)
    tri = (
        lire_tri(parametres["tri"][0])
        if parametres.get("tri")
        else tri_par_defaut(criteres)
    )
    page = _entier("page", parametres.get("page", ["1"])[0], 1, PAGE_MAX)
    par_page = _entier(
        "par_page",
        parametres.get("par_page", [str(PAR_PAGE_DEFAUT)])[0],
        1,
        PAR_PAGE_MAX,
    )
    rayon = lire_rayon(parametres["rayon"][0]) if parametres.get("rayon") else None
    return Recherche(criteres, departements, regions, tri, page, par_page, rayon)
