"""Routes of the search by criteria (phase 4.14, D-02).

``GET /v1/communes/recherche`` executes whitelisted criteria; it never takes a
sentence. Its input is read from the whole query string, before any other
dependency: a refused criterion is a 422 naming the parameter, raised before
the database is touched.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.exceptions import ErreurApiError
from app.common.schemas import MetaReponse, ReponseApi
from app.common.semantic_contract import get_field
from app.common.sources import DATASET_SOURCES, get_meta_sources
from app.database import get_db
from app.recherche.analyse import LONGUEUR_MAX as LONGUEUR_PHRASE
from app.recherche.analyse import Lecture
from app.recherche.criteres import (
    INDICATEURS,
    ORDRE_CATALOGUE,
    Recherche,
    lire_recherche,
    nombre_json,
)
from app.recherche.garde_modele import Lecteur, lecture_par_modele, lire_phrase
from app.recherche.lieux import Commune, referentiel_communes
from app.recherche.repere import Repere, reperes
from app.recherche.requete import _hebergements, _perimetre, rechercher
from app.recherche.schemas import (
    AmbiguiteServie,
    AnalysePhrase,
    CatalogueIndicateurs,
    CommuneNommee,
    CritereLuServi,
    IndicateurCatalogue,
    NonComprisServi,
    PerimetreLu,
    PlagePlausible,
    PropositionServie,
    RayonAChoisir,
    RayonLuServi,
    RepereServi,
    ResultatRecherche,
    TerritoireLu,
    TriServi,
)
from app.recherche.territoires import DEPARTEMENTS_NOMS, REGIONS
from app.scope.dependencies import RouteHosting, get_instance_scope, hosted_datasets
from app.scope.model import InstanceScope

router = APIRouter(prefix="/v1", tags=["Recherche"])

RETRY_AFTER_S = "30"


def recherche_de_la_requete(request: Request) -> Recherche:
    """The validated search of the query string (422 on any refused input)."""
    parametres: dict[str, list[str]] = {}
    for nom, valeur in request.query_params.multi_items():
        parametres.setdefault(nom, []).append(valeur)
    return lire_recherche(parametres)


_CLES = ", ".join(INDICATEURS)


@router.get(
    "/communes/recherche",
    response_model=ReponseApi[ResultatRecherche],
    response_model_exclude_none=False,
    summary="Chercher des communes par critères",
    description=(
        "Communes qui satisfont tous les critères, avec les valeurs de leur fiche "
        "(/v1/commune). Critères : f=<indicateur>.<op>.<valeur>, répété jusqu'à "
        f"6 fois ; indicateurs : {_CLES} ; op : lt, lte, gt, gte, between "
        "(a..b, bornes incluses) pour un nombre, in (classes séparées par des "
        "virgules) pour zone_abc et dpe_median. rayon=<code_insee>.<km> (1 à 50) "
        "ne garde que les communes dont le point intérieur est à moins de km "
        "kilomètres de celui de la commune nommée, en distance géodésique. Une "
        "commune sans valeur pour un "
        "critère ou pour l'indicateur de tri n'est jamais listée ni lue comme "
        "zéro : elle est comptée dans exclues, par critère et par état. Les "
        "arrondissements de Paris, Lyon et Marseille ne sont pas listés. Tout "
        "paramètre inconnu ou hors liste est refusé (422) ; une indisponibilité "
        "est un 503 avec Retry-After, jamais une liste vide."
    ),
)
async def rechercher_communes(
    recherche: Annotated[Recherche, Depends(recherche_de_la_requete)],
    hosting: Annotated[RouteHosting, Depends(hosted_datasets("commune"))],
    scope: Annotated[InstanceScope, Depends(get_instance_scope)],
    db: Annotated[AsyncSession, Depends(get_db)],
    f: Annotated[
        list[str] | None,
        Query(description="Critère <indicateur>.<op>.<valeur>, 0 à 6 fois."),
    ] = None,
    dep: Annotated[
        list[str] | None,
        Query(description="Code de département, 12 au plus (union avec region)."),
    ] = None,
    region: Annotated[
        list[str] | None, Query(description="Code INSEE de région, 3 au plus.")
    ] = None,
    rayon: Annotated[
        str | None,
        Query(
            description=(
                "<code_insee>.<km> : communes à moins de km (1 à 50, entier) de la "
                "commune nommée, elle comprise ; combiné à dep et region par "
                "intersection."
            )
        ),
    ] = None,
    tri: Annotated[
        str | None,
        Query(
            description=(
                "<indicateur>.<asc|desc> ; défaut : premier critère numérique "
                "(croissant sous un plafond, décroissant sur un plancher), sinon "
                "population décroissante. Égalités départagées par code INSEE."
            )
        ),
    ] = None,
    page: Annotated[str | None, Query(description="Page, de 1 à 1000.")] = None,
    par_page: Annotated[
        str | None, Query(description="Lignes par page, de 1 à 100 (50).")
    ] = None,
) -> ReponseApi[ResultatRecherche]:
    """Run the criteria on the commune synthesis (plan 04.14-01).

    The declared parameters document the contract; their values are read by
    :func:`recherche_de_la_requete`, which also refuses unknown names.
    """
    del f, dep, region, rayon, tri, page, par_page  # read from the query string
    sources = sorted(
        {INDICATEURS[cle].source for cle in recherche.indicateurs()} | {"demographie"}
    )
    meta = hosting.meta(get_meta_sources(sources))
    # No served departement (none hosted included): answered without any read.
    try:
        resultat = await rechercher(db, scope, recherche)
    except HTTPException as exc:
        if exc.status_code != 503:
            raise
        raise ErreurApiError(
            503,
            "Recherche temporairement indisponible",
            str(exc.detail),
            headers={"Retry-After": RETRY_AFTER_S},
        ) from None
    return ReponseApi(donnees=resultat, meta=MetaReponse.model_validate(meta))


def phrase_de_la_requete(request: Request) -> str:
    """The sentence ``q``, alone, of 1 to 200 characters (422 otherwise)."""
    noms = set(request.query_params)
    if noms - {"q"}:
        autre = sorted(noms - {"q"})[0][:40]
        raise ErreurApiError(
            422, "Paramètre non pris en charge", f"{autre} : seul q est permis"
        )
    phrase = request.query_params.get("q", "").strip()
    if not 1 <= len(phrase) <= LONGUEUR_PHRASE:
        raise ErreurApiError(
            422,
            "Phrase invalide",
            f"q : une phrase de 1 à {LONGUEUR_PHRASE} caractères est attendue",
        )
    return phrase


def _analyse_servie(lecture: Lecture, lecteur: Lecteur = "regles") -> AnalysePhrase:
    recherche = lecture.recherche()

    def commune(c: Commune) -> CommuneNommee:
        return CommuneNommee(
            code_insee=c.code_insee,
            nom=c.nom,
            departement=c.departement,
            population=c.population,
        )

    return AnalysePhrase(
        criteres=[
            CritereLuServi(
                indicateur=lu.critere.indicateur,
                op=lu.critere.op,
                valeur=None
                if lu.critere.valeur is None
                else nombre_json(lu.critere.valeur),
                bornes=None
                if lu.critere.bornes is None
                else [nombre_json(b) for b in lu.critere.bornes],
                classes=list(lu.critere.classes) or None,
                parametre=lu.critere.parametre(),
                libelle=lu.critere.libelle(),
                par_defaut=lu.par_defaut,
            )
            for lu in lecture.criteres
        ],
        perimetre=PerimetreLu(
            departements=[
                TerritoireLu(code=d, nom=DEPARTEMENTS_NOMS[d])
                for d in lecture.departements
            ],
            regions=[TerritoireLu(code=r, nom=REGIONS[r][0]) for r in lecture.regions],
        ),
        tri=None
        if lecture.tri is None
        else TriServi(
            indicateur=lecture.tri.indicateur,
            sens=lecture.tri.sens,
            par_defaut=lecture.tri_type_par_defaut,
            libelle=lecture.tri.libelle(),
        ),
        limite=lecture.limite,
        non_compris=[
            NonComprisServi(texte=n.texte, raison=n.raison) for n in lecture.non_compris
        ],
        propositions=[
            PropositionServie(libelle=p.libelle, parametre=p.parametre, valeur=p.valeur)
            for p in lecture.propositions
        ],
        ambiguites=[
            AmbiguiteServie(texte=a.texte, choix=[commune(c) for c in a.choix])
            for a in lecture.ambiguites
        ],
        hypotheses=list(lecture.hypotheses),
        rayon=None
        if lecture.rayon is None
        else RayonLuServi(
            code_insee=lecture.rayon.commune.code_insee,
            nom=lecture.rayon.commune.nom,
            departement=lecture.rayon.commune.departement,
            km=lecture.rayon.rayon.km,
            par_defaut=lecture.rayon.par_defaut,
            parametre=lecture.rayon.rayon.parametre(),
        ),
        rayon_a_choisir=None
        if lecture.rayon_a_choisir is None
        else RayonAChoisir(
            texte=lecture.rayon_a_choisir[0], km=lecture.rayon_a_choisir[1]
        ),
        renvoi_fiche=None
        if lecture.renvoi_fiche is None
        else commune(lecture.renvoi_fiche),
        comprise=lecture.classe,
        requete="" if lecture.classe == "rien" else recherche.requete(),
        lecteur=lecteur,
    )


@router.get(
    "/communes/recherche/analyse",
    response_model=ReponseApi[AnalysePhrase],
    summary="Lire une phrase en critères de recherche",
    description=(
        "Lit une phrase française (q, 200 caractères au plus) en critères de "
        "GET /v1/communes/recherche : par des règles et un lexique, ou, quand "
        "l'instance l'active et que les règles ne comprennent pas toute la "
        "phrase, par un modèle de langage à sortie contrainte dont chaque "
        "critère, lieu et rayon est validé par la liste blanche et le "
        "référentiel ; « lecteur » dit lequel a lu. Une panne du modèle rend la "
        "lecture des règles. Rend ce qui a été compris (critères, périmètre, "
        "ordre), ce qui ne l'a pas été avec sa raison, des propositions jamais "
        "appliquées, les homonymes à choisir et la chaîne de requête des "
        "critères. Aucune donnée publiée n'est lue ; la phrase n'est ni gardée "
        "ni journalisée."
    ),
)
async def analyser_phrase(
    request: Request,
    phrase: Annotated[str, Depends(phrase_de_la_requete)],
    db: Annotated[AsyncSession, Depends(get_db)],
    q: Annotated[
        str | None, Query(description="La phrase, de 1 à 200 caractères.")
    ] = None,
) -> ReponseApi[AnalysePhrase]:
    """Read the sentence by the rules or the model (plans 04.14-02 and 09)."""
    del q  # read by phrase_de_la_requete, with the refusal of other names
    referentiel = await referentiel_communes(db)
    lecture, lecteur = await lire_phrase(phrase, request, referentiel)
    return ReponseApi(donnees=_analyse_servie(lecture, lecteur))


def _catalogue(
    lus: dict[str, Repere | None], disponibles: bool
) -> CatalogueIndicateurs:
    indicateurs = []
    for cle in ORDRE_CATALOGUE:
        definition = INDICATEURS[cle]
        plage = None
        if definition.numerique:
            contrat = get_field(definition.field_id)
            plage = PlagePlausible(min=contrat.range_min, max=contrat.range_max)
        repere = lus.get(cle)
        indicateurs.append(
            IndicateurCatalogue(
                cle=cle,
                theme=definition.theme,
                libelle_court=definition.libelle_court,
                nom=definition.nom,
                unite=definition.unite,
                operateurs=["lt", "lte", "gt", "gte", "between"]
                if definition.numerique
                else ["in"],
                classes=list(definition.classes) or None,
                plage=plage,
                source=definition.source,
                source_nom=DATASET_SOURCES[definition.source].nom,
                source_producteur=DATASET_SOURCES[definition.source].producteur,
                repere=None
                if repere is None
                else RepereServi(
                    mediane=repere.mediane,
                    communes_servies=repere.communes_servies,
                    communes=repere.communes,
                ),
            )
        )
    return CatalogueIndicateurs(
        indicateurs=indicateurs,
        lecture_par_modele=lecture_par_modele(),
        reperes_disponibles=disponibles,
    )


@router.get(
    "/communes/recherche/indicateurs",
    response_model=ReponseApi[CatalogueIndicateurs],
    summary="Les critères de recherche et leurs repères",
    description=(
        "Les dix-neuf indicateurs de GET /v1/communes/recherche, thème après "
        "thème, dans un ordre fixe : clé, thème, libellé court, nom, unité, "
        "opérateurs, classes, valeurs plausibles et un repère du périmètre servi "
        "(médiane des communes qui servent une valeur, leur nombre, le nombre de "
        "communes), lu sur la synthèse communale sous la même garde de "
        "publication que la recherche. Un indicateur servi nulle part n'a pas de "
        "repère, jamais un zéro ; une indisponibilité de la synthèse laisse le "
        "catalogue servi, sans repère (reperes_disponibles faux). "
        "lecture_par_modele dit si une phrase peut être lue par un modèle de "
        "langage sur cette instance."
    ),
)
async def catalogue_indicateurs(
    hosting: Annotated[RouteHosting, Depends(hosted_datasets("commune"))],
    scope: Annotated[InstanceScope, Depends(get_instance_scope)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ReponseApi[CatalogueIndicateurs]:
    """The whitelist for the criteria panel, with benchmarks (plan 04.14-10)."""
    sources = sorted({i.source for i in INDICATEURS.values()} | {"demographie"})
    meta = hosting.meta(get_meta_sources(sources))
    servis, _ = _perimetre(scope, Recherche())
    hebergements = _hebergements(scope, servis)
    heberges = {
        cle: [
            code
            for code in servis
            if hebergements[code][definition.source].etat == "heberge"
        ]
        for cle, definition in INDICATEURS.items()
    }
    lues = sorted(
        {
            source
            for hosting_code in hebergements.values()
            for source, h in hosting_code.items()
            if h.etat == "heberge"
        }
    )
    try:
        lus, disponibles = await reperes(db, servis, heberges, lues), True
    except HTTPException as exc:
        if exc.status_code != 503:
            raise
        lus, disponibles = {}, False
    return ReponseApi(
        donnees=_catalogue(lus, disponibles), meta=MetaReponse.model_validate(meta)
    )
