"""The six MCP tools against the application (plans 04.12-02 and 04.12-03).

Each tool replays its /v1 route; the reads behind the route are doubles (same
method as tests/test_commune_plm.py). What is checked: the /v1 answer reaches
the agent projected, every value with its state, source, date and scale, and a
/v1 refusal is a tool error, never an empty result.
"""

from __future__ import annotations

from unittest.mock import AsyncMock

import pytest

from app.adresse import router as adresse_router
from app.adresse.schemas import ComparaisonAdresses, RechercheAdresses
from app.adresse.service import AdresseInconnueError
from app.commune import router as commune_router
from app.datasets import router as datasets_router
from tests.mcp_client import application_ouverte, client_mcp

pytestmark = pytest.mark.unit

CHAMP_MAISON = "adresse.reference_commune.prix_median_maison"
SOURCE_DVF = {
    "cle": "dvf",
    "nom": "DVF",
    "producteur": "DGFiP",
    "url": "https://www.data.gouv.fr/",
}


@pytest.fixture
def ouverte(monkeypatch):
    with application_ouverte(monkeypatch):
        yield


async def _appeler(outil: str, arguments: dict):
    async with client_mcp() as session:
        return await session.call_tool(outil, arguments)


# --- Address tools ------------------------------------------------------------


async def test_chercher_adresse_returns_ban_keys_with_their_source(
    monkeypatch, ouverte
):
    recherche = RechercheAdresses.model_validate(
        {
            "ordre_types": ["adresse", "commune"],
            "resultats": [
                {
                    "type_resultat": "adresse",
                    "ban_id": "44109_1234_00012",
                    "numero": "12",
                    "nom_voie": "Rue d'essai",
                    "code_postal": "44000",
                    "code_commune": "44109",
                    "nom_commune": "Commune d'essai",
                }
            ],
            "hebergement": {"ban": {"etat": "heberge", "departements": ["44"]}},
        }
    )
    servir = AsyncMock(return_value=recherche)
    monkeypatch.setattr(adresse_router, "servir_recherche", servir)

    resultat = await _appeler("chercher_adresse", {"saisie": "12 rue d'essai"})

    assert resultat.isError is False, resultat.content
    sortie = resultat.structuredContent
    assert sortie["etat_recherche"] == "aboutie"
    assert sortie["resultats"][0]["ban_id"] == "44109_1234_00012"
    assert sortie["source"]["cle"] == "ban"
    assert sortie["couverture_ban"]["etat"] == "heberge"
    # Agent trial: no value here, so no reading rule; no list of departements.
    assert "lecture" not in sortie
    assert "departements" not in sortie["couverture_ban"]
    assert servir.await_args.args[1] == "12 rue d'essai"


async def test_an_unknown_address_is_a_tool_error_not_an_empty_page(
    monkeypatch, ouverte
):
    monkeypatch.setattr(
        adresse_router,
        "lire_fiche_adresse",
        AsyncMock(side_effect=AdresseInconnueError()),
    )
    resultat = await _appeler("lire_adresse", {"cle_ban": "44109_1234_00099"})

    assert resultat.isError is True
    # P8 (Ianis, 2026-11-29): the reason first, the route after.
    assert resultat.content[0].text == "Adresse inconnue (404, /v1/adresse)."


async def test_comparer_adresses_keeps_gap_reason_and_absence(monkeypatch, ouverte):
    colonne = {
        "commune": {"code_insee": "44109", "nom": "Commune d'essai"},
        "departement": {"code": "44"},
        "couverture": {"etat": "heberge"},
    }
    comparaison = ComparaisonAdresses.model_validate(
        {
            "colonnes": [
                {**colonne, "ban_id": "44109_1234_00012"},
                {**colonne, "ban_id": "44109_1234_00014"},
            ],
            "groupes": [
                {
                    "cle": "commune_reference",
                    "titre": "Commune de l'adresse (référence)",
                    "lignes": [
                        {
                            "cle": "reference_commune.maisons",
                            "field_id": CHAMP_MAISON,
                            "identiques": False,
                            "cellules": [
                                {
                                    "ban_id": "44109_1234_00012",
                                    "field_id": CHAMP_MAISON,
                                    "etat": "value",
                                    "valeur": 3000,
                                    "periode": "2025",
                                    "source": SOURCE_DVF,
                                    "rattachement": "commune_reference",
                                },
                                {
                                    "ban_id": "44109_1234_00014",
                                    "field_id": CHAMP_MAISON,
                                    "etat": "insufficient_sample",
                                    "motif": "4 ventes",
                                    "source": SOURCE_DVF,
                                    "rattachement": "commune_reference",
                                    "motif_non_calcul": "donnee_absente",
                                    "identique_a_la_reference": False,
                                },
                            ],
                        }
                    ],
                }
            ],
        }
    )
    monkeypatch.setattr(
        adresse_router, "comparer_adresses", AsyncMock(return_value=comparaison)
    )

    resultat = await _appeler(
        "comparer_adresses", {"cles_ban": ["44109_1234_00012", "44109_1234_00014"]}
    )

    assert resultat.isError is False, resultat.content
    (ligne,) = resultat.structuredContent["lignes"]
    reference, comparee = ligne["cellules"]
    assert (reference["etat"], reference["valeur"], reference["date"]) == (
        "servi",
        3000,
        "2025",
    )
    assert (comparee["etat"], comparee["motif"], comparee["motif_non_calcul"]) == (
        "manquant",
        "effectif_insuffisant",
        "donnee_absente",
    )
    assert "valeur" not in comparee and "ecart" not in comparee
    # Agent trial: the definition, unit and field are said once per row, the
    # source once per answer; a cell names its source by its key.
    assert ligne["champ"] == CHAMP_MAISON
    assert ligne["definition"]
    for cellule in ligne["cellules"]:
        assert "definition" not in cellule and "champ" not in cellule
        assert cellule["source"] == "dvf"
    assert resultat.structuredContent["sources"]["dvf"]["producteur"]


# --- Commune tools ------------------------------------------------------------


def _doubler_synthese(monkeypatch, lignes: dict[str, dict]) -> None:
    async def lire(_db, codes, _sources):
        return [dict(lignes[code]) for code in codes if code in lignes]

    monkeypatch.setattr(commune_router, "commune_synthese_par_codes", lire)
    doubles = {
        "synthese_autre_maille": [],
        "fenetre_mediane_commune": None,
        "tendances_prix_par_codes": {},
        "get_provenance_facts": {},
    }
    for nom, retour in doubles.items():
        monkeypatch.setattr(commune_router, nom, AsyncMock(return_value=retour))


async def test_comparer_communes_serves_gaps_and_absences(monkeypatch, ouverte):
    _doubler_synthese(
        monkeypatch,
        {
            "44109": {
                "code_insee": "44109",
                "population": 320000,
                "annee_demographie": 2022,
            },
            "85191": {
                "code_insee": "85191",
                "population": None,
                "annee_demographie": 2022,
            },
        },
    )
    identites = {
        "44109": {"nom": "Commune A", "departement": "44"},
        "85191": {"nom": "Commune B", "departement": "85"},
    }
    monkeypatch.setattr(
        commune_router, "_commune_identities", AsyncMock(return_value=identites)
    )

    resultat = await _appeler("comparer_communes", {"codes_insee": ["44109", "85191"]})

    assert resultat.isError is False, resultat.content
    sortie = resultat.structuredContent
    assert [c["nom"] for c in sortie["communes"]] == ["Commune A", "Commune B"]
    (population,) = [c for c in sortie["criteres"] if c["cle"] == "population"]
    reference, comparee = population["cellules"]
    assert (reference["etat"], reference["valeur"], reference["date"]) == (
        "servi",
        320000,
        "2022",
    )
    assert reference["source"] == "demographie"
    assert "definition" not in reference
    assert population["definition"]
    assert sortie["sources"]["demographie"]["producteur"] == "INSEE"
    assert comparee["etat"] == "manquant"
    assert "valeur" not in comparee
    assert comparee["motif_non_calcul"] == "donnee_absente"


async def test_a_commune_out_of_coverage_is_said_so(monkeypatch, ouverte):
    from app.main import app
    from app.scope.dependencies import get_instance_scope
    from tests.scope_doubles import SCOPE_44_85

    app.dependency_overrides[get_instance_scope] = lambda: SCOPE_44_85
    _doubler_synthese(monkeypatch, {})

    resultat = await _appeler("lire_commune", {"code_insee": "75056"})

    assert resultat.isError is False, resultat.content
    sortie = resultat.structuredContent
    assert sortie["etat"] == "hors_couverture"
    assert sortie["mesures"] == []


async def test_an_unknown_commune_code_is_an_error_not_out_of_coverage(
    monkeypatch, ouverte
):
    # Real-data trial of 2026-11-29: the former code of a merged commune came
    # out « hors_couverture » on a national instance. Uncovered and unknown are
    # two things (I-4): a code without a row on a hosted territory is a tool
    # error that says what to do next.
    _doubler_synthese(monkeypatch, {})

    resultat = await _appeler("lire_commune", {"code_insee": "74011"})

    assert resultat.isError is True
    texte = resultat.content[0].text
    assert "74011" in texte
    assert "hors_couverture" not in texte
    assert "chercher_commune" in texte


async def test_commune_coverage_says_the_state_without_the_departement_list(
    monkeypatch, ouverte
):
    # Real-data trial: the ~100 hosted departements, repeated for each of the
    # 13 sources, weighed 8.4 kB of the 24.6 kB of text of one commune.
    _doubler_synthese(
        monkeypatch,
        {"44109": {"code_insee": "44109", "population": 1, "annee_demographie": 2022}},
    )

    resultat = await _appeler("lire_commune", {"code_insee": "44109"})

    assert resultat.isError is False, resultat.content
    couverture = resultat.structuredContent["couverture"]
    assert couverture
    for hebergement in couverture.values():
        assert "departements" not in hebergement
        assert hebergement["etat"] in ("heberge", "hors_couverture")


async def test_a_dpe_tie_names_the_tied_documents(monkeypatch, ouverte):
    # Real-data trial: an address with two DPE of the same day (D and E); the
    # agent got « egalite » without either document.
    from app.adresse.schemas import FicheAdresse
    from tests.test_mcp_manque import _fiche_adresse

    fiche = _fiche_adresse().model_dump(mode="json")
    fiche["reperes"]["dpe"]["valeur"] = 2
    fiche["reperes"]["dpe"]["selection"] = {
        "etat": "egalite",
        "date": "2025-10-29",
        "motif": "document_valide",
        "documents_ex_aequo": [
            {
                "numero": "A1",
                "etiquette_dpe": "D",
                "etiquette_ges": "B",
                "date_etablissement": "2025-10-29",
            },
            {
                "numero": "A2",
                "etiquette_dpe": "E",
                "etiquette_ges": "B",
                "date_etablissement": "2025-10-29",
            },
        ],
    }
    monkeypatch.setattr(
        adresse_router,
        "lire_fiche_adresse",
        AsyncMock(return_value=FicheAdresse.model_validate(fiche)),
    )

    resultat = await _appeler("lire_adresse", {"cle_ban": "44109_1234_00012"})

    assert resultat.isError is False, resultat.content
    plus_recent = resultat.structuredContent["dpe_plus_recent"]
    # « selection », not « etat »: the agent read « egalite » as a sixth state.
    assert plus_recent["selection"] == "egalite"
    assert "etat" not in plus_recent
    assert [
        (d["numero"], d["etiquette_dpe"]) for d in plus_recent["documents_ex_aequo"]
    ] == [("A1", "D"), ("A2", "E")]


async def test_lister_jeux_de_donnees_names_every_catalogue_dataset(
    monkeypatch, ouverte
):
    monkeypatch.setattr(datasets_router, "get_all_datasets", AsyncMock(return_value=[]))

    resultat = await _appeler("lister_jeux_de_donnees", {})

    assert resultat.isError is False, resultat.content
    jeux = {jeu["cle"]: jeu for jeu in resultat.structuredContent["jeux"]}
    assert {"dvf", "dpe", "ban"} <= set(jeux)
    assert jeux["dvf"]["hebergement"]["etat"] == "heberge"


async def test_a_value_served_twice_by_the_page_is_returned_once(monkeypatch, ouverte):
    # Agent trial: the clay exposure is landmark 1 and a value of the risks
    # theme; the agent got it twice in « mesures ».
    from app.adresse.schemas import FicheAdresse
    from tests.test_mcp_manque import _fiche_adresse

    fiche = _fiche_adresse().model_dump(mode="json")
    argiles = {**fiche["reperes"]["argiles"]}
    fiche["themes"] = [
        {
            "cle": "risques",
            "titre": "Risques",
            "etat": "value",
            "groupes": [{"cle": "au_point", "champs": [argiles]}],
        }
    ]
    monkeypatch.setattr(
        adresse_router,
        "lire_fiche_adresse",
        AsyncMock(return_value=FicheAdresse.model_validate(fiche)),
    )

    resultat = await _appeler("lire_adresse", {"cle_ban": "44109_1234_00012"})

    assert resultat.isError is False, resultat.content
    champs = [m["champ"] for m in resultat.structuredContent["mesures"]]
    assert champs.count("adresse.risques.argiles_au_point") == 1


async def test_commune_tools_can_be_limited_to_some_themes(monkeypatch, ouverte):
    # Agent trial: 55 criteria x 3 communes (101 kB) to answer on prices alone.
    ligne = {
        "population": 1,
        "annee_demographie": 2022,
        "prix_m2_median": 3000,
    }
    _doubler_synthese(
        monkeypatch,
        {
            "44109": {"code_insee": "44109", **ligne},
            "85191": {"code_insee": "85191", **ligne},
        },
    )
    identites = {
        "44109": {"nom": "Commune A", "departement": "44"},
        "85191": {"nom": "Commune B", "departement": "85"},
    }
    monkeypatch.setattr(
        commune_router, "_commune_identities", AsyncMock(return_value=identites)
    )

    lue = await _appeler("lire_commune", {"code_insee": "44109", "themes": ["dvf"]})
    comparees = await _appeler(
        "comparer_communes", {"codes_insee": ["44109", "85191"], "themes": ["dvf"]}
    )

    assert lue.isError is False, lue.content
    mesures = lue.structuredContent["mesures"]
    assert mesures and {m["champ"].split(".")[0] for m in mesures} == {"dvf"}
    assert set(lue.structuredContent["sources"]) == {"dvf"}
    assert comparees.isError is False, comparees.content
    criteres = comparees.structuredContent["criteres"]
    assert criteres and {c["champ"].split(".")[0] for c in criteres} == {"dvf"}


async def test_chercher_commune_finds_codes_by_name(monkeypatch, ouverte):
    # Agent trial: no way from a commune name to its INSEE code; the agent
    # guessed two codes from memory.
    from app.zone import router as zone_router

    lignes = [
        {
            "code_insee": "69123",
            "nom": "Lyon",
            "departement": "69",
            "population": 520774,
            "population_annee": 2022,
        },
        {
            "code_insee": "69381",
            "nom": "Lyon 1er Arrondissement",
            "departement": "69",
            "type_zone": "arrondissement",
            "commune_parent": "69123",
            "population": 30000,
        },
    ]
    lister = AsyncMock(return_value=(lignes, 2))
    monkeypatch.setattr(zone_router, "list_communes", lister)

    resultat = await _appeler("chercher_commune", {"nom": "Lyon"})

    assert resultat.isError is False, resultat.content
    sortie = resultat.structuredContent
    assert [c["code_insee"] for c in sortie["communes"]] == ["69123", "69381"]
    assert sortie["communes"][1]["commune_parent"] == "69123"
    assert sortie["total"] == 2
    assert sortie["liste_tronquee"] is False
    assert lister.await_args.kwargs["q"] == "Lyon"
    assert lister.await_args.kwargs["inclure_arrondissements"] is True


def test_the_themes_are_the_sources_of_the_commune_fields():
    from typing import get_args

    from app.commune.schemas import COMMUNE_FIELD_SOURCES
    from app.mcp.outils import COLONNES_COMMUNE, ThemeCommune

    attendus = {COMMUNE_FIELD_SOURCES[colonne] for colonne in COLONNES_COMMUNE}
    assert set(get_args(ThemeCommune)) == attendus


async def test_chercher_commune_says_when_its_list_is_cut(monkeypatch, ouverte):
    # Second agent trial: 10 communes shown out of 16, nothing said.
    from app.zone import router as zone_router

    ligne = {"code_insee": "69123", "nom": "Lyon", "departement": "69"}
    monkeypatch.setattr(
        zone_router, "list_communes", AsyncMock(return_value=([ligne], 16))
    )

    resultat = await _appeler("chercher_commune", {"nom": "Lyon"})

    assert resultat.isError is False, resultat.content
    assert resultat.structuredContent["liste_tronquee"] is True


async def test_a_value_published_by_arrondissement_says_so(monkeypatch, ouverte):
    # P7 (Ianis, 2026-11-29): Lyon's rents are published for its arrondissements
    # only; « non_renseigne » read as a forgotten value in the agent trial.
    _doubler_synthese(
        monkeypatch,
        {"69123": {"code_insee": "69123", "population": 1, "annee_demographie": 2022}},
    )
    arrondissement = {"code_insee": "69381", "loyer_m2_appartement": 15.0}
    monkeypatch.setattr(
        commune_router,
        "synthese_autre_maille",
        AsyncMock(return_value=[arrondissement]),
    )

    resultat = await _appeler(
        "lire_commune", {"code_insee": "69123", "themes": ["loyers"]}
    )

    assert resultat.isError is False, resultat.content
    (loyer,) = [
        m
        for m in resultat.structuredContent["mesures"]
        if m["champ"] == "loyers.loyer_m2_appartement"
    ]
    assert (loyer["etat"], loyer["motif"]) == ("manquant", "publie_par_arrondissement")
    assert "valeur" not in loyer


# --- Search by criteria (plan 04.14-05) ---------------------------------------


def _recherche_servie(**surcharge):
    """A served answer of /v1/communes/recherche: one Vendée commune listed,
    one under the sample threshold counted, never listed."""
    from app.recherche.schemas import ResultatRecherche

    donnees = {
        "criteres": [
            {
                "indicateur": "prix_maison",
                "op": "lt",
                "valeur": 2000,
                "parametre": "prix_maison.lt.2000",
                "libelle": "Prix médian des maisons inférieur à 2 000 €/m²",
                "unite": "€/m²",
                "source": "dvf",
                "plage": {"min": 847, "max": 4615},
            }
        ],
        "indicateurs": {
            "prix_maison": {
                "nom": "prix médian des maisons",
                "unite": "€/m²",
                "source": "dvf",
            }
        },
        "tri": {
            "indicateur": "prix_maison",
            "sens": "asc",
            "par_defaut": True,
            "libelle": "Trié par prix médian des maisons, ordre croissant",
        },
        "resultats": [
            {
                "code_insee": "85092",
                "nom": "Fontenay-le-Comte",
                "departement": "85",
                "population": 13806,
                "population_annee": 2022,
                "valeurs": {"prix_maison": {"valeur": 1296, "effectif": 42}},
            }
        ],
        "total": 1,
        "page": 1,
        "par_page": 20,
        "has_next": False,
        "perimetre": {
            "communes": 3,
            "departements": ["85"],
            "departements_hors_couverture": [],
        },
        "ecartees": 1,
        "exclues": {
            "total": 1,
            "par_critere": {"prix_maison": {"insufficient_sample": 1}},
            "hors_couverture": [],
        },
        "requete": "f=prix_maison.lt.2000&dep=85",
        "fenetre_mediane_dvf": "2024-12-31 → 2025-12-31",
    }
    donnees.update(surcharge)
    return ResultatRecherche.model_validate(donnees)


@pytest.fixture
def recherche_double(monkeypatch, ouverte):
    from app.recherche import router as recherche_router

    appels: list = []
    reponse: dict = {"resultat": _recherche_servie()}

    async def rechercher(_db, _scope, recherche):
        appels.append(recherche)
        return reponse["resultat"]

    monkeypatch.setattr(recherche_router, "rechercher", rechercher)
    return appels, reponse


async def test_rechercher_communes_lists_measures_and_counts_the_excluded(
    recherche_double,
):
    appels, _ = recherche_double

    resultat = await _appeler(
        "rechercher_communes",
        {
            "criteres": [{"indicateur": "prix_maison", "op": "lt", "valeur": 2000}],
            "departements": ["85"],
        },
    )

    assert resultat.isError is False, resultat.content
    sortie = resultat.structuredContent
    # The route received the same whitelisted criteria a page would send.
    (recherche,) = appels
    assert recherche.requete() == "f=prix_maison.lt.2000&dep=85&par_page=20"
    (commune,) = sortie["communes"]
    assert commune["code_insee"] == "85092"
    prix = next(m for m in commune["mesures"] if m["cle"] == "prix_maison")
    assert prix["etat"] == "servi"
    assert prix["valeur"] == 1296
    assert prix["source"] == "dvf"
    assert prix["date"] == "2024-12-31 → 2025-12-31"
    assert prix["echelle"] == "commune"
    population = next(m for m in commune["mesures"] if m["cle"] == "population")
    assert (population["valeur"], population["date"]) == (13806, "2022")
    # The commune under the threshold is never listed: counted, with its reason.
    assert sortie["exclues"] == {
        "total": 1,
        "par_critere": {
            "prix_maison": [
                {"etat": "manquant", "motif": "effectif_insuffisant", "communes": 1}
            ]
        },
    }
    assert (
        sortie["total"] + sortie["exclues"]["total"] + sortie["hors_criteres"]
        == (sortie["perimetre"]["communes"])
    )
    assert set(sortie["sources"]) == {"dvf", "demographie"}


async def test_an_out_of_coverage_exclusion_keeps_its_reason(recherche_double):
    _, reponse = recherche_double
    reponse["resultat"] = _recherche_servie(
        resultats=[],
        total=0,
        ecartees=0,
        perimetre={
            "communes": 725,
            "departements": ["57"],
            "departements_hors_couverture": [],
        },
        exclues={
            "total": 725,
            "par_critere": {"prix_maison": {"out_of_coverage": 725}},
            "hors_couverture": [
                {
                    "indicateur": "prix_maison",
                    "motif": "source_sans_couverture",
                    "departements": ["57"],
                    "communes": 725,
                }
            ],
        },
    )

    resultat = await _appeler(
        "rechercher_communes",
        {
            "criteres": [{"indicateur": "prix_maison", "op": "lt", "valeur": 2000}],
            "departements": ["57"],
        },
    )

    assert resultat.isError is False, resultat.content
    sortie = resultat.structuredContent
    assert sortie["communes"] == []
    assert sortie["exclues"]["par_critere"]["prix_maison"] == [
        {
            "etat": "hors_couverture",
            "motif": "source_sans_couverture",
            "communes": 725,
            "departements": ["57"],
        }
    ]


async def test_a_measured_zero_of_a_listed_commune_is_zero(recherche_double):
    _, reponse = recherche_double
    reponse["resultat"] = _recherche_servie(
        criteres=[],
        indicateurs={
            "passoires": {
                "nom": "part des DPE classés F ou G",
                "unite": "%",
                "source": "dpe",
            }
        },
        resultats=[
            {
                "code_insee": "85001",
                "nom": "L'Aiguillon-la-Presqu'île",
                "departement": "85",
                "population": 2808,
                "population_annee": 2022,
                "valeurs": {"passoires": {"valeur": 0.0}},
            }
        ],
        exclues={"total": 0, "par_critere": {"passoires": {}}, "hors_couverture": []},
    )

    resultat = await _appeler(
        "rechercher_communes",
        {"criteres": [{"indicateur": "passoires", "op": "lte", "valeur": 0}]},
    )

    assert resultat.isError is False, resultat.content
    (commune,) = resultat.structuredContent["communes"]
    passoires = next(m for m in commune["mesures"] if m["cle"] == "passoires")
    assert passoires["etat"] == "zero"
    assert passoires["valeur"] == 0


async def test_a_criterion_outside_the_plausible_range_is_a_tool_error(
    recherche_double,
):
    appels, _ = recherche_double

    resultat = await _appeler(
        "rechercher_communes",
        {"criteres": [{"indicateur": "population", "op": "gt", "valeur": -1}]},
    )

    assert resultat.isError is True
    texte = resultat.content[0].text
    assert "422" in texte
    assert "f : " in texte
    assert appels == []


@pytest.mark.parametrize(
    "critere",
    [
        {"indicateur": "nom_commune", "op": "lt", "valeur": 1},
        {"indicateur": "prix_maison", "op": "eq", "valeur": 1},
        {"indicateur": "prix_maison", "op": "lt"},
        {"indicateur": "prix_maison", "op": "between", "bornes": [1]},
        {"indicateur": "zone_abc", "op": "in", "classes": ["A';DROP"]},
    ],
)
async def test_a_criterion_the_tool_cannot_state_is_refused(recherche_double, critere):
    appels, _ = recherche_double

    resultat = await _appeler("rechercher_communes", {"criteres": [critere]})

    assert resultat.isError is True
    assert appels == []


def test_the_search_tool_knows_every_whitelisted_indicator():
    from typing import get_args

    from app.mcp.outils import IndicateurRecherche
    from app.recherche.criteres import INDICATEURS

    assert set(get_args(IndicateurRecherche)) == set(INDICATEURS)


async def test_rechercher_communes_takes_a_radius_around_a_commune(recherche_double):
    appels, reponse = recherche_double
    reponse["resultat"] = _recherche_servie(
        perimetre={
            "communes": 3,
            "departements": ["85"],
            "departements_hors_couverture": [],
            "rayon": {
                "code_insee": "85191",
                "nom": "La Roche-sur-Yon",
                "departement": "85",
                "km": 30,
            },
        }
    )

    resultat = await _appeler(
        "rechercher_communes",
        {
            "criteres": [{"indicateur": "prix_maison", "op": "lt", "valeur": 2000}],
            "rayon": {"code_insee": "85191", "km": 30},
        },
    )

    assert resultat.isError is False, resultat.content
    (recherche,) = appels
    assert recherche.requete() == "f=prix_maison.lt.2000&rayon=85191.30&par_page=20"
    assert resultat.structuredContent["perimetre"]["rayon"]["nom"] == (
        "La Roche-sur-Yon"
    )


@pytest.mark.parametrize("km", [0, 51])
async def test_a_radius_outside_its_bounds_is_refused_by_the_tool(recherche_double, km):
    appels, _ = recherche_double

    resultat = await _appeler(
        "rechercher_communes", {"rayon": {"code_insee": "85191", "km": km}}
    )

    assert resultat.isError is True
    assert appels == []
