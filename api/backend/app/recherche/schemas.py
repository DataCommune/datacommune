"""Response of ``GET /v1/communes/recherche`` (plan 04.14-01)."""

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


class Perimetre(_Modele):
    communes: int = Field(description="Communes du périmètre avant tout critère.")
    departements: list[str] = Field(description="Départements servis du périmètre.")
    departements_hors_couverture: list[str] = Field(
        description="Départements demandés où la synthèse communale n'est pas servie."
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
