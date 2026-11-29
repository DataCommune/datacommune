"""The six tools of the MCP server (D-07): /v1 replayed, values projected.

Each tool replays one existing /v1 route through ``canal.lire_v1`` and projects
its values with ``contrat.mesure``; nothing here reads data or computes a
figure. A /v1 refusal (404, 422, 429, 503) is a tool error carrying its status,
never an empty result.
"""

from collections.abc import Awaitable, Callable, Collection
from dataclasses import dataclass
from typing import Annotated, Any, Literal
from urllib.parse import quote

from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from starlette.requests import Request

from app.adresse.schemas import (
    ColonneAdresse,
    CorrespondanceNumeroRecherche,
    CouvertureAdresse,
    DesignationEcartee,
    DocumentSelectionne,
    IdentiteAdresse,
    MotifNonCalculAdresse,
    ResultatRechercheAdresse,
)
from app.common.schemas import DatasetHosting, DatasetProvenance
from app.commune.schemas import (
    COMMUNE_FIELD_SOURCES,
    CodeHorsCouverture,
    Ecart,
    MotifNonCalcul,
    ResultatCommuneSynthese,
    commune_field_id,
)
from app.mcp.canal import ReponseV1, lire_v1
from app.mcp.contrat import (
    LECTURE_COURTE,
    MOTIF_RAISON_NON_DECLAREE,
    CelluleMcp,
    Ecartee,
    Echelle,
    ElementMcp,
    EtatMcp,
    Mesure,
    MotifMcp,
    SourceMcp,
    ValeurEcartee,
    contrat_du_champ,
    echelle_du_rattachement,
    mesure,
    projeter_etat,
    source_du_catalogue,
    sources_des,
)

# Same syntax as the /v1 path parameter (app.adresse.router.BAN_ID_PATTERN).
_CLE_BAN = Annotated[
    str,
    StringConstraints(
        max_length=40,
        pattern=r"^[0-9][0-9AB][0-9]{3}_[0-9A-Za-z]{4,6}(_[0-9]{5}(_[^\s/\\]{1,10})?)?$",
    ),
]
_CODE_INSEE = Annotated[
    str, StringConstraints(pattern=r"^(?:\d{5}|2[AB]\d{3})$", to_upper=True)
]


class OutilError(Exception):
    """A tool call that cannot return a result; its text is shown to the agent."""


# --- Inputs ------------------------------------------------------------------


class _Entree(BaseModel):
    model_config = ConfigDict(extra="forbid")


class EntreeChercherAdresse(_Entree):
    saisie: str = Field(
        min_length=2,
        max_length=200,
        description=(
            "Adresse ou début d'adresse, en clair (« 12 rue des Lilas Nantes »)."
        ),
    )
    departement: str | None = Field(
        default=None,
        max_length=3,
        description="Code de département pour restreindre la recherche (44, 2A, 974).",
    )
    limite: int = Field(default=8, ge=1, le=8, description="Résultats au plus.")


class EntreeLireAdresse(_Entree):
    cle_ban: _CLE_BAN = Field(
        description="Clé de l'adresse dans la Base Adresse Nationale, rendue par "
        "chercher_adresse (ex. 44109_1234_00012)."
    )


class EntreeComparerAdresses(_Entree):
    cles_ban: list[_CLE_BAN] = Field(
        min_length=2,
        max_length=4,
        description="2 à 4 clés BAN ; la première est la référence des écarts.",
    )


# Sources of the commune values: the first segment of every commune field
# (test_mcp_outils checks this list against COLONNES_COMMUNE).
ThemeCommune = Literal[
    "connectivite",
    "demographie",
    "dpe",
    "dvf",
    "equipements",
    "fiscalite",
    "foncier_pm",
    "loyers",
    "monuments",
    "revenus",
    "scolaire",
    "vacance",
    "zonage_abc",
]
_THEMES = Field(
    default=None,
    min_length=1,
    description='Ne rendre que ces sources, par exemple ["dvf", "loyers"] '
    "pour les prix, les ventes et les loyers ; toutes si absent. dvf : prix et "
    "ventes ; loyers : loyers estimés ; dpe : étiquettes énergie ; demographie, "
    "revenus, vacance, fiscalite, equipements, scolaire, connectivite (fibre), "
    "foncier_pm (propriétaires personnes morales), monuments, zonage_abc.",
)


class EntreeChercherCommune(_Entree):
    nom: str = Field(
        min_length=2,
        max_length=100,
        description="Nom ou début de nom de la commune (« Lyon », « Saint-Denis »).",
    )
    departement: str | None = Field(
        default=None,
        max_length=3,
        description="Code de département pour départager les homonymes (93, 974).",
    )


class EntreeLireCommune(_Entree):
    code_insee: _CODE_INSEE = Field(
        description="Code INSEE de la commune ou d'un arrondissement de Paris, "
        "Lyon, Marseille (ex. 44109, 75112), rendu par chercher_commune."
    )
    themes: list[ThemeCommune] | None = _THEMES


class EntreeComparerCommunes(_Entree):
    codes_insee: list[_CODE_INSEE] = Field(
        min_length=2,
        max_length=4,
        description="2 à 4 codes INSEE distincts ; le premier est la référence.",
    )
    themes: list[ThemeCommune] | None = _THEMES


class EntreeListerJeux(_Entree):
    pass


# --- Outputs -----------------------------------------------------------------


class _Sortie(BaseModel):
    lecture: str = Field(default=LECTURE_COURTE, description="Règle de lecture.")


class HebergementMcp(BaseModel):
    """Whether this instance hosts a source for the place read, and why not.

    The list of hosted departements (/v1 ``DatasetHosting.departements``) is
    left to lister_jeux_de_donnees: repeated for every source of every commune
    it weighed a third of a commune answer (real-data trial, 2026-11-29).
    """

    etat: Literal["heberge", "hors_couverture"]
    motif: str | None = None


class SortieChercherAdresse(BaseModel):
    etat_recherche: Literal["aboutie", "trop_large"] = Field(
        description="trop_large : recherche arrêtée par son budget, aucun résultat "
        "et aucune absence établie ; préciser la commune ou le code postal."
    )
    resultats: list[ResultatRechercheAdresse]
    correspondance_numero: CorrespondanceNumeroRecherche | None = None
    couverture_ban: HebergementMcp | None = None
    source: SourceMcp


class CommuneTrouvee(BaseModel):
    code_insee: str
    nom: str
    departement: str
    type_zone: Literal["commune", "arrondissement"] = "commune"
    commune_parent: str | None = Field(
        default=None, description="Commune d'un arrondissement (69381 → 69123)."
    )
    population: int | None = None
    population_annee: int | None = None


class SortieChercherCommune(BaseModel):
    communes: list[CommuneTrouvee]
    total: int = Field(description="Communes qui répondent au nom, toutes pages.")
    liste_tronquee: bool = Field(
        description="Vrai quand d'autres communes répondent au nom : préciser le "
        "nom ou le département."
    )


class DpePlusRecent(BaseModel):
    """Most recent DPE declared at the address, as /v1 selects it.

    ``selection`` and not ``etat``: an agent read « egalite » as a sixth state
    of a value (agent trial, 2026-11-29).
    """

    selection: Literal["unique", "egalite", "indeterminee"] = Field(
        description="unique : un document à la date la plus récente ; egalite : "
        "plusieurs, aucun n'est choisi ; indeterminee : aucun document daté."
    )
    motif: str
    date: str | None = None
    numero: str | None = None
    etiquette_dpe: str | None = None
    etiquette_ges: str | None = None
    documents_ex_aequo: list[DocumentSelectionne] | None = Field(
        default=None,
        description="Pour « egalite » : les documents établis à la même date, "
        "aucun n'étant choisi.",
    )


class ThemeAbsent(BaseModel):
    """A theme of the place served without values, with its state."""

    theme: str
    titre: str
    etat: EtatMcp
    motif: MotifMcp


class SortieLireAdresse(_Sortie):
    identite: IdentiteAdresse
    couverture: CouvertureAdresse
    mesures: list[Mesure]
    sources: dict[str, SourceMcp] = Field(default_factory=dict)
    dpe_plus_recent: DpePlusRecent | None = None
    themes_absents: list[ThemeAbsent] = Field(default_factory=list)
    ecartees: list[Ecartee] = Field(default_factory=list)


class CelluleAdresse(CelluleMcp):
    """One address's value for a compared row, and its verdict to column 1."""

    cle_ban: str
    ecart: Ecart | None = None
    motif_non_calcul: MotifNonCalculAdresse | None = None
    verdict: Literal["identique", "different"] | None = None


class LigneAdresses(BaseModel):
    groupe: str
    champ: str
    definition: str | None = None
    unite: str | None = None
    identiques: bool = Field(
        description="Toutes les valeurs de la ligne sont égales (rien ne diffère)."
    )
    cellules: list[CelluleAdresse]


class SortieComparerAdresses(_Sortie):
    colonnes: list[ColonneAdresse]
    lignes: list[LigneAdresses]
    sources: dict[str, SourceMcp] = Field(default_factory=dict)
    ids_ecartes: list[str] = Field(default_factory=list)
    designations_ecartees: list[DesignationEcartee] = Field(default_factory=list)
    ecartees: list[Ecartee] = Field(default_factory=list)


class CommuneMcp(BaseModel):
    code_insee: str
    nom: str | None = None
    code_departement: str | None = None
    type_zone: Literal["commune", "arrondissement"] | None = None
    commune_parent: str | None = None


class SortieLireCommune(_Sortie):
    commune: CommuneMcp
    etat: Literal["servie", "hors_couverture"]
    couverture: dict[str, HebergementMcp] = Field(default_factory=dict)
    mesures: list[Mesure] = Field(default_factory=list)
    sources: dict[str, SourceMcp] = Field(default_factory=dict)
    ecartees: list[Ecartee] = Field(default_factory=list)


class CelluleCommune(CelluleMcp):
    """One commune's value for a criterion, and its verdict to column 1."""

    code_insee: str
    ecart: Ecart | None = None
    motif_non_calcul: MotifNonCalcul | None = None


class CritereCommunes(BaseModel):
    cle: str = Field(
        description="Critère de /v1 ; distingue deux critères d'un même champ "
        "(loyers d'appartement et de maison)."
    )
    champ: str
    definition: str | None = None
    unite: str | None = None
    identiques: bool = Field(
        description="Toutes les valeurs de la ligne sont égales (rien ne diffère)."
    )
    cellules: list[CelluleCommune]


class ColonneCommune(BaseModel):
    code_insee: str
    nom: str
    departement: str
    hebergement: HebergementMcp
    type_zone: Literal["commune", "arrondissement"] | None = None


class SortieComparerCommunes(_Sortie):
    communes: list[ColonneCommune]
    criteres: list[CritereCommunes]
    sources: dict[str, SourceMcp] = Field(default_factory=dict)
    codes_inconnus: list[str] = Field(default_factory=list)
    codes_hors_couverture: list[CodeHorsCouverture] = Field(default_factory=list)
    ecartees: list[Ecartee] = Field(default_factory=list)


class JeuDeDonnees(BaseModel):
    cle: str
    statut: str
    provenance: DatasetProvenance | None = None
    hebergement: DatasetHosting | None = None


class SortieListerJeux(BaseModel):
    jeux: list[JeuDeDonnees]


# --- /v1 replay ----------------------------------------------------------------


def _donnees(reponse: ReponseV1, route: str) -> Any:
    """The ``donnees`` of a 200, or the /v1 refusal as a tool error."""
    if reponse.statut == 200 and isinstance(reponse.corps, dict):
        return reponse.corps.get("donnees")
    corps = reponse.corps if isinstance(reponse.corps, dict) else {}
    titre = corps.get("title") or "Réponse inattendue"
    detail = corps.get("detail")
    # P8 (Ianis, 2026-11-29): the reason first; the route is for whoever debugs.
    texte = f"{titre} ({reponse.statut}, {route})."
    if detail:
        texte += f" {detail}"
    if reponse.retry_after:
        texte += f" Réessayer dans {reponse.retry_after} s."
    raise OutilError(texte)


def _source_de_valeur(source: dict | None) -> SourceMcp | None:
    if not source:
        return None
    return source_du_catalogue(source.get("cle")) or SourceMcp.model_validate(source)


def _ajouter(
    liste: list,
    ecartees: list[Ecartee],
    champ: str,
    construire: Callable[..., Mesure | CelluleMcp],
    *arguments: Any,
) -> None:
    """Append the projected value, or name it in *ecartees* when set aside."""
    try:
        liste.append(construire(*arguments))
    except ValeurEcartee as ecart:
        ecartees.append(Ecartee(champ=champ, raison=ecart.raison))


def _mesure_de_valeur_lieu(valeur: dict) -> Mesure:
    """A ``ValeurLieu`` / ``ValeurTheme`` of an address page as a ``Mesure``."""
    champ = valeur["field_id"]
    elements = [ElementMcp.model_validate(e) for e in valeur.get("elements") or []]
    return mesure(
        champ=champ,
        etat_v1=valeur["etat"],
        valeur=valeur.get("valeur"),
        motif_v1=valeur.get("motif"),
        source=_source_de_valeur(valeur.get("source")),
        date=valeur.get("periode"),
        echelle=echelle_du_rattachement(valeur.get("rattachement"), champ),
        unite=valeur.get("unite"),
        rayon_m=valeur.get("rayon_m"),
        elements=elements or None,
        liste_incomplete=bool(valeur.get("liste_incomplete")),
    )


def _etat_d_absence(etat_v1: str, motif: str | None) -> tuple[EtatMcp, MotifMcp]:
    """State and reason of a whole theme served without values (same mapping)."""
    etat, _, motif_mcp, _ = projeter_etat(etat_v1, None, motif, None)
    return etat, motif_mcp or MOTIF_RAISON_NON_DECLAREE


# --- Address tools -------------------------------------------------------------


async def chercher_adresse(
    request: Request, entree: EntreeChercherAdresse
) -> SortieChercherAdresse:
    params = {"q": entree.saisie, "limite": str(entree.limite)}
    if entree.departement:
        params["departement"] = entree.departement
    donnees = _donnees(
        await lire_v1(request, "/v1/adresses/recherche", params),
        "/v1/adresses/recherche",
    )
    source = source_du_catalogue("ban")
    if source is None:
        raise OutilError("Source BAN absente du catalogue.")
    return SortieChercherAdresse(
        etat_recherche=donnees.get("etat", "aboutie"),
        resultats=donnees["resultats"],
        correspondance_numero=donnees.get("correspondance_numero"),
        couverture_ban=(donnees.get("hebergement") or {}).get("ban"),
        source=source,
    )


async def chercher_commune(
    request: Request, entree: EntreeChercherCommune
) -> SortieChercherCommune:
    params = {
        "q": entree.nom,
        "inclure_arrondissements": "true",
        "sort_by": "population",
        "order": "desc",
        "per_page": "10",
    }
    if entree.departement:
        params["departement"] = entree.departement
    donnees = _donnees(await lire_v1(request, "/v1/communes", params), "/v1/communes")
    communes = donnees["results"]
    return SortieChercherCommune(
        communes=communes,
        total=donnees["total_count"],
        liste_tronquee=donnees["total_count"] > len(communes),
    )


def _projeter_reperes(reperes: dict, mesures: list, ecartees: list) -> None:
    valeurs = [
        reperes["dpe"],
        reperes["ventes"]["nombre"],
        reperes["ventes"]["derniere"],
        reperes["argiles"],
        reperes["reference_commune"]["maisons"],
        reperes["reference_commune"]["appartements"],
    ]
    for valeur in valeurs:
        _ajouter(mesures, ecartees, valeur["field_id"], _mesure_de_valeur_lieu, valeur)


def _dpe_plus_recent(reperes: dict | None) -> DpePlusRecent | None:
    selection = (reperes or {}).get("dpe", {}).get("selection")
    if not selection:
        return None
    document = selection.get("document") or {}
    return DpePlusRecent(
        selection=selection["etat"],
        motif=selection["motif"],
        date=selection.get("date"),
        numero=document.get("numero"),
        etiquette_dpe=document.get("etiquette_dpe"),
        etiquette_ges=document.get("etiquette_ges"),
        documents_ex_aequo=selection.get("documents_ex_aequo") or None,
    )


async def lire_adresse(
    request: Request, entree: EntreeLireAdresse
) -> SortieLireAdresse:
    route = f"/v1/adresse/{quote(entree.cle_ban, safe='')}"
    fiche = _donnees(await lire_v1(request, route), "/v1/adresse")
    mesures: list[Mesure] = []
    ecartees: list[Ecartee] = []
    themes_absents: list[ThemeAbsent] = []
    if fiche.get("reperes"):
        _projeter_reperes(fiche["reperes"], mesures, ecartees)
    for theme in fiche.get("themes") or []:
        if not theme.get("applicable", True):
            continue
        if theme["etat"] != "value":
            etat, motif = _etat_d_absence(theme["etat"], theme.get("motif"))
            themes_absents.append(
                ThemeAbsent(
                    theme=theme["cle"], titre=theme["titre"], etat=etat, motif=motif
                )
            )
        for groupe in theme.get("groupes") or []:
            for valeur in groupe.get("champs") or []:
                champ = valeur["field_id"]
                _ajouter(mesures, ecartees, champ, _mesure_de_valeur_lieu, valeur)
    mesures = _sans_doublon(mesures)
    return SortieLireAdresse(
        identite=fiche["identite"],
        couverture=fiche["couverture"],
        mesures=mesures,
        sources=sources_des(mesures),
        dpe_plus_recent=_dpe_plus_recent(fiche.get("reperes")),
        themes_absents=themes_absents,
        ecartees=ecartees,
    )


def _sans_doublon(mesures: list[Mesure]) -> list[Mesure]:
    """Each value once: a landmark is also a value of its theme (clay exposure).

    Only an identical repeat is dropped; two different values of one field
    would both stay visible.
    """
    vues: list[Mesure] = []
    for valeur in mesures:
        if valeur not in vues:
            vues.append(valeur)
    return vues


def _cellule_adresse(cellule: dict) -> CelluleAdresse:
    return CelluleAdresse.de_mesure(
        _mesure_de_valeur_lieu(cellule),
        cle_ban=cellule["ban_id"],
        ecart=cellule.get("ecart"),
        motif_non_calcul=cellule.get("motif_non_calcul"),
        verdict=cellule.get("verdict"),
    )


def _definition_et_unite(champ: str, unite: str | None) -> dict:
    contrat = contrat_du_champ(champ)
    return {
        "definition": contrat.description if contrat else None,
        "unite": unite or (contrat.unit if contrat else None),
    }


async def comparer_adresses(
    request: Request, entree: EntreeComparerAdresses
) -> SortieComparerAdresses:
    donnees = _donnees(
        await lire_v1(
            request, "/v1/adresses/comparaison", {"ids": ",".join(entree.cles_ban)}
        ),
        "/v1/adresses/comparaison",
    )
    lignes: list[LigneAdresses] = []
    ecartees: list[Ecartee] = []
    for groupe in donnees["groupes"]:
        for ligne in groupe["lignes"]:
            cellules: list[CelluleAdresse] = []
            for cellule in ligne["cellules"]:
                champ = ligne["field_id"]
                _ajouter(cellules, ecartees, champ, _cellule_adresse, cellule)
            unite = next((c.get("unite") for c in ligne["cellules"]), None)
            lignes.append(
                LigneAdresses(
                    groupe=groupe["cle"],
                    champ=ligne["field_id"],
                    **_definition_et_unite(ligne["field_id"], unite),
                    identiques=ligne["identiques"],
                    cellules=cellules,
                )
            )
    return SortieComparerAdresses(
        colonnes=donnees["colonnes"],
        lignes=lignes,
        sources=sources_des(c for ligne in lignes for c in ligne.cellules),
        ids_ecartes=donnees.get("ids_ecartes") or [],
        designations_ecartees=donnees.get("designations_ecartees") or [],
        ecartees=ecartees,
    )


# --- Commune tools -------------------------------------------------------------

# Column carrying the vintage of each source's flat columns in a /v1/commune row.
_COLONNE_DE_DATE = {
    "demographie": "annee_demographie",
    "revenus": "annee_revenus",
    "vacance": "annee_vacance",
    "fiscalite": "annee_fiscalite",
    "loyers": "annee_loyers",
    "equipements": "annee_equipements",
    "dvf": "fenetre_mediane_dvf",
}


def _colonnes_projetees() -> dict[str, str]:
    """Flat value columns of the synthesis with a contract entry (D-08).

    Vintage columns (``*.annee``) are dates of the others, not values; nested
    blocks (DVF and DPE indicators, price trend, rent objects) have no entry
    of their own and are left to /v1/commune.
    """
    colonnes = {}
    for colonne in ResultatCommuneSynthese.model_fields:
        champ = commune_field_id((colonne,))
        if champ and contrat_du_champ(champ) and not champ.endswith(".annee"):
            colonnes[colonne] = champ
    return colonnes


# Flat column of /v1/commune -> its fiche-fields id, in the order of the model.
COLONNES_COMMUNE = _colonnes_projetees()


def _provenances(meta: dict | None) -> dict[str, dict]:
    sources = (meta or {}).get("source")
    if not isinstance(sources, list):
        sources = [sources] if sources else []
    return {s["dataset"]: s for s in sources if isinstance(s, dict) and "dataset" in s}


def _date_de_provenance(provenance: dict | None) -> str | None:
    if not provenance:
        return None
    periode = provenance.get("periode") or {}
    if periode.get("statut") != "inconnue":
        if periode.get("label"):
            return periode["label"]
        if periode.get("debut") and periode.get("fin"):
            return f"{periode['debut']} → {periode['fin']}"
    importation = provenance.get("derniere_importation_reussie")
    return f"import du {importation[:10]}" if importation else None


def _date_commune(source: str, ligne: dict, provenances: dict) -> str | None:
    colonne = _COLONNE_DE_DATE.get(source)
    if colonne and ligne.get(colonne) is not None:
        return str(ligne[colonne])
    return _date_de_provenance(provenances.get(source))


def _echelle_commune(ligne: dict, colonne: str) -> Echelle:
    if colonne in (ligne.get("heritages") or {}):
        return "commune"
    return "arrondissement" if ligne.get("type_zone") == "arrondissement" else "commune"


def _mesure_de_colonne(ligne: dict, colonne: str, provenances: dict) -> Mesure:
    """A flat column of a /v1/commune row; its absence state is in ``etats``."""
    source = COMMUNE_FIELD_SOURCES[colonne]
    valeur = ligne.get(colonne)
    absence = (ligne.get("etats") or {}).get(colonne) or {}
    projetee = mesure(
        champ=COLONNES_COMMUNE[colonne],
        etat_v1="value" if valeur is not None else absence.get("etat"),
        valeur=valeur,
        motif_v1=absence.get("motif"),
        source=source_du_catalogue(source),
        date=_date_commune(source, ligne, provenances),
        echelle=_echelle_commune(ligne, colonne),
        publiee_a=absence.get("publiee_a"),
    )
    return projetee.model_copy(update={"cle": colonne})


def _du_theme(champ: str, themes: Collection[str] | None) -> bool:
    return themes is None or champ.split(".", 1)[0] in themes


def _mesures_commune(
    ligne: dict, provenances: dict, themes: Collection[str] | None
) -> tuple[list, list]:
    mesures: list[Mesure] = []
    ecartees: list[Ecartee] = []
    for colonne, champ in COLONNES_COMMUNE.items():
        if not _du_theme(champ, themes):
            continue
        _ajouter(
            mesures, ecartees, champ, _mesure_de_colonne, ligne, colonne, provenances
        )
    return mesures, ecartees


async def lire_commune(
    request: Request, entree: EntreeLireCommune
) -> SortieLireCommune:
    reponse = await lire_v1(request, "/v1/commune", {"code_insee": entree.code_insee})
    lignes = _donnees(reponse, "/v1/commune")
    meta = reponse.corps.get("meta") or {}
    if not lignes:
        hebergement = meta.get("hebergement") or {}
        if not any(h.get("etat") == "hors_couverture" for h in hebergement.values()):
            # Hosted territory, no row: an unknown code (or the former code of a
            # merged commune), not an uncovered one (I-4).
            raise OutilError(
                f"Aucune commune servie pour le code INSEE {entree.code_insee} : "
                "code absent du référentiel, ou ancien code d'une commune "
                "fusionnée. chercher_commune trouve la commune actuelle par son nom."
            )
        return SortieLireCommune(
            commune=CommuneMcp(code_insee=entree.code_insee),
            etat="hors_couverture",
            couverture=hebergement,
        )
    ligne = lignes[0]
    mesures, ecartees = _mesures_commune(ligne, _provenances(meta), entree.themes)
    return SortieLireCommune(
        commune=CommuneMcp(
            code_insee=ligne["code_insee"],
            nom=ligne.get("nom_commune"),
            code_departement=ligne.get("code_departement"),
            type_zone=ligne.get("type_zone"),
            commune_parent=ligne.get("commune_parent"),
        ),
        etat="servie",
        couverture=ligne.get("couverture") or {},
        mesures=mesures,
        sources=sources_des(mesures),
        ecartees=ecartees,
    )


def _cellule_commune(
    critere: dict, cellule: dict, colonne: dict, provenances: dict
) -> CelluleCommune:
    champ = critere["field_id"]
    source = champ.split(".", 1)[0]
    synthese = colonne.get("synthese") or {}
    absence = (synthese.get("etats") or {}).get(critere["cle"]) or {}
    motif = absence.get("motif")
    if cellule.get("etat") == "out_of_coverage" and motif is None:
        hebergement = (synthese.get("couverture") or {}).get(source) or colonne.get(
            "hebergement", {}
        )
        motif = hebergement.get("motif")
    echelle = _echelle_commune(synthese, critere["cle"]) if synthese else "commune"
    base = mesure(
        champ=champ,
        etat_v1=cellule.get("etat"),
        valeur=cellule.get("valeur"),
        motif_v1=motif,
        source=source_du_catalogue(source),
        date=cellule.get("periode") or _date_de_provenance(provenances.get(source)),
        echelle=echelle,
        unite=critere.get("unite"),
        publiee_a=absence.get("publiee_a"),
    )
    return CelluleCommune.de_mesure(
        base,
        code_insee=cellule["code_insee"],
        ecart=cellule.get("ecart"),
        motif_non_calcul=cellule.get("motif_non_calcul"),
    )


async def comparer_communes(
    request: Request, entree: EntreeComparerCommunes
) -> SortieComparerCommunes:
    reponse = await lire_v1(
        request, "/v1/communes/comparaison", {"codes": ",".join(entree.codes_insee)}
    )
    donnees = _donnees(reponse, "/v1/communes/comparaison")
    provenances = _provenances(reponse.corps.get("meta"))
    colonnes = {c["code_insee"]: c for c in donnees["communes"]}
    criteres: list[CritereCommunes] = []
    ecartees: list[Ecartee] = []
    themes = entree.themes
    for critere in donnees["criteres"]:
        if not _du_theme(critere["field_id"], themes):
            continue
        cellules: list[CelluleCommune] = []
        for cellule in critere["cellules"]:
            colonne = colonnes.get(cellule["code_insee"], {})
            _ajouter(
                cellules,
                ecartees,
                critere["field_id"],
                _cellule_commune,
                critere,
                cellule,
                colonne,
                provenances,
            )
        criteres.append(
            CritereCommunes(
                cle=critere["cle"],
                champ=critere["field_id"],
                **_definition_et_unite(critere["field_id"], critere.get("unite")),
                identiques=critere["identiques"],
                cellules=cellules,
            )
        )
    return SortieComparerCommunes(
        communes=[
            ColonneCommune(
                code_insee=c["code_insee"],
                nom=c["nom"],
                departement=c["departement"],
                hebergement=c["hebergement"],
                type_zone=(c.get("synthese") or {}).get("type_zone"),
            )
            for c in donnees["communes"]
        ],
        criteres=criteres,
        sources=sources_des(c for critere in criteres for c in critere.cellules),
        codes_inconnus=donnees.get("codes_inconnus") or [],
        codes_hors_couverture=donnees.get("codes_hors_couverture") or [],
        ecartees=ecartees,
    )


async def lister_jeux_de_donnees(
    request: Request, entree: EntreeListerJeux
) -> SortieListerJeux:
    del entree
    jeux = _donnees(await lire_v1(request, "/v1/datasets"), "/v1/datasets")
    return SortieListerJeux(
        jeux=[
            JeuDeDonnees(
                cle=jeu["nom"],
                statut=jeu["statut"],
                provenance=jeu.get("provenance"),
                hebergement=jeu.get("hebergement"),
            )
            for jeu in jeux
        ]
    )


# --- Registry -----------------------------------------------------------------


@dataclass(frozen=True)
class Outil:
    nom: str
    titre: str
    description: str
    entree: type[BaseModel]
    sortie: type[BaseModel]
    executer: Callable[[Request, Any], Awaitable[BaseModel]]

    def definition(self) -> dict:
        """The ``tools/list`` entry: schemas generated from the models."""
        return {
            "name": self.nom,
            "title": self.titre,
            "description": self.description,
            "inputSchema": self.entree.model_json_schema(),
            "outputSchema": self.sortie.model_json_schema(),
            "annotations": {
                "title": self.titre,
                "readOnlyHint": True,
                "destructiveHint": False,
                "idempotentHint": True,
                "openWorldHint": False,
            },
        }


_COMMUN = (
    " Chaque valeur est une mesure : état (servi, zero, manquant, "
    "hors_couverture, panne), source, date et échelle ; seules servi et zero portent "
    "une valeur. Données publiques ouvertes, lecture seule."
)
# P5 (Ianis, 2026-11-29): the agent found Lyon's missing rents by reading them.
_ARRONDISSEMENTS = (
    " À Paris, Lyon et Marseille, plusieurs sources (loyers, vacance, équipements, "
    "établissements scolaires) ne publient que par arrondissement : la commune "
    "entière les dit « manquant », les arrondissements les servent."
)

OUTILS: dict[str, Outil] = {
    outil.nom: outil
    for outil in (
        Outil(
            "chercher_adresse",
            "Chercher une adresse",
            "Trouve des adresses de la Base Adresse Nationale à partir d'une saisie "
            "libre et rend leur clé BAN, à passer ensuite à lire_adresse ou "
            "comparer_adresses. Aucune coordonnée n'est rendue. Une recherche "
            "« trop_large » n'établit aucune absence. Pour une commune par son "
            "nom : chercher_commune. Le premier résultat peut être une autre voie : "
            "comparer son libellé à la saisie et lire correspondance_numero avant "
            "de lire la fiche.",
            EntreeChercherAdresse,
            SortieChercherAdresse,
            chercher_adresse,
        ),
        Outil(
            "chercher_commune",
            "Chercher une commune",
            "Trouve des communes par leur nom et rend leur code INSEE, à passer "
            "à lire_commune ou comparer_communes. Paris, Lyon et Marseille "
            "viennent avec leurs arrondissements (type_zone, commune_parent). "
            "Les plus peuplées d'abord ; un département départage les homonymes.",
            EntreeChercherCommune,
            SortieChercherCommune,
            chercher_commune,
        ),
        Outil(
            "lire_adresse",
            "Lire la fiche d'une adresse",
            "Rend la fiche d'une adresse par sa clé BAN : identité, parcelle du "
            "point, nombre de DPE déclarés à l'adresse et étiquettes du plus récent "
            "(dpe_plus_recent), ventes de la parcelle, exposition aux argiles, prix "
            "médians de la commune en référence, puis bâtiment, risques, urbanisme, "
            "réseaux et transports. Un document DPE ou une vente n'est jamais "
            "rattaché à un logement. Un zéro DPE compte les documents dont "
            "l'adresse saisie correspond à la clé BAN : il n'exclut pas un DPE "
            "saisi sous une autre adresse." + _COMMUN,
            EntreeLireAdresse,
            SortieLireAdresse,
            lire_adresse,
        ),
        Outil(
            "comparer_adresses",
            "Comparer des adresses",
            "Compare 2 à 4 adresses ligne par ligne, avec pour chaque adresse après "
            "la première l'écart à la première, ou le motif pour lequel il n'est "
            "pas calculé (périodes ou méthodes différentes, donnée absente…)."
            + _COMMUN,
            EntreeComparerAdresses,
            SortieComparerAdresses,
            comparer_adresses,
        ),
        Outil(
            "lire_commune",
            "Lire une commune",
            "Rend les chiffres clés d'une commune ou d'un arrondissement de Paris, "
            "Lyon, Marseille : population, revenus, prix et ventes immobilières, "
            "loyers, DPE, vacance, fiscalité locale, équipements, fibre. Les "
            "indicateurs détaillés (quantiles, séries annuelles) restent sur "
            "l'API /v1/commune." + _ARRONDISSEMENTS + _COMMUN,
            EntreeLireCommune,
            SortieLireCommune,
            lire_commune,
        ),
        Outil(
            "comparer_communes",
            "Comparer des communes",
            "Compare 2 à 4 communes, grandes villes comprises, ou des arrondissements "
            "de Paris, Lyon, Marseille, valeur par valeur, avec l'écart à la "
            "première ou le motif pour lequel il n'est pas calculé. Aucun score ni "
            "classement. L'échelle intercommunale (métropole, EPCI) n'est pas "
            "servie : comparer les communes centres." + _ARRONDISSEMENTS + _COMMUN,
            EntreeComparerCommunes,
            SortieComparerCommunes,
            comparer_communes,
        ),
        Outil(
            "lister_jeux_de_donnees",
            "Lister les jeux de données",
            "Liste les jeux de données publics de cette instance : producteur, "
            "licence, période couverte, dernière importation, état de fraîcheur et "
            "territoires hébergés. Réponse longue : à lire pour une question sur "
            "les sources, pas avant chaque lecture.",
            EntreeListerJeux,
            SortieListerJeux,
            lister_jeux_de_donnees,
        ),
    )
}
