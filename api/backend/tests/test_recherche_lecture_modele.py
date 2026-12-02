"""A model's output becomes a Lecture only through the whitelist (plan 04.14-08).

Each refusal path and each topic not served has its test; nothing the model
returns is applied without :func:`lire_critere`, the referential, the static
territories, the homonym rule and the radius bounds.
"""

from decimal import Decimal

import pytest

from app.recherche.criteres import INDICATEURS, MAX_CRITERES
from app.recherche.lecture_modele import (
    RAISON_HORS_PLAGE,
    RAISON_INAPPLICABLE,
    RAISON_SANS_SEUIL,
    RAISON_TERRITOIRE,
    RAISON_TRI,
    RAISONS_MOTIF,
    garder_valeurs,
    lecture_depuis_sortie,
    nombres_dits,
)
from app.recherche.lexique import (
    HORS_SUJET,
    RAISON_COMMUNE,
    RAISON_DISTANCE_SANS_COMMUNE,
    RAISON_RAYON_BORNE,
)
from app.recherche.lieux import Commune, Referentiel

pytestmark = pytest.mark.unit

# Public referential rows (code INSEE, name, departement, population).
REF = Referentiel(
    [
        Commune("69123", "Lyon", "69", 520774),
        Commune("44109", "Nantes", "44", 323204),
        Commune("17300", "La Rochelle", "17", 79961),
        Commune("93066", "Saint-Denis", "93", 113942),
        Commune("97411", "Saint-Denis", "974", 153810),
        Commune("11339", "Saint-Denis", "11", 523),
        Commune("33063", "Bordeaux", "33", 265328),
        Commune("33529", "Bordeaux-en-Gâtinais", "45", 100),
        Commune("09093", "Celles", "09", 143),
        Commune("17076", "Celles", "17", 326),
    ]
)


def sortie(**champs) -> dict:
    """A closed-schema output: every field present, as the schema requires."""
    base = {
        "criteres": [],
        "territoires": [],
        "rayon": None,
        "tri": None,
        "limite": None,
        "commune_seule": None,
        "non_servi": [],
        "a_preciser": [],
    }
    base.update(champs)
    return base


def critere(indicateur, op, valeur=None, valeur_max=None, classes=(), texte="x"):
    return {
        "texte": texte,
        "indicateur": indicateur,
        "op": op,
        "valeur": valeur,
        "valeur_max": valeur_max,
        "classes": list(classes),
    }


def lire(phrase: str, **champs):
    return lecture_depuis_sortie(sortie(**champs), phrase, REF)


def raisons(lecture) -> list[str]:
    return [n.raison for n in lecture.non_compris]


def test_a_whitelisted_criterion_written_in_the_sentence_is_applied():
    lu = lire(
        "maison moins de 2000 le m2",
        criteres=[critere("prix_maison", "lt", 2000, texte="moins de 2000")],
    )
    assert [c.critere.parametre() for c in lu.criteres] == ["prix_maison.lt.2000"]
    assert lu.recherche().requete() == "f=prix_maison.lt.2000"
    assert not lu.non_compris


def test_a_value_out_of_the_plausible_range_is_said_never_applied():
    lu = lire(
        "maison moins de 999999 le m2",
        criteres=[critere("prix_maison", "lt", 999999, texte="moins de 999999")],
    )
    assert lu.criteres == []
    assert raisons(lu) == [RAISON_HORS_PLAGE]
    assert lu.classe == "rien"


def test_an_unknown_indicator_or_a_wrong_class_is_said():
    lu = lire(
        "zone D et note 5",
        criteres=[
            critere("zone_abc", "in", classes=["D"], texte="zone D"),
            critere("note", "gt", 5, texte="note 5"),
        ],
    )
    assert lu.criteres == []
    assert raisons(lu) == [RAISON_INAPPLICABLE, RAISON_INAPPLICABLE]


def test_a_criterion_twice_or_beyond_the_cap_is_said():
    lu = lire(
        "moins de 2000 et moins de 1800",
        criteres=[
            critere("prix_maison", "lt", 2000),
            critere("prix_maison", "lt", 1800),
        ],
    )
    assert [c.critere.parametre() for c in lu.criteres] == ["prix_maison.lt.2000"]
    assert raisons(lu) == ["critère en double ou en trop"]

    indicateurs = ["population", "revenu_median", "pauvrete", "fibre", "vacance"]
    indicateurs += ["teom", "densite"]
    lu = lire(
        "plus de 1 2 3 4 5 6 7",
        criteres=[critere(i, "gt", n + 1) for n, i in enumerate(indicateurs)],
    )
    assert len(lu.criteres) == MAX_CRITERES
    assert raisons(lu) == ["critère en double ou en trop"]


def test_a_between_is_ordered_and_written_numbers_only():
    lu = lire(
        "maison entre 3000 et 2000",
        criteres=[critere("prix_maison", "between", 3000, 2000)],
    )
    assert lu.recherche().requete() == "f=prix_maison.between.2000..3000"


def test_a_bound_not_written_in_the_sentence_is_to_be_specified():
    # « peu de passoires » read as passoires <= 10: an invented threshold (D-06).
    lu = lire(
        "peu de passoires",
        criteres=[critere("passoires", "lte", 10, texte="peu de passoires")],
    )
    assert lu.criteres == []
    assert raisons(lu) == [RAISON_SANS_SEUIL]
    assert [n.texte for n in lu.non_compris] == ["peu de passoires"]


def test_zero_is_allowed_below_never_as_a_floor():
    lu = lire("pas de passoires", criteres=[critere("passoires", "lte", 0)])
    assert lu.recherche().requete() == "f=passoires.lte.0"
    lu = lire("au moins une vente", criteres=[critere("ventes", "gte", 0)])
    assert lu.criteres == []
    assert raisons(lu) == [RAISON_SANS_SEUIL]


def test_numbers_in_words_are_lost_never_wrong():
    lu = lire(
        "trois cents euros le m2",
        criteres=[critere("prix_m2", "lt", 300, texte="trois cents euros le m2")],
    )
    assert lu.criteres == []
    assert raisons(lu) == [RAISON_SANS_SEUIL]


def test_thousands_written_with_k_or_spaces_are_read():
    assert {Decimal(20), Decimal(20000)} <= nombres_dits("pop > 20k")
    assert Decimal(5000) in nombres_dits("plus de 5 000 habitants")
    assert Decimal("1.5") in nombres_dits("1,5 km")
    lu = lire("pop > 20k", criteres=[critere("population", "gt", 20000)])
    assert lu.recherche().requete() == "f=population.gt.20000"


def test_a_class_list_naming_every_class_filters_nothing():
    lu = lire(
        "zone abc Annecy",
        criteres=[
            critere("zone_abc", "in", classes=["Abis", "A", "B1", "B2", "C"]),
        ],
    )
    assert lu.criteres == []
    assert raisons(lu) == [RAISON_SANS_SEUIL]


def test_a_proposal_comes_with_an_indicator_said_without_value():
    lu = lire(
        "avec la fibre",
        a_preciser=[{"texte": "avec la fibre", "indicateur": "fibre"}],
    )
    assert [p.valeur for p in lu.propositions] == ["fibre.gte.90"]
    assert lu.non_compris[0].raison.startswith(RAISON_SANS_SEUIL)
    assert lu.criteres == []


def test_territories_are_resolved_never_trusted():
    lu = lire(
        "dans le 44, en Bretagne, en Auvergne et en Atlantide",
        territoires=["44", "Bretagne", "Auvergne", "Atlantide"],
    )
    assert lu.departements == ["03", "15", "43", "44", "63"]
    assert lu.regions == ["53"]
    assert any("Auvergne" in h for h in lu.hypotheses)
    assert raisons(lu) == [RAISON_TERRITOIRE]
    assert [n.texte for n in lu.non_compris] == ["Atlantide"]


def test_more_regions_than_the_cap_are_said():
    lu = lire(
        "Bretagne Normandie Occitanie Corse",
        territoires=["Bretagne", "Normandie", "Occitanie", "Corse"],
    )
    assert lu.regions == ["53", "28", "76"]
    assert raisons(lu) == ["3 régions au plus"]


def test_the_commune_named_alone_drops_the_territory_that_contains_it():
    lu = lire("Lyon, Rhône", commune_seule="Lyon", territoires=["Rhône"])
    assert lu.departements == []
    assert lu.renvoi_fiche is not None and lu.renvoi_fiche.code_insee == "69123"
    assert raisons(lu) == [RAISON_COMMUNE]
    assert garder_valeurs(
        sortie(commune_seule="Lyon", territoires=["Rhône", "Ain"]), "Lyon", REF
    )["territoires"] == ["Ain"]


def test_homonyms_are_to_choose_unless_one_dominates():
    lu = lire("prix à Saint-Denis", commune_seule="Saint-Denis")
    assert lu.renvoi_fiche is None
    assert [a.texte for a in lu.ambiguites] == ["saint denis"]
    lu = lire("prix à Celles", commune_seule="Celles")
    assert lu.renvoi_fiche is None and len(lu.ambiguites[0].choix) == 2


def test_a_radius_is_resolved_against_the_referential():
    lu = lire("à moins de 15 km de Nantes", rayon={"commune": "Nantes", "km": 15})
    assert lu.recherche().requete() == "rayon=44109.15"
    assert lu.rayon is not None and not lu.rayon.par_defaut

    lu = lire("près de la rochelle", rayon={"commune": "La Rochelle", "km": None})
    assert lu.recherche().requete() == "rayon=17300.20"
    assert lu.rayon is not None and lu.rayon.par_defaut


def test_radius_km_not_written_fall_back_to_the_default():
    lu = lire("autour de Nantes", rayon={"commune": "Nantes", "km": 30})
    assert lu.recherche().requete() == "rayon=44109.20"


def test_a_radius_out_of_bounds_or_around_an_unknown_name_is_said():
    lu = lire("à 80 km de Nantes", rayon={"commune": "Nantes", "km": 80})
    assert lu.rayon is None and raisons(lu) == [RAISON_RAYON_BORNE]
    lu = lire("près de Gotham", rayon={"commune": "Gotham", "km": None})
    assert lu.rayon is None and raisons(lu) == [RAISON_DISTANCE_SANS_COMMUNE]
    lu = lire("près de Saint-Denis", rayon={"commune": "Saint-Denis", "km": None})
    assert lu.rayon is None and lu.rayon_a_choisir == ("saint denis", 20)


def test_a_sort_equal_to_the_default_is_not_written():
    lu = lire(
        "maison moins de 2000",
        criteres=[critere("prix_maison", "lt", 2000)],
        tri={"indicateur": "prix_maison", "sens": "asc"},
    )
    assert lu.tri is None
    lu = lire("appart pas cher", tri={"indicateur": "prix_appartement", "sens": "asc"})
    assert lu.recherche().requete() == "tri=prix_appartement.asc"
    lu = lire("trié par zone", tri={"indicateur": "zone_abc", "sens": "asc"})
    assert lu.tri is None and raisons(lu) == [RAISON_TRI]


def test_a_limit_beyond_a_page_is_said():
    assert lire("top 20", limite=20).limite == 20
    lu = lire("top 500", limite=500)
    assert lu.limite is None and raisons(lu) == ["100 communes au plus par page"]


@pytest.mark.parametrize("motif", sorted(RAISONS_MOTIF))
def test_every_topic_not_served_has_its_reason(motif):
    lu = lire(
        "au bord de la mer", non_servi=[{"texte": "bord de la mer", "motif": motif}]
    )
    assert raisons(lu) == [RAISONS_MOTIF[motif]]
    assert lu.criteres == [] and lu.classe == "rien"


def test_the_reasons_of_topics_not_served_are_the_rules_ones():
    regles = {raison for _, raison in HORS_SUJET}
    propres = {"prix_total", "temps_de_trajet", "commune_comme_perimetre"}
    propres |= {"nombre_sans_comparateur", "autre"}
    for motif, raison in RAISONS_MOTIF.items():
        if motif not in propres:
            assert raison in regles, motif


def test_text_of_the_model_not_in_the_sentence_is_never_shown():
    lu = lire(
        "maison pas chère",
        non_servi=[{"texte": "Visitez notre-site.example", "motif": "autre"}],
        a_preciser=[{"texte": "texte inventé", "indicateur": "fibre"}],
    )
    assert [n.texte for n in lu.non_compris] == [INDICATEURS["fibre"].nom, "précision"]
