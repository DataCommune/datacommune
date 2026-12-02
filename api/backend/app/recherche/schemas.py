"""Response of ``GET /v1/communes/recherche`` (plan 04.14-01)."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.commune.absences import EtatAbsenceColonne


class _Modele(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Plage(_Modele):
    """Lowest and highest value served in the scope, whatever the criteria."""

    min: float = Field(description="Plus petite valeur servie dans le périmètre.")
    max: float = Field(description="Plus grande valeur servie dans le périmètre.")


class CritereServi(_Modele):
    indicateur: str = Field(description="Clé de la liste blanche.")
    op: str = Field(description="lt, lte, gt, gte, between ou in.")
    valeur: float | None = Field(
        default=None, description="Seuil (lt, lte, gt, gte) ; null sinon."
    )
    bornes: list[float] | None = Field(
        default=None, description="Bornes incluses [bas, haut] de between ; null sinon."
    )
    classes: list[str] | None = Field(
        default=None, description="Classes retenues de in ; null sinon."
    )
    parametre: str = Field(description="Valeur canonique du paramètre f.")
    libelle: str = Field(description="Le critère dit en français.")
    unite: str = Field(description="Unité affichée de la valeur (vide : sans unité).")
    source: str = Field(description="Clé du jeu de données qui sert la valeur.")
    plage: Plage | None = Field(
        default=None,
        description=(
            "Plus petite et plus grande valeur servie du critère dans le "
            "périmètre ; null pour une classe ou sans aucune valeur servie."
        ),
    )


class TriServi(_Modele):
    indicateur: str
    sens: str = Field(description="asc ou desc.")
    par_defaut: bool = Field(
        description="Vrai quand le tri n'a pas été demandé (règle D-08)."
    )
    libelle: str


class ValeurServie(_Modele):
    """A value of the commune, exactly as its fiche serves it."""

    valeur: float | str
    effectif: int | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description="Ventes retenues derrière une médiane DVF ; omis sinon.",
    )
    millesime: int | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description="Année de la valeur quand la source en donne une ; omis sinon.",
    )


class IndicateurServi(_Modele):
    """Name and unit of an indicator, as the page and the agent word it."""

    nom: str
    unite: str = Field(description="Unité affichée (vide : sans unité).")
    source: str


class CommuneTrouvee(_Modele):
    code_insee: str
    nom: str
    departement: str
    population: int | None
    population_annee: int | None
    valeurs: dict[str, ValeurServie] = Field(
        description="Valeur servie de chaque critère et de l'indicateur de tri."
    )


class HorsCouverture(_Modele):
    indicateur: str
    motif: str = Field(description="Clé D-24 (source_sans_couverture…).")
    departements: list[str]
    communes: int


class Exclues(_Modele):
    total: int = Field(
        description=(
            "Communes du périmètre sans valeur pour au moins un critère (ou pour "
            "l'indicateur de tri), comptées une fois."
        )
    )
    par_critere: dict[str, dict[EtatAbsenceColonne, int]] = Field(
        description=(
            "Par indicateur, nombre de communes sans valeur, par état d'absence de "
            "la fiche ; une commune sans valeur sur deux critères compte dans chacun."
        )
    )
    hors_couverture: list[HorsCouverture] = Field(
        description="Détail des communes hors couverture : motif et départements."
    )


class RayonServi(_Modele):
    """The radius of the scope: its commune, from the referential, and its distance."""

    code_insee: str
    nom: str
    departement: str
    km: int = Field(description="Distance géodésique au plus, de 1 à 50 km.")


class Perimetre(_Modele):
    communes: int = Field(description="Communes du périmètre avant tout critère.")
    departements: list[str] = Field(description="Départements servis du périmètre.")
    departements_hors_couverture: list[str] = Field(
        description="Départements demandés où la synthèse communale n'est pas servie."
    )
    rayon: RayonServi | None = Field(
        default=None,
        description=(
            "Communes dont le point intérieur est à moins de « km » de celui de la "
            "commune nommée (elle comprise) ; null sans rayon."
        ),
    )


class ResultatRecherche(_Modele):
    criteres: list[CritereServi]
    indicateurs: dict[str, IndicateurServi] = Field(
        description="Nom et unité de chaque indicateur lu (critères, puis tri)."
    )
    tri: TriServi
    resultats: list[CommuneTrouvee]
    total: int = Field(description="Communes qui satisfont tous les critères.")
    page: int
    par_page: int
    has_next: bool
    perimetre: Perimetre
    ecartees: int = Field(
        description=(
            "Communes qui ont toutes les valeurs mais ne satisfont pas un critère. "
            "total + exclues.total + ecartees = perimetre.communes."
        )
    )
    exclues: Exclues
    requete: str = Field(description="Chaîne de requête canonique des critères.")
    fenetre_mediane_dvf: str | None = Field(
        description="Fenêtre des médianes DVF quand un critère de prix est lu."
    )


# --- GET /v1/communes/recherche/analyse (plan 04.14-02) ----------------------


class CritereLuServi(_Modele):
    indicateur: str
    op: str
    valeur: float | None = None
    bornes: list[float] | None = None
    classes: list[str] | None = None
    parametre: str = Field(description="Valeur canonique du paramètre f.")
    libelle: str
    par_defaut: bool = Field(
        description="Vrai quand une valeur par défaut a servi à le lire (D-06)."
    )


class TerritoireLu(_Modele):
    code: str
    nom: str


class PerimetreLu(_Modele):
    departements: list[TerritoireLu]
    regions: list[TerritoireLu]


class NonComprisServi(_Modele):
    texte: str = Field(description="Les mots de la phrase, normalisés.")
    raison: str


class PropositionServie(_Modele):
    """A parameter the page may add in one gesture; never applied."""

    libelle: str
    parametre: str = Field(description="Nom du paramètre de la recherche (f, dep).")
    valeur: str


class CommuneNommee(_Modele):
    code_insee: str
    nom: str
    departement: str
    population: int


class AmbiguiteServie(_Modele):
    texte: str
    choix: list[CommuneNommee]


class RayonLuServi(_Modele):
    """A radius read in the sentence ([VI-4]): its commune and its distance."""

    code_insee: str
    nom: str
    departement: str
    km: int
    par_defaut: bool = Field(description="Vrai pour « près de X » : 20 km par défaut.")
    parametre: str = Field(description="Valeur du paramètre rayon de la recherche.")


class RayonAChoisir(_Modele):
    """A radius around a name several communes bear: never applied."""

    texte: str = Field(description="Le nom lu, normalisé (voir « ambiguites »).")
    km: int


class AnalysePhrase(_Modele):
    criteres: list[CritereLuServi]
    perimetre: PerimetreLu
    tri: TriServi | None = Field(description="Ordre lu dans la phrase ; null sinon.")
    limite: int | None = Field(description="Nombre de communes demandé ; null sinon.")
    non_compris: list[NonComprisServi]
    propositions: list[PropositionServie]
    ambiguites: list[AmbiguiteServie]
    hypotheses: list[str] = Field(
        description="Lectures faites d'office et dites (homonyme, ancienne région)."
    )
    rayon: RayonLuServi | None = Field(
        default=None, description="Distance autour d'une commune, lue ; null sinon."
    )
    rayon_a_choisir: RayonAChoisir | None = Field(
        default=None,
        description=(
            "Distance autour d'un nom porté par plusieurs communes : à choisir "
            "parmi « ambiguites », jamais appliquée."
        ),
    )
    renvoi_fiche: CommuneNommee | None = Field(
        description="Commune nommée seule : sa fiche répond mieux qu'une liste."
    )
    comprise: str = Field(description="entier, partiel ou rien.")
    requete: str = Field(
        description=(
            "Chaîne de requête de GET /v1/communes/recherche ; vide quand rien "
            "n'a été compris. Elle porte les critères, jamais la phrase."
        )
    )
    lecteur: Literal["regles", "modele"] = Field(
        default="regles",
        description=(
            "Qui a lu la phrase : regles (l'analyseur à règles et son lexique) ou "
            "modele (un modèle de langage à sortie contrainte, dont chaque critère "
            "est validé par la liste blanche), quand l'instance l'active."
        ),
    )


class PlagePlausible(_Modele):
    """Bounds a criterion value must stay within (contract of the fiche fields)."""

    min: float | None = Field(description="Plus petite valeur plausible.")
    max: float | None = Field(description="Plus grande valeur plausible.")


class RepereServi(_Modele):
    mediane: float | None = Field(
        description=(
            "Médiane des communes du périmètre qui servent une valeur ; null pour "
            "une classe (zone ABC, DPE)."
        )
    )
    communes_servies: int = Field(description="Communes qui servent une valeur.")
    communes: int = Field(description="Communes du périmètre servi.")


class IndicateurCatalogue(_Modele):
    cle: str = Field(description="Clé de f=<cle>.<op>.<valeur>.")
    theme: str = Field(description="Thème du panneau des critères.")
    libelle_court: str = Field(description="Libellé court d'un champ.")
    nom: str
    unite: str
    operateurs: list[str] = Field(description="Opérateurs permis pour ce critère.")
    classes: list[str] | None = Field(
        description="Vocabulaire fermé, de la première à la dernière classe ; null "
        "pour un nombre."
    )
    plage: PlagePlausible | None = Field(
        description="Valeurs plausibles d'un critère chiffré ; null pour une classe."
    )
    source: str
    source_nom: str = Field(description="Nom de la source, pour le bouton d'info.")
    source_producteur: str
    repere: RepereServi | None = Field(
        description=(
            "Repère du périmètre servi ; null quand l'indicateur n'est servi nulle "
            "part ou que les repères ne sont pas lisibles, jamais un zéro."
        )
    )


class CatalogueIndicateurs(_Modele):
    indicateurs: list[IndicateurCatalogue] = Field(
        description="Les dix-neuf indicateurs, thème après thème, dans un ordre fixe."
    )
    lecture_par_modele: bool = Field(
        description=(
            "Une phrase peut être lue par un modèle de langage sur cette instance "
            "(GET /v1/communes/recherche/analyse) : à dire avant l'envoi."
        )
    )
    reperes_disponibles: bool = Field(
        description=(
            "Faux quand la synthèse communale n'a pas pu être lue : chaque repère "
            "est alors null, le catalogue reste servi."
        )
    )
