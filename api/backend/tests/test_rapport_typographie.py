"""French spacing of the sentences the report serves (todo « espaces textes
servis », D-37): the rule of ``frontend/src/lib/utils/typographie.ts``,
applied once by the report schema, so that a client other than the site
reads « adresse : » and « 21 m » with their no-break spaces."""

import re

import pytest

from app.rapport.schemas import Theme
from app.rapport.themes import urbanisme
from app.rapport.typographie import typographie_fr
from tests.test_rapport_themes import _contexte, _gpu

NBSP = "\u00a0"
NNBSP = "\u202f"


def test_a_real_served_sentence_gets_its_no_break_spaces():
    assert typographie_fr("Altitude du sol au point de l'adresse : 21 m.") == (
        f"Altitude du sol au point de l'adresse{NBSP}: 21{NBSP}m."
    )


def test_narrow_space_before_semicolon_bang_question_and_inside_quotes():
    assert typographie_fr("Zone A ; zone B ! Pourquoi ? Voir « PPRI ».") == (
        f"Zone A{NNBSP}; zone B{NNBSP}! Pourquoi{NNBSP}? Voir «{NNBSP}PPRI{NNBSP}»."
    )


def test_no_break_space_between_a_number_and_its_unit():
    assert typographie_fr(
        "À 500 m, 1,2 km, 54 m², 120 € et 3 % ; 12 mois, 2 ventes, 4 diagnostics."
    ) == (
        f"À 500{NBSP}m, 1,2{NBSP}km, 54{NBSP}m², 120{NBSP}€ et 3{NBSP}%{NNBSP}; "
        f"12{NBSP}mois, 2{NBSP}ventes, 4{NBSP}diagnostics."
    )
    # A word that starts like a unit is not a unit.
    assert typographie_fr("5 maisons et 2 mairies") == "5 maisons et 2 mairies"


@pytest.mark.parametrize(
    "texte",
    [
        "44000",
        "44109_zz04_00004",
        "https://www.georisques.gouv.fr/?q=a:b",
        "12:30",
        "1965",
        "Nantes:Est",
    ],
)
def test_codes_urls_times_and_bare_numbers_stay_as_they_are(texte):
    assert typographie_fr(texte) == texte


def test_idempotent_and_length_kept():
    correcte = f"Zone{NBSP}: 21{NBSP}m{NNBSP}; «{NNBSP}x{NNBSP}»{NNBSP}?"
    assert typographie_fr(correcte) == correcte
    brute = "Altitude : 21 m ; « PPRI » ? 3 % !"
    assert typographie_fr(typographie_fr(brute)) == typographie_fr(brute)
    # Only an existing space is replaced: VERDICT_MAX still holds.
    assert len(typographie_fr(brute)) == len(brute)


_ESPACE_ORDINAIRE = re.compile(r" [:;!?»]|« |\d (m|km|m²|€|%)(?!\w)")


async def test_a_theme_serves_its_verdict_with_french_spacing():
    theme = await urbanisme.lire(_contexte(amonts={"urbanisme": _gpu(["UA"], [])}))
    assert theme.verdict == "Zone UA au point de l'adresse, sans prescription."
    panne = await urbanisme.lire(
        _contexte(amonts={"urbanisme": _gpu(["UA"], ["Élément de patrimoine"])})
    )
    assert panne.verdict == (
        f"Zone UA au point de l'adresse{NNBSP}; 1 prescription à vérifier."
    )
    assert not _ESPACE_ORDINAIRE.search(panne.verdict)


def test_the_schema_applies_the_rule_to_every_served_sentence():
    theme = Theme.model_validate(
        {
            "id": "altitude",
            "section": "vivre",
            "titre": "Altitude ? test",
            "etat": "ok",
            "ton": "neutre",
            "granularite": {"niveau": "adresse"},
            "verdict": "Altitude du sol au point de l'adresse : 21 m.",
            "accroche": "21 m",
            "rattachement": {
                "entite": "point",
                "confiance": "probable",
                "alerte": "Lien probable : à vérifier.",
            },
            "sources": [
                {
                    "cle": "s",
                    "nom": "n",
                    "producteur": "p",
                    "url": "https://a.example/?q=a:b",
                    "licence": "l",
                    "mode": "direct",
                }
            ],
        }
    )
    assert theme.verdict == f"Altitude du sol au point de l'adresse{NBSP}: 21{NBSP}m."
    assert theme.titre == f"Altitude{NNBSP}? test"
    assert theme.accroche == f"21{NBSP}m"
    assert theme.rattachement.alerte == f"Lien probable{NBSP}: à vérifier."
    # Not a sentence: an URL, an identifier, a code stay untouched.
    assert theme.sources[0].url == "https://a.example/?q=a:b"


def test_a_sentence_set_by_model_copy_is_served_with_french_spacing():
    # `aligner` and `parcelle_rnb` rewrite served sentences with
    # `model_copy(update=...)`, which pydantic does not validate: the rule
    # must also hold where the report is serialized (JSON of the route).
    theme = Theme.model_validate(
        {
            "id": "parcelle",
            "section": "batiment",
            "titre": "Parcelle",
            "etat": "ok",
            "ton": "neutre",
            "granularite": {"niveau": "adresse"},
            "verdict": "Parcelle.",
            "rattachement": {"entite": "point", "confiance": "probable"},
            "sources": [
                {
                    "cle": "s",
                    "nom": "n",
                    "producteur": "p",
                    "url": "u",
                    "licence": "l",
                    "mode": "direct",
                }
            ],
        }
    )
    lien = theme.rattachement.model_copy(update={"alerte": "Lien probable : à voir."})
    copie = theme.model_copy(
        update={
            "verdict": "Point hors parcelle : parcelle de 512 m², à 2 m.",
            "accroche": "À 2 m",
            "rattachement": lien,
        }
    )
    servi = copie.model_dump(mode="json")
    assert servi["verdict"] == (
        f"Point hors parcelle{NBSP}: parcelle de 512{NBSP}m², à 2{NBSP}m."
    )
    assert servi["accroche"] == f"À 2{NBSP}m"
    assert servi["rattachement"]["alerte"] == f"Lien probable{NBSP}: à voir."
