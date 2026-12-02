"""A model's closed-schema output turned into a validated :class:`Lecture`.

Nothing the model returns is applied as such: every criterion goes through the
whitelist (:func:`lire_critere`: key, operator, plausible range), places are
resolved against the referential and the static territories, never trusted as
codes, the homonym rule (ten times as populated) and the radius bounds are
those of the rules analyser, and the caps of D-08 apply. What is refused is
said (« Non compris »), never applied. Text shown back to the visitor is only
their own words: a text of the model that is not a part of the sentence is
replaced by the name of the indicator or a neutral word.

Two checks the schema cannot express come first (:func:`garder_valeurs`),
measured on the real run of 2026-12-02 (116 -> 119 exact sentences out of 126,
4 -> 2 wrong): a bound whose number is not written in the sentence was invented
(D-06), and a territory that contains the commune named alone adds nothing.
"""

import re
from decimal import Decimal, InvalidOperation
from typing import Any

from app.common.exceptions import ErreurApiError
from app.recherche.analyse import (
    Ambiguite,
    CritereLu,
    Lecture,
    NonCompris,
    Proposition,
    RayonLu,
    _valider,
)
from app.recherche.criteres import (
    INDICATEURS,
    MAX_REGIONS,
    PAR_PAGE_MAX,
    RAYON_DEFAUT_KM,
    RAYON_MAX_KM,
    RAYON_MIN_KM,
    Critere,
    Rayon,
    Tri,
    lire_critere,
    tri_par_defaut,
)
from app.recherche.lexique import (
    HOMONYME_DOMINANT,
    RAISON_COMMUNE,
    RAISON_DISTANCE_SANS_COMMUNE,
    RAISON_MOT,
    RAISON_RAYON_BORNE,
    RAISON_TRAJET,
    SEUILS_PROPOSES,
)
from app.recherche.lieux import TERRITOIRES, Commune, Referentiel, normaliser
from app.recherche.territoires import (
    ANCIENNES_REGIONS,
    DEPARTEMENTS_NOMS,
    REGIONS,
    ordre_departement,
)

RAISON_SANS_SEUIL = "indicateur sans seuil : précisez une valeur"
RAISON_HORS_PLAGE = "valeur hors des valeurs plausibles"
RAISON_INAPPLICABLE = "critère que nous ne savons pas appliquer"
RAISON_TERRITOIRE = "territoire non reconnu"
RAISON_TRI = "ordre demandé sans indicateur reconnu"

# Why each topic the model files as not served is not served; the same words
# as the rules analyser's (lexique.HORS_SUJET) wherever it has some.
RAISONS_MOTIF: dict[str, str] = {
    "littoral": "littoral : non servi",
    "calme_securite": "calme, sécurité : non servis par commune",
    "climat": "climat : non servi",
    "note_globale": "note globale d'un lieu : nous ne notons pas les communes",
    "rendement_ou_budget": (
        "rendement : un calcul d'estimation, que nous ne faisons pas"
    ),
    "evolution_des_prix": "évolution des prix : pas encore cherchable",
    "critere_du_logement": (
        "critère d'un logement : nous décrivons des communes, pas des biens"
    ),
    "prix_total": "prix total d'un logement : seul le prix au m² est servi",
    "zone_tendue": (
        "« zone tendue » (taxe sur les logements vacants) : liste pas encore cherchable"
    ),
    "equipement_ou_transport": "équipement nommé : pas encore cherchable par type",
    "temps_de_trajet": RAISON_TRAJET,
    "commune_comme_perimetre": RAISON_COMMUNE,
    "exclusion_de_lieu": "exclusion d'une commune : pas encore possible",
    "annee_choisie": (
        "année choisie : les prix portent sur les 12 derniers mois connus"
    ),
    "nombre_sans_comparateur": "nombre sans comparateur",
    "autre": RAISON_MOT,
}

# Numbers written in digits: « 5 000 », « 1,5 », « 20k » (20 and 20 000).
_NOMBRE = re.compile(
    r"(\d{1,3}(?:[\u00a0\u202f .]\d{3})+|\d+)(?:[,.](\d+))?"
    r"(?:\s*(k|mille)(?![a-zà-ÿ]))?",
    re.IGNORECASE,
)
_COTES = {"lt": ("haut",), "lte": ("haut",), "gt": ("bas",), "gte": ("bas",)}


def nombres_dits(phrase: str) -> set[Decimal]:
    """Numbers written in digits in the sentence (« 20k » counted as 20 and 20 000)."""
    vus: set[Decimal] = set()
    for m in _NOMBRE.finditer(phrase):
        entier = re.sub(r"[\u00a0\u202f .]", "", m.group(1))
        valeur = Decimal(f"{entier}.{m.group(2)}" if m.group(2) else entier)
        vus.add(valeur)
        if m.group(3):
            vus.add(valeur * 1000)
    return vus


def _decimal(valeur: object) -> Decimal | None:
    if isinstance(valeur, bool) or not isinstance(valeur, int | float):
        return None
    try:
        return Decimal(str(valeur))
    except InvalidOperation:  # pragma: no cover - nan and inf have no str form here
        return None


def _invente(critere: dict[str, Any], dits: set[Decimal]) -> bool:
    """A bound not written in the sentence (zero allowed with lt, lte and gt)."""
    valeurs = [critere.get("valeur")]
    if critere.get("op") == "between":
        valeurs.append(critere.get("valeur_max"))
    for brute in valeurs:
        if brute is None:
            continue
        valeur = _decimal(brute)
        if valeur is None:
            return True
        if valeur == 0 and critere.get("op") in ("lt", "lte", "gt"):
            continue
        if valeur not in dits:
            return True
    return False


def garder_valeurs(
    sortie: dict[str, Any], phrase: str, referentiel: Referentiel
) -> dict[str, Any]:
    """The output with what the sentence does not say moved to « à préciser ».

    - A bound whose number is not written in digits in the sentence was invented
      (D-06): the criterion becomes « à préciser » (``gte 0`` included, which says
      nothing). Numbers written in words (« trois cents ») are not read: such a
      bound is « à préciser » too, a loss accepted, never a wrong filter.
    - A class criterion that lists every class of its indicator filters nothing
      (« zone abc Annecy » read as Abis to C): « à préciser ».
    - A radius whose km are not written falls back to the default radius.
    - A territory that contains the commune named alone is dropped.
    """
    dits = nombres_dits(phrase)
    garde: dict[str, Any] = dict(sortie)
    criteres, a_preciser = [], list(sortie.get("a_preciser") or [])
    for critere in sortie.get("criteres") or []:
        definition = INDICATEURS.get(critere.get("indicateur", ""))
        toutes = (
            critere.get("op") == "in"
            and definition is not None
            and set(definition.classes) <= set(critere.get("classes") or [])
        )
        if _invente(critere, dits) or toutes:
            a_preciser.append(
                {"texte": critere.get("texte", ""), "indicateur": critere["indicateur"]}
            )
        else:
            criteres.append(critere)
    garde["criteres"], garde["a_preciser"] = criteres, a_preciser
    rayon = sortie.get("rayon")
    if rayon and rayon.get("km") is not None:
        km = _decimal(rayon["km"])
        if km is None or km not in dits:
            garde["rayon"] = {**rayon, "km": None}
    seule = sortie.get("commune_seule")
    if seule and sortie.get("territoires"):
        _, choix = choix_commune(referentiel, seule)
        if len(choix) == 1:
            garde["territoires"] = [
                t
                for t in sortie["territoires"]
                if not ((lu := territoire(t)) and choix[0].departement in lu[0])
            ]
    return garde


def choix_commune(
    referentiel: Referentiel, nom: str
) -> tuple[str, tuple[Commune, ...]]:
    """(normalised name, communes) of a name, an article added or removed."""
    cle = normaliser(nom)
    sans_article = re.sub(r"^(?:le|la|les|l) ", "", cle)
    essais = [cle, sans_article] + [
        f"{a} {sans_article}" for a in ("le", "la", "les", "l")
    ]
    for essai in essais:
        if essai in referentiel.index:
            return essai, tuple(referentiel.index[essai])
    return cle, ()


def territoire(nom: str) -> tuple[list[str], list[str], str | None] | None:
    """(departements, regions, former region) a scope name designates, or None."""
    n = normaliser(nom)
    n = re.sub(
        r"^(?:departements?|dept?|region|ancienne region|l ancienne|le|la|les|l)\s+",
        "",
        n,
    )
    n = re.sub(r"^(?:departements?|dept?|region)\s+", "", n).strip()
    code = n.upper()
    if re.fullmatch(r"\d", code):
        code = "0" + code
    if code in DEPARTEMENTS_NOMS:
        return [code], [], None
    lu = TERRITOIRES.get(n)
    if lu is None:
        return None
    if lu.genre == "dep":
        return [lu.code], [], None
    if lu.genre == "region":
        return [], [lu.code], None
    return list(ANCIENNES_REGIONS[lu.code]), [], lu.code


def _mots(texte: object, phrase: str, defaut: str) -> str:
    """The visitor's own words, or *defaut*: never a text the model made up."""
    if isinstance(texte, str) and texte.strip():
        mots = normaliser(texte)
        if mots and f" {mots} " in f" {normaliser(phrase)} ":
            return texte.strip()[:80]
    return defaut


def _nombre(valeur: Decimal) -> str:
    return format(valeur.normalize(), "f")


def _critere(brut: dict[str, Any]) -> Critere:
    """The whitelisted criterion of one output item (ErreurApiError, ValueError)."""
    indicateur, op = str(brut["indicateur"]), str(brut["op"])
    if op == "in":
        return lire_critere(f"{indicateur}.in.{','.join(brut['classes'])}")
    valeur = _decimal(brut.get("valeur"))
    if valeur is None:
        raise ValueError("valeur manquante")
    if op == "between":
        haut = _decimal(brut.get("valeur_max"))
        if haut is None:
            raise ValueError("borne manquante")
        bas, haut = sorted((valeur, haut))
        return lire_critere(f"{indicateur}.between.{_nombre(bas)}..{_nombre(haut)}")
    return lire_critere(f"{indicateur}.{op}.{_nombre(valeur)}")


def _criteres(sortie: dict[str, Any], phrase: str, lecture: Lecture) -> None:
    for brut in sortie.get("criteres") or []:
        definition = INDICATEURS.get(str(brut.get("indicateur")))
        nom = definition.nom if definition else "critère"
        try:
            critere = _critere(brut)
        except (ErreurApiError, ValueError, TypeError, KeyError):
            raison = (
                RAISON_INAPPLICABLE
                if brut.get("op") == "in" or definition is None
                else RAISON_HORS_PLAGE
            )
            lecture.non_compris.append(
                NonCompris(_mots(brut.get("texte"), phrase, nom), raison)
            )
            continue
        lecture.criteres.append(CritereLu(critere))


def _a_preciser(sortie: dict[str, Any], phrase: str, lecture: Lecture) -> None:
    for brut in sortie.get("a_preciser") or []:
        cle = brut.get("indicateur")
        definition = INDICATEURS.get(cle) if isinstance(cle, str) else None
        defaut = definition.nom if definition else "précision"
        seuil = SEUILS_PROPOSES.get(cle) if definition else None
        if seuil is not None:
            critere = lire_critere(f"{cle}.{seuil[0]}.{seuil[1]}")
            lecture.propositions.append(
                Proposition(critere.libelle(), "f", critere.parametre())
            )
        lecture.non_compris.append(
            NonCompris(
                _mots(brut.get("texte"), phrase, defaut),
                RAISON_SANS_SEUIL
                + (" (une valeur vous est proposée)" if seuil else ""),
            )
        )


def _non_servi(sortie: dict[str, Any], phrase: str, lecture: Lecture) -> None:
    for brut in sortie.get("non_servi") or []:
        raison = RAISONS_MOTIF.get(str(brut.get("motif")), RAISON_MOT)
        lecture.non_compris.append(
            NonCompris(_mots(brut.get("texte"), phrase, "précision"), raison)
        )


def _territoires(sortie: dict[str, Any], phrase: str, lecture: Lecture) -> None:
    deps: list[str] = []
    regions: list[str] = []
    for nom in sortie.get("territoires") or []:
        lu = territoire(str(nom))
        if lu is None:
            lecture.non_compris.append(
                NonCompris(_mots(nom, phrase, "territoire"), RAISON_TERRITOIRE)
            )
            continue
        deps += lu[0]
        regions += lu[1]
        if lu[2] is not None:
            lecture.hypotheses.append(
                f"{lu[2]} lue comme ses départements d'avant 2016 : {', '.join(lu[0])}"
            )
    lecture.departements = sorted(dict.fromkeys(deps), key=ordre_departement)
    regions = [r for r in dict.fromkeys(regions) if r in REGIONS]
    if len(regions) > MAX_REGIONS:
        lecture.non_compris.append(
            NonCompris(
                ", ".join(REGIONS[r][0] for r in regions[MAX_REGIONS:]),
                f"{MAX_REGIONS} régions au plus",
            )
        )
    lecture.regions = regions[:MAX_REGIONS]


def _choix(
    referentiel: Referentiel, nom: str, lecture: Lecture
) -> tuple[str, tuple[Commune, ...]]:
    """The communes a name designates, with the rules analyser's homonym rule."""
    cle, choix = choix_commune(referentiel, nom)
    if len(choix) > 1 and choix[0].population >= HOMONYME_DOMINANT * max(
        choix[1].population, 1
    ):
        lecture.hypotheses.append(
            f"« {cle} » lu comme {choix[0].nom} ({choix[0].departement}) : "
            f"{len(choix) - 1} autre(s) commune(s) de ce nom, bien moins peuplée(s)"
        )
        return cle, choix[:1]
    if len(choix) > 1:
        lecture.ambiguites.append(Ambiguite(cle, choix))
    return cle, choix


def _rayon(
    sortie: dict[str, Any], phrase: str, referentiel: Referentiel, lecture: Lecture
) -> None:
    brut = sortie.get("rayon")
    if not brut:
        return
    nom = _mots(brut.get("commune"), phrase, "commune")
    km_lu = brut.get("km")
    km = RAYON_DEFAUT_KM if km_lu is None else km_lu
    if not isinstance(km, int) or not RAYON_MIN_KM <= km <= RAYON_MAX_KM:
        lecture.non_compris.append(NonCompris(nom, RAISON_RAYON_BORNE))
        return
    cle, choix = _choix(referentiel, str(brut.get("commune", "")), lecture)
    if not choix:
        lecture.non_compris.append(NonCompris(nom, RAISON_DISTANCE_SANS_COMMUNE))
    elif len(choix) > 1:
        lecture.rayon_a_choisir = (cle, km)
    else:
        lecture.rayon = RayonLu(
            Rayon(choix[0].code_insee, km), choix[0], par_defaut=km_lu is None
        )


def _commune_seule(
    sortie: dict[str, Any], phrase: str, referentiel: Referentiel, lecture: Lecture
) -> None:
    nom = sortie.get("commune_seule")
    if not nom:
        return
    _, choix = _choix(referentiel, str(nom), lecture)
    if len(choix) == 1:
        lecture.renvoi_fiche = choix[0]
    lecture.non_compris.append(
        NonCompris(
            _mots(nom, phrase, choix[0].nom if choix else "commune"), RAISON_COMMUNE
        )
    )


def _tri_et_limite(sortie: dict[str, Any], lecture: Lecture) -> None:
    brut = sortie.get("tri")
    if brut:
        definition = INDICATEURS.get(str(brut.get("indicateur")))
        sens = brut.get("sens")
        if (
            definition is None
            or not definition.numerique
            or sens not in ("asc", "desc")
        ):
            lecture.non_compris.append(NonCompris("tri", RAISON_TRI))
        else:
            defaut = tri_par_defaut(lu.critere for lu in lecture.criteres)
            # A sort equal to the default of the criteria is not written (D-08).
            if (definition.cle, sens) != (defaut.indicateur, defaut.sens):
                lecture.tri = Tri(definition.cle, sens)
    limite = sortie.get("limite")
    if limite is None:
        return
    if (
        isinstance(limite, int)
        and not isinstance(limite, bool)
        and 1 <= limite <= PAR_PAGE_MAX
    ):
        lecture.limite = limite
    else:
        lecture.non_compris.append(
            NonCompris("limite", f"{PAR_PAGE_MAX} communes au plus par page")
        )


def lecture_depuis_sortie(
    sortie: dict[str, Any], phrase: str, referentiel: Referentiel
) -> Lecture:
    """The validated reading of a model's output for *phrase*."""
    sortie = garder_valeurs(sortie, phrase, referentiel)
    lecture = Lecture()
    _criteres(sortie, phrase, lecture)
    _a_preciser(sortie, phrase, lecture)
    _non_servi(sortie, phrase, lecture)
    _territoires(sortie, phrase, lecture)
    _rayon(sortie, phrase, referentiel, lecture)
    _commune_seule(sortie, phrase, referentiel, lecture)
    _valider(lecture)
    _tri_et_limite(sortie, lecture)
    return lecture
