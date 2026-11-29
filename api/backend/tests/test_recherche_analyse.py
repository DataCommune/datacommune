"""The sentence analyser of the search (plan 04.14-02): its reading contract.

The corpus of the phase (60 queries) and its held-out witness (15) are test
data: every reading is compared with the hand annotation. The contract is the
probe's, never lowered: no applied criterion is wrong on any of the 75
queries; every V1 query of the corpus is read exactly; at least 10 of the 12
V1 queries of the witness are.

One change from the annotations: a distance around a commune (« proche de
Nantes », « à moins de 30 km de Bordeaux ») is not served in this delivery
([VI-4] undecided). Its expected reading is the annotation without the
radius, and the sentence must say it in « non compris »: dropped in silence,
the list would look like an answer to the question asked.

Commune names come from ``tests/data/recherche_communes.tsv``: the communes of
the referential (code, name, departement, population; public data) whose name
is a word sequence of a test sentence, with all their homonyms, extracted from
the work base on 2026-11-29. The analyser only looks names up by word
sequence, so this subset reads every test sentence as the full referential
does.
"""

import json
import time
from decimal import Decimal
from pathlib import Path

import pytest

from app.common.exceptions import ErreurApiError
from app.main import app
from app.recherche import router as recherche_router
from app.recherche.analyse import Analyseur, Lecture, lire_nombre
from app.recherche.lexique import RAISON_RAYON
from app.recherche.lieux import Commune, Referentiel

pytestmark = pytest.mark.unit

DATA = Path(__file__).parent / "data"


def _referentiel() -> Referentiel:
    communes = []
    for ligne in (DATA / "recherche_communes.tsv").read_text("utf-8").splitlines():
        code, nom, departement, population = ligne.split("\t")
        communes.append(Commune(code, nom, departement, int(population)))
    return Referentiel(communes)


ANALYSEUR = Analyseur(_referentiel())


def _nombre(valeur: Decimal) -> str:
    return str(int(valeur)) if valeur == valeur.to_integral_value() else str(valeur)


def canon(lecture: Lecture) -> list[str]:
    """The reading in the canonical form of the corpus annotations."""
    sortie = []
    symboles = {"lt": "<", "lte": "<=", "gt": ">", "gte": ">="}
    for lu in lecture.criteres:
        c = lu.critere
        if c.op == "between":
            assert c.bornes is not None
            sortie.append(
                f"{c.indicateur}={_nombre(c.bornes[0])}..{_nombre(c.bornes[1])}"
            )
        elif c.op == "in" and c.indicateur == "dpe_median":
            ordre = c.definition.classes
            if c.classes == ordre[: len(c.classes)] and len(c.classes) > 1:
                sortie.append(f"dpe_median<={c.classes[-1]}")
            elif c.classes == ordre[-len(c.classes) :] and len(c.classes) > 1:
                sortie.append(f"dpe_median>={c.classes[0]}")
            else:
                sortie.append(f"dpe_median={','.join(c.classes)}")
        elif c.op == "in":
            sortie.append(f"{c.indicateur}={','.join(c.classes)}")
        else:
            assert c.valeur is not None
            sortie.append(f"{c.indicateur}{symboles[c.op]}{_nombre(c.valeur)}")
    if lecture.departements:
        sortie.append("dep=" + ",".join(lecture.departements))
    sortie.extend(f"region={r}" for r in lecture.regions)
    if lecture.tri:
        sortie.append(f"tri={lecture.tri.indicateur}:{lecture.tri.sens}")
    if lecture.limite:
        sortie.append(f"limite={lecture.limite}")
    return sorted(sortie)


def lire(texte: str) -> list[str]:
    return canon(ANALYSEUR.analyser(texte))


def _corpus(nom: str) -> list[dict]:
    return json.loads((DATA / nom).read_text("utf-8"))["requetes"]


CORPUS = _corpus("recherche_corpus.json")
TEMOIN = _corpus("recherche_corpus_temoin.json")
# A reading the annotation leaves out but that is right: « saint denis de la
# réunion » names La Réunion, read as its departement (probe, passage 2).
ADMIS = {41: {"dep=974"}}


def _attendu(requete: dict) -> tuple[list[str], bool]:
    """Expected reading without any radius, and whether one was asked."""
    attendu = requete.get("attendu", [])
    sans_rayon = sorted(a for a in attendu if not a.startswith("rayon="))
    return sans_rayon, len(sans_rayon) != len(attendu)


def _juge(requete: dict) -> tuple[bool, set[str]]:
    """(exact, wrong criteria) of the analyser on one annotated query."""
    lecture = ANALYSEUR.analyser(requete["texte"])
    lu = canon(lecture)
    attendu, rayon = _attendu(requete)
    faux = set(lu) - set(attendu) - ADMIS.get(requete["id"], set())
    rayon_dit = any(n.raison == RAISON_RAYON for n in lecture.non_compris)
    return lu == attendu and (rayon_dit or not rayon), faux


@pytest.mark.parametrize("requete", CORPUS + TEMOIN, ids=lambda q: str(q["id"]))
def test_no_applied_criterion_is_wrong(requete):
    _, faux = _juge(requete)

    assert not faux, f"{requete['texte']!r} applies {sorted(faux)}"


@pytest.mark.parametrize(
    "requete", [q for q in CORPUS if q["classe"] == "v1"], ids=lambda q: str(q["id"])
)
def test_every_v1_query_of_the_corpus_is_read_exactly(requete):
    exact, _ = _juge(requete)

    assert exact, f"{requete['texte']!r} read {lire(requete['texte'])}"


def test_the_witness_keeps_the_probe_score():
    v1 = [q for q in TEMOIN if q["classe"] == "v1"]
    exactes = [q["id"] for q in v1 if _juge(q)[0]]

    assert len(v1) == 12
    assert len(exactes) >= 10, exactes


@pytest.mark.parametrize(
    "requete",
    [
        q
        for q in CORPUS + TEMOIN
        if any(a.startswith("rayon=") for a in q.get("attendu", []))
    ],
    ids=lambda q: str(q["id"]),
)
def test_a_distance_is_said_not_understood_never_dropped(requete):
    lecture = ANALYSEUR.analyser(requete["texte"])

    assert any(n.raison == RAISON_RAYON for n in lecture.non_compris)
    assert lecture.classe != "entier"


# --------------------------------------------------------------- numbers --


@pytest.mark.parametrize(
    ("texte", "valeur"),
    [
        ("25k", "25000"),
        ("2,5k", "2500"),
        ("2 000", "2000"),
        ("200 000", "200000"),
        ("1.5", "1.5"),
        ("10.000", "10000"),
    ],
)
def test_numbers_read_spaces_k_and_decimal_commas(texte, valeur):
    assert lire_nombre(texte) == Decimal(valeur)


@pytest.mark.parametrize(
    ("texte", "attendu"),
    [
        ("maison moins de 2000 euros le m2 en vendée", ["dep=85", "prix_maison<2000"]),
        ("appart 3500e/m2 max dans le 69", ["dep=69", "prix_appartement<=3500"]),
        ("apparts entre 2k et 3k le m2", ["prix_appartement=2000..3000"]),
        (
            "communes de moins de 500 habitants dans le Gers",
            ["dep=32", "population<500"],
        ),
        ("communes où plus de 30% des DPE sont F ou G", ["passoires>30"]),
        (
            "appartement prix m2 < 3000 et loyer > 12",
            ["loyer_appartement>12", "prix_appartement<3000"],
        ),
        (
            "prix au m2 moins de 1300 dans la creuse et l'indre",
            ["dep=23,36", "prix_m2<1300"],
        ),
        ("communes sans passoires thermiques", ["passoires<=0"]),
        ("dpe moyen D ou mieux en vendée", ["dep=85", "dpe_median<=D"]),
        ("communes en zone A ou Abis", ["zone_abc=Abis,A"]),
        ("maison pas cher dans le cher", ["dep=18", "tri=prix_maison:asc"]),
        ("en auvergne", ["dep=03,15,43,63"]),
        (
            "les 10 communes les plus chères de France pour les appartements",
            ["limite=10", "tri=prix_appartement:desc"],
        ),
        ("appart pas cher en loire atlantique", ["dep=44", "tri=prix_appartement:asc"]),
        (
            "maisons pas trop chère en charente maritime moins de 1700",
            ["dep=17", "prix_maison<1700"],
        ),
        ("loyer moins de 9,5 € le m2", ["loyer_appartement<9.5"]),
        ("maisons (44) moins de 2000 €/m2", ["dep=44", "prix_maison<2000"]),
        (
            "maisons à moins de 2 500 €/m² en Vendée, plus de 5 000 habitants !",
            ["dep=85", "population>5000", "prix_maison<2500"],
        ),
    ],
)
def test_unit_readings_of_the_probe(texte, attendu):
    assert lire(texte) == attendu


def test_a_lowest_rate_is_an_ascending_sort():
    assert "tri=taxe_fonciere:asc" in lire(
        "taux de taxe foncière le plus bas en pays de la loire"
    )


# --------------------------------------------------- the grave defect guard --


@pytest.mark.parametrize(
    "texte",
    [
        "communes de 10 000 habitants",
        "taux de taxe foncière le plus bas pour les villes de 10 000 habitants",
        "loyer de 10 euros",
        "communes de 10 %",
        "maisons de 10 km",
        # The same numbers after a scope preposition: the look-ahead alone
        # keeps them out of the scope.
        "maisons du 10 000 euros",
        "loyer en 12 € le m2",
        "communes du 30 %",
        "dans le 10 km",
        "appartements en 60 m2",
    ],
)
def test_a_number_followed_by_digits_or_a_unit_is_never_a_departement(texte):
    assert not any(c.startswith("dep=") for c in lire(texte))


# ------------------------------------------------------ ambiguity and rest --


def test_a_total_price_is_not_a_price_per_m2():
    lecture = ANALYSEUR.analyser("maisons à 150k max")

    assert canon(lecture) == []
    assert any("prix total" in n.raison for n in lecture.non_compris)


def test_a_tax_amount_is_refused():
    lecture = ANALYSEUR.analyser("taxe foncière moins de 1000€")

    assert canon(lecture) == []
    assert lecture.classe == "rien"


def test_a_homonym_is_a_choice_never_a_guess():
    lecture = ANALYSEUR.analyser("prix immobilier saint denis")

    assert lecture.renvoi_fiche is None
    (ambiguite,) = lecture.ambiguites
    assert {c.code_insee for c in ambiguite.choix} >= {"93066", "97411"}


def test_a_dominant_homonym_is_read_and_said():
    lecture = ANALYSEUR.analyser("prix à la rochelle")

    assert lecture.renvoi_fiche is not None
    assert lecture.renvoi_fiche.code_insee == "17300"
    assert any("la rochelle" in h for h in lecture.hypotheses)


def test_a_distance_proposes_the_departement_of_the_commune():
    lecture = ANALYSEUR.analyser("commune proche de nantes")

    assert canon(lecture) == []
    assert [(p.parametre, p.valeur) for p in lecture.propositions] == [("dep", "44")]
    # The named commune is the distance's, not a page to open.
    assert lecture.renvoi_fiche is None


def test_the_sea_is_not_the_commune_of_mer():
    lecture = ANALYSEUR.analyser("maisons pas loin de la mer en bretagne")

    assert "region=53" in canon(lecture)
    assert all(n.raison != RAISON_RAYON for n in lecture.non_compris)


def test_unknown_words_are_reported():
    lecture = ANALYSEUR.analyser("ville calme en vendée")

    assert canon(lecture) == ["dep=85"]
    assert lecture.classe == "partiel"
    assert "calme" in " ".join(n.texte for n in lecture.non_compris)


def test_an_indicator_without_threshold_is_proposed_never_applied():
    lecture = ANALYSEUR.analyser(
        "ou acheter une maison a moins de 1500 €/m² avec la fibre"
    )

    assert canon(lecture) == ["prix_maison<1500"]
    assert [(p.parametre, p.valeur) for p in lecture.propositions] == [
        ("f", "fibre.gte.90")
    ]


def test_defaults_are_said():
    loyer = ANALYSEUR.analyser("loyer moins de 10 euros le m2 en Gironde")
    prix = ANALYSEUR.analyser("prix au m2 moins de 1300")

    assert [lu.par_defaut for lu in loyer.criteres] == [True]
    assert [lu.par_defaut for lu in prix.criteres] == [True]
    maison = ANALYSEUR.analyser("maison moins de 2000 euros le m2")
    assert [lu.par_defaut for lu in maison.criteres] == [False]


def test_a_full_reading_is_whole():
    lecture = ANALYSEUR.analyser(
        "communes de Loire-Atlantique avec un taux de vacance supérieur à 8%"
    )

    assert lecture.classe == "entier"


# ------------------------------------------------------------------ bounds --


@pytest.mark.parametrize(
    "texte",
    [
        "1 " * 100,
        "a" * 200,
        "moins de " * 22,
        "entre 1 et " * 18,
        ("saint " * 40)[:200],
        "9" * 200,
        "1.000." * 33,
    ],
)
def test_an_adversarial_sentence_of_200_characters_is_read_fast(texte):
    debut = time.perf_counter()
    ANALYSEUR.analyser(texte[:200])
    duree_ms = (time.perf_counter() - debut) * 1000

    assert duree_ms < 50, f"{duree_ms:.1f} ms"


def test_a_sentence_over_200_characters_is_refused():
    with pytest.raises(ErreurApiError) as refus:
        ANALYSEUR.analyser("a" * 201)

    assert refus.value.code == 422


# ------------------------------------------------------------------- route --


@pytest.fixture
def referentiel_de_test(monkeypatch):
    referentiel = ANALYSEUR.ref

    async def charger(_db):
        return referentiel

    monkeypatch.setattr(recherche_router, "referentiel_communes", charger)

    async def session():
        yield object()

    from app.database import get_db

    app.dependency_overrides[get_db] = session
    yield
    app.dependency_overrides.pop(get_db, None)


async def test_the_route_turns_the_mockup_sentence_into_criteria(
    client, referentiel_de_test
):
    response = await client.get(
        "/v1/communes/recherche/analyse",
        params={
            "q": "maisons à moins de 2 500 €/m² en Loire-Atlantique, "
            "plus de 5 000 habitants"
        },
    )

    assert response.status_code == 200, response.text
    donnees = response.json()["donnees"]
    assert donnees["requete"] == "f=prix_maison.lt.2500&f=population.gt.5000&dep=44"
    assert donnees["comprise"] == "entier"
    assert donnees["perimetre"]["departements"] == [
        {"code": "44", "nom": "Loire-Atlantique"}
    ]
    assert [c["par_defaut"] for c in donnees["criteres"]] == [False, False]


@pytest.mark.parametrize("query", ["", "q=", "q=" + "a" * 201, "q=maison&f=x"])
async def test_the_route_refuses_an_empty_long_or_mixed_query(
    client, referentiel_de_test, query
):
    response = await client.get(f"/v1/communes/recherche/analyse?{query}")

    assert response.status_code == 422, response.text
