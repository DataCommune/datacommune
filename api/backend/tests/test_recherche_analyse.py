"""The sentence analyser of the search (plan 04.14-02): its reading contract.

The corpus of the phase (60 queries, plus 201-208 read on the public site) and
its held-out witness (15) are test
data: every reading is compared with the hand annotation. The contract is the
probe's, never lowered: no applied criterion is wrong on any of the 75
queries; every V1 query of the corpus is read exactly; at least 10 of the 12
V1 queries of the witness are.

A distance around a commune (« proche de Nantes », « à moins de 30 km de
Bordeaux ») is a radius since Ianis's decision of 2026-11-29 ([VI-4], « Oui,
borné à 50 km »): read as ``rayon=<code>:<km>`` as the probe annotated it, or
``rayon=?<name>:<km>`` when the name needs a choice (nothing applied then).

Commune names come from ``tests/data/recherche_communes.tsv``: the communes of
the referential (code, name, departement, population; public data) whose name
is a word sequence of a test sentence, with all their homonyms, extracted by
``scripts/sous_referentiel_communes.py`` from the referential of the work base
(2026-12-02, corpus, witness, bench and the sentences of this file). The
analyser only looks names up by word sequence, so this subset reads every test
sentence as the full referential does.
"""

import json
import time
from decimal import Decimal
from pathlib import Path
from urllib.parse import parse_qs

import pytest

from app.common.exceptions import ErreurApiError
from app.main import app
from app.recherche import router as recherche_router
from app.recherche.analyse import Analyseur, Lecture, lire_nombre
from app.recherche.criteres import Recherche, lire_recherche
from app.recherche.lexique import (
    RAISON_CLASSES_EXCLUES,
    RAISON_DISTANCE_SANS_COMMUNE,
    RAISON_NEGATION,
    RAISON_RAYON_BORNE,
    RAISON_RAYON_DOUBLE,
)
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


def _executee(lecture: Lecture) -> Recherche:
    """The search the page runs: the query string of the reading, read back."""
    return lire_recherche(parse_qs(lecture.recherche().requete()))


def canon(lecture: Lecture) -> list[str]:
    """The reading in the canonical form of the corpus annotations.

    The sort is the one the query string executes, not the one the reading
    shows: a sort read then lost on its way to the URL is not read
    (cadrage of 2026-12-01).
    """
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
    tri = _executee(lecture).tri
    if not tri.par_defaut:
        sortie.append(f"tri={tri.indicateur}:{tri.sens}")
    if lecture.limite:
        sortie.append(f"limite={lecture.limite}")
    sortie.extend(_canon_rayon(lecture))
    return sorted(sortie)


def _canon_rayon(lecture: Lecture) -> list[str]:
    """``rayon=<code>:<km>``, or ``rayon=?<name>:<km>`` when a choice is needed."""
    if lecture.rayon is not None:
        return [f"rayon={lecture.rayon.rayon.code_insee}:{lecture.rayon.rayon.km}"]
    if lecture.rayon_a_choisir is not None:
        nom, km = lecture.rayon_a_choisir
        return [f"rayon=?{nom}:{km}"]
    return []


def lire(texte: str) -> list[str]:
    return canon(ANALYSEUR.analyser(texte))


def _corpus(nom: str) -> list[dict]:
    return json.loads((DATA / nom).read_text("utf-8"))["requetes"]


CORPUS = _corpus("recherche_corpus.json")
TEMOIN = _corpus("recherche_corpus_temoin.json")
# A reading the annotation leaves out but that is right: « saint denis de la
# réunion » names La Réunion, read as its departement (probe, passage 2).
ADMIS = {41: {"dep=974"}}


def _juge(requete: dict) -> tuple[bool, set[str]]:
    """(exact, wrong criteria) of the analyser on one annotated query."""
    lu = canon(ANALYSEUR.analyser(requete["texte"]))
    attendu = sorted(requete.get("attendu", []))
    faux = set(lu) - set(attendu) - ADMIS.get(requete["id"], set())
    return lu == attendu, faux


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
def test_a_distance_to_a_commune_is_a_radius_never_dropped(requete):
    lecture = ANALYSEUR.analyser(requete["texte"])

    assert (lecture.rayon is None) != (lecture.rayon_a_choisir is None)
    assert lecture.renvoi_fiche is None
    if lecture.rayon is not None:
        assert f"rayon={lecture.rayon.rayon.parametre()}" in (
            lecture.recherche().requete()
        )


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


@pytest.mark.parametrize(
    ("texte", "attendu"),
    [
        # « au m2 » after a rent is the rent's unit; read as a price, it applied
        # a wrong filter (prix_m2 < 12) and a wrong sort (bench, 74).
        ("loyer au m2 moins de 12 €", ["loyer_appartement<12"]),
        # A direction said after the sort words: once the sort reaches the URL,
        # left unread it would run the wrong way round (bench, 119).
        (
            "communes classées par ordre croissant de loyer",
            ["tri=loyer_appartement:asc"],
        ),
        ("loyer décroissant dans le 44", ["dep=44", "tri=loyer_appartement:desc"]),
    ],
)
def test_a_rent_per_m2_and_a_sort_direction_are_read(texte, attendu):
    assert lire(texte) == attendu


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


@pytest.mark.parametrize(
    "texte",
    ["commune proche de nantes", "près de Nantes", "pas loin de Nantes"],
)
def test_near_a_commune_is_twenty_km_said_by_default(texte):
    lecture = ANALYSEUR.analyser(texte)

    assert canon(lecture) == ["rayon=44109:20"]
    assert lecture.rayon is not None and lecture.rayon.par_defaut is True
    assert lecture.propositions == []
    # The named commune is the radius's, not a page to open.
    assert lecture.renvoi_fiche is None


def test_a_distance_said_is_not_a_default():
    lecture = ANALYSEUR.analyser("à moins de 20 km de Nantes")

    assert lecture.rayon is not None and lecture.rayon.par_defaut is False
    assert lecture.recherche().requete() == "rayon=44109.20"


def test_a_homonym_of_the_radius_is_a_choice_never_applied():
    lecture = ANALYSEUR.analyser("communes près de Saint-Denis")

    assert lecture.rayon is None
    assert lecture.rayon_a_choisir == ("saint denis", 20)
    (ambiguite,) = lecture.ambiguites
    assert {c.code_insee for c in ambiguite.choix} >= {"93066", "97411"}
    assert "rayon" not in lecture.recherche().requete()


@pytest.mark.parametrize(
    ("texte", "raison"),
    [
        ("à moins de 80 km de Bordeaux", RAISON_RAYON_BORNE),
        ("à moins de 0 km de Bordeaux", RAISON_RAYON_BORNE),
        ("à moins de 30 km", RAISON_DISTANCE_SANS_COMMUNE),
    ],
)
def test_a_distance_that_cannot_be_a_radius_is_said(texte, raison):
    lecture = ANALYSEUR.analyser(texte)

    assert canon(lecture) == []
    assert [n.raison for n in lecture.non_compris] == [raison]
    assert lecture.renvoi_fiche is None


def test_one_radius_per_search():
    lecture = ANALYSEUR.analyser("près de Nantes et à moins de 10 km de Bordeaux")

    assert canon(lecture) == ["rayon=44109:20"]
    assert [n.raison for n in lecture.non_compris] == [RAISON_RAYON_DOUBLE]


def test_the_sea_is_not_the_commune_of_mer():
    lecture = ANALYSEUR.analyser("maisons pas loin de la mer en bretagne")

    assert "region=53" in canon(lecture)
    assert lecture.rayon is None and lecture.rayon_a_choisir is None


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


@pytest.mark.parametrize(
    ("texte", "tri"),
    [
        # Corpus of the probe, queries 7 and 34.
        ("commune pas chere proche de nantes", "prix_m2.asc"),
        (
            "communes de plus de 5000 hab du 44 classées par loyer",
            "loyer_appartement.desc",
        ),
        # Bench of the cadrage (2026-12-01), sentences 22, 33, 66, 74 and 119.
        (
            "gros village pas cher a acheter, pas trop de batiments mal isoles, Lot",
            "prix_m2.asc",
        ),
        ("tout sauf la zone A dans le 33, pas trop cher", "prix_m2.asc"),
        ("les villes pas cheres", "prix_m2.asc"),
        (
            "Bonjour, je suis journaliste, je prepare un papier sur les loyers qui "
            "flambent : liste des villes de plus de 30000 hab avec loyer au m2 le "
            "plus haut en Occitanie",
            "loyer_appartement.desc",
        ),
        (
            "communes du 91 triées par loyer au m2 croissant, 25 premières",
            "loyer_appartement.asc",
        ),
    ],
)
def test_a_sort_whose_type_is_a_default_reaches_the_url(texte, tri):
    lecture = ANALYSEUR.analyser(texte)

    assert lecture.tri is not None and lecture.tri.parametre() == tri
    executee = _executee(lecture).tri
    assert (executee.parametre(), executee.par_defaut) == (tri, False)


def test_a_full_reading_is_whole():
    lecture = ANALYSEUR.analyser(
        "communes de Loire-Atlantique avec un taux de vacance supérieur à 8%"
    )

    assert lecture.classe == "entier"


# ----------------------------------------- distances and durations (2026-11-29) --

TRAJET = "temps de trajet : non servi"
PRIX_TOTAL = "prix total d'un logement : seul le prix au m² est servi"


@pytest.mark.parametrize(
    ("texte", "rayon"),
    [
        # Read on the public site: « km » was cut into a thousand suffix and an
        # orphan « m », the distance was never said.
        ("moins de 30 km de Bordeaux", "rayon=33063:30"),
        ("communes à moins de 30km de Bordeaux", "rayon=33063:30"),
        ("moins de 30 kms de Bordeaux", "rayon=33063:30"),
        ("à moins de 30 kilomètres de Bordeaux", "rayon=33063:30"),
        ("dans un rayon de 20 km autour de Nantes", "rayon=44109:20"),
        ("à 30 km de Bordeaux", "rayon=33063:30"),
        ("autour de Bordeaux à moins de 50 km", "rayon=33063:50"),
    ],
)
def test_a_distance_to_a_commune_is_read_as_a_radius(texte, rayon):
    lecture = ANALYSEUR.analyser(texte)

    assert canon(lecture) == [rayon]
    assert lecture.non_compris == []
    assert lecture.renvoi_fiche is None


@pytest.mark.parametrize(
    "texte", ["à 15 min de Lyon", "à moins d'une heure de Paris", "à 2 h de Nantes"]
)
def test_a_travel_time_stays_not_understood(texte):
    lecture = ANALYSEUR.analyser(texte)

    assert canon(lecture) == []
    assert [n.raison for n in lecture.non_compris] == [TRAJET]
    assert lecture.renvoi_fiche is None


@pytest.mark.parametrize("texte", ["maisons à 30 k€", "maisons à 300k max"])
def test_a_thousand_suffix_is_still_read_as_thousands(texte):
    lecture = ANALYSEUR.analyser(texte)

    assert canon(lecture) == []
    assert [n.raison for n in lecture.non_compris] == [PRIX_TOTAL]


def test_a_thousand_suffix_still_binds_to_its_indicator():
    assert lire("communes avec un revenu médian supérieur à 25k") == [
        "revenu_median>25000"
    ]


# ------------------------------------------------- negations (2026-12-01) --
# « sauf », « hors », « ni », « sans », « pas » before a class or a comparator
# never let the condition through as said: read the right way round when that
# is sure, else said « non compris » (cadrage of 2026-12-01).


def _criteres(texte: str) -> list[str]:
    """The criteria of a reading alone, without scope, sort, limit or radius."""
    autres = ("dep=", "region=", "tri=", "limite=", "rayon=")
    return [c for c in lire(texte) if not c.startswith(autres)]


# The sentences of the cadrage's bench (126, written blind) that these fixes
# made exact, with the reading the bench expects, written here: a test never
# reads .planning/, which the public export leaves out (plan 04.14-06).
BANC_EXACT = [
    # 32: « hors zone » was taken for the exclusion of a commune.
    ("communes du Gard hors zone C", ["dep=30", "zone_abc=Abis,A,B1,B2"]),
    # 33, 35, 104, 105: the negation was dropped, the rest read as said.
    (
        "tout sauf la zone A dans le 33, pas trop cher",
        ["dep=33", "tri=prix_m2:asc", "zone_abc=Abis,B1,B2,C"],
    ),
    (
        "sans taxe d'ordures menageres au-dessus de 10%, Pays de la Loire",
        ["region=52", "teom<=10"],
    ),
    (
        "communes de bretagne sauf celles de plus de 50 000 habitants, prix "
        "maison entre 2000 et 3000",
        ["population<=50000", "prix_maison=2000..3000", "region=53"],
    ),
    (
        "ni en zone A ni en zone B1, communes d'ile de france avec loyer "
        "inferieur a 15 €/m²",
        ["loyer_appartement<15", "region=11", "zone_abc=Abis,B2,C"],
    ),
    # 66, 74, 119: the sort was read, then lost on its way to the URL.
    ("les villes pas cheres", ["tri=prix_m2:asc"]),
    (
        "Bonjour, je suis journaliste, je prepare un papier sur les loyers qui "
        "flambent : liste des villes de plus de 30000 hab avec loyer au m2 le "
        "plus haut en Occitanie",
        ["population>30000", "region=76", "tri=loyer_appartement:desc"],
    ),
    (
        "communes du 91 triées par loyer au m2 croissant, 25 premières",
        ["dep=91", "limite=25", "tri=loyer_appartement:asc"],
    ),
]


@pytest.mark.parametrize(("texte", "attendu"), BANC_EXACT, ids=lambda v: str(v)[:30])
def test_the_bench_sentences_fixed_on_2026_12_01_stay_exact(texte, attendu):
    assert lire(texte) == attendu


@pytest.mark.parametrize(
    ("texte", "attendu"),
    [
        # Bench 107: the scope stays short (« ou le 24 » is not read), the
        # negation is read the right way round.
        (
            "sans fibre a moins de 40 % mais avec plus de 5 000 habitants, dans le "
            "47 ou le 24",
            ["fibre>=40", "population>5000"],
        ),
        ("communes hors de la zone A", ["zone_abc=Abis,B1,B2,C"]),
        ("communes sauf DPE F ou pire", ["dpe_median<=E"]),
        ("pas moins de 5000 habitants", ["population>=5000"]),
        ("communes pas au-dessus de 10 % de vacance", ["vacance<=10"]),
        (
            "ni plus de 5000 habitants ni moins de 500 habitants",
            ["population<=5000", "population>=500"],
        ),
    ],
)
def test_a_negated_condition_is_read_the_right_way_round(texte, attendu):
    assert _criteres(texte) == attendu


@pytest.mark.parametrize(
    ("texte", "non_compris", "raison"),
    [
        # « sauf entre » is two intervals: not one criterion.
        (
            "maisons sauf entre 2000 et 3000 € le m2",
            "sauf entre 2000 et 3000 € le m2",
            RAISON_NEGATION,
        ),
        # Two negations: never guessed.
        (
            "communes sauf celles qui ne sont pas en zone A",
            "sauf celles qui ne sont pas en zone a",
            RAISON_NEGATION,
        ),
        (
            "communes sauf celles qui n'ont pas moins de 5000 habitants",
            "sauf celles qui n ont pas moins de 5000 habitants",
            RAISON_NEGATION,
        ),
        # A negated indicator said after its number: which way is not sure.
        ("moins de 40 % sans fibre", "moins de 40 % sans fibre", RAISON_NEGATION),
        # A property type on the way may be what is negated (no house at all).
        (
            "je ne veux pas de maison à plus de 2000 € le m2",
            "pas de maison a plus de 2000 € le m2",
            RAISON_NEGATION,
        ),
        (
            "pas de maisons en zone A",
            "pas de maisons en zone a",
            RAISON_NEGATION,
        ),
        (
            "sauf zone Abis ou A ou B1 ou B2 ou C",
            "sauf zone abis ou a ou b1 ou b2 ou c",
            RAISON_CLASSES_EXCLUES,
        ),
    ],
)
def test_a_negation_not_sure_is_said_never_applied(texte, non_compris, raison):
    lecture = ANALYSEUR.analyser(texte)

    assert _criteres(texte) == []
    assert [(n.texte, n.raison) for n in lecture.non_compris] == [(non_compris, raison)]


@pytest.mark.parametrize(
    ("texte", "attendu"),
    [
        # « sans X » is the absence of X, not a negation of the next number.
        ("sans passoires, plus de 5000 habitants", ["passoires<=0", "population>5000"]),
        # The negation of a commune or a place is not carried to a condition.
        ("communes du 44 hors Nantes de plus de 5000 habitants", ["population>5000"]),
        ("hors de la region paris, communes avec pauvrete sous 10 %", ["pauvrete<10"]),
        # « pas » inside a comparator or a sort word is not a negation of its own.
        ("pas plus de 5000 habitants, maisons pas trop chères", ["population<=5000"]),
    ],
)
def test_a_negation_of_something_else_leaves_the_condition_as_said(texte, attendu):
    assert _criteres(texte) == attendu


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


@pytest.mark.parametrize(
    ("phrase", "requete", "type_par_defaut"),
    [
        (
            "communes de plus de 5000 hab du 44 classées par loyer",
            "f=population.gt.5000&dep=44&tri=loyer_appartement.desc",
            True,
        ),
        ("les villes pas chères", "tri=prix_m2.asc", True),
        ("maison pas cher dans le cher", "dep=18&tri=prix_maison.asc", False),
    ],
)
async def test_the_route_executes_the_sort_and_says_a_default_type(
    client, referentiel_de_test, phrase, requete, type_par_defaut
):
    response = await client.get("/v1/communes/recherche/analyse", params={"q": phrase})

    assert response.status_code == 200, response.text
    donnees = response.json()["donnees"]
    assert donnees["requete"] == requete
    # The contract of the reading is unchanged: « par défaut » still says that
    # the property type of the sort was not named.
    assert donnees["tri"]["par_defaut"] is type_par_defaut


@pytest.mark.parametrize("query", ["", "q=", "q=" + "a" * 201, "q=maison&f=x"])
async def test_the_route_refuses_an_empty_long_or_mixed_query(
    client, referentiel_de_test, query
):
    response = await client.get(f"/v1/communes/recherche/analyse?{query}")

    assert response.status_code == 422, response.text


async def test_the_route_serves_a_radius_with_its_commune(client, referentiel_de_test):
    response = await client.get(
        "/v1/communes/recherche/analyse",
        params={"q": "maisons à moins de 2 000 €/m² près de Nantes"},
    )

    assert response.status_code == 200, response.text
    donnees = response.json()["donnees"]
    assert donnees["requete"] == "f=prix_maison.lt.2000&rayon=44109.20"
    assert donnees["rayon"] == {
        "code_insee": "44109",
        "nom": "Nantes",
        "departement": "44",
        "km": 20,
        "par_defaut": True,
        "parametre": "44109.20",
    }
    assert donnees["rayon_a_choisir"] is None
