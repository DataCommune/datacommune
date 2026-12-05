"""A3: a theme read through the parcel of the RNB building, without database.

The PostGIS contract (``tests/integration/test_rapport_contract.py``) proves
the read and the bound; these cases pin the wording limits and the chain.
"""

import pytest

from app.adresse.relations import (
    BatimentsParcelle,
    ParcelleDuBatimentRnb,
    raison_rnb,
)
from app.adresse.schemas import RelationParcelle
from app.rapport import parcelle_rnb
from app.rapport.alignement import aligner, phrase_rattachement
from app.rapport.libelles import a_distance
from app.rapport.schemas import VERDICT_MAX, Rattachement, Theme

SOURCE = {
    "cle": "cadastre",
    "nom": "Cadastre",
    "producteur": "DGFiP",
    "url": "https://cadastre.data.gouv.fr",
    "licence": "Licence Ouverte",
    "millesime": None,
    "mode": "import",
}


def _rnb(distance_m=0.6, raison="point_hors_parcelle", du_point=None):
    return ParcelleDuBatimentRnb(
        id_parcelle="85138000AD0130",
        id_rnb="FATWEFSS3VHT",
        distance_m=distance_m,
        raison=raison,
        parcelle_du_point=du_point,
    )


def _theme(id_="parcelle", etat="ok", details=None, lien=None) -> Theme:
    return Theme.model_validate(
        {
            "id": id_,
            "section": "marche",
            "titre": "Parcelle",
            "etat": etat,
            "ton": "neutre" if etat in ("ok", "zero") else "info",
            "granularite": {"niveau": "parcelle", "rayon_m": None},
            "verdict": "Verdict.",
            "sources": [SOURCE],
            "details": details or {},
            "rattachement": lien
            or Rattachement(
                entite="parcelle_du_point", cle="85138000AD0130", confiance="sure"
            ),
        }
    )


@pytest.mark.parametrize(
    ("metres", "attendu"),
    [(0.0, "à moins d'un mètre"), (0.96, "à moins d'un mètre"), (1.0, "à 1 m"),
     (2.5, "à 3 m"), (14.9, "à 15 m")],
)  # fmt: skip
def test_the_distance_is_said_half_up_never_zero(metres, attendu):
    assert a_distance(metres) == attendu


def test_only_no_parcel_or_an_empty_one_asks_the_rnb():
    hors = RelationParcelle(etat="point_hors_parcelle", motif="point_hors_parcelle")
    unique = RelationParcelle(etat="unique", id_parcelle="X", nombre_candidats=1)
    ambigue = RelationParcelle(etat="ambigue", nombre_candidats=2)
    vide = BatimentsParcelle(total=0, hors_annexe=0)
    batie = BatimentsParcelle(total=1, hors_annexe=1)
    assert raison_rnb(hors, None) == "point_hors_parcelle"
    assert raison_rnb(unique, vide) == "parcelle_sans_batiment"
    assert raison_rnb(unique, batie) is None
    # An unknown count is never read as an empty parcel.
    assert raison_rnb(unique, None) is None
    assert raison_rnb(ambigue, vide) is None
    assert raison_rnb(RelationParcelle(etat="indisponible"), None) is None


def test_a_huge_parcel_keeps_the_verdict_within_its_bound():
    lu = parcelle_rnb.appliquer(
        _theme(details={"contenance_m2": 123_456_789}),
        _rnb(raison="parcelle_sans_batiment", du_point="85138000AD0129"),
    )
    assert len(lu.verdict) <= VERDICT_MAX
    assert lu.verdict.startswith("Point sur une parcelle sans bâtiment : ")
    assert lu.verdict.endswith("est sur une autre parcelle, à moins d'un mètre.")


def test_the_weakest_link_of_the_chain_is_the_confidence():
    batiment = _theme(
        id_="batiment",
        lien=Rattachement(
            entite="batiment_du_point",
            confiance="incertaine",
            motif="aucun_batiment_au_point",
        ),
    )
    lien = aligner(parcelle_rnb.appliquer(batiment, _rnb())).rattachement
    assert lien is not None
    assert lien.confiance == "incertaine"
    assert lien.motif == "aucun_batiment_au_point"
    assert [(m.lien, m.confiance) for m in lien.maillons] == [
        ("batiment_rnb_de_l_adresse", "probable"),
        ("parcelle_du_batiment_rnb", "probable"),
        ("batiment_du_point", "incertaine"),
    ]


@pytest.mark.parametrize("etat", ["panne", "hors_couverture", "en_cours"])
def test_a_theme_that_read_nothing_is_left_as_it_is(etat):
    theme = _theme(etat=etat)
    assert parcelle_rnb.appliquer(theme, _rnb()) == theme
    # Without a retained RNB parcel, nothing changes either.
    assert parcelle_rnb.appliquer(_theme(), None) == _theme()


def test_the_head_says_the_distance_once_and_not_the_building_alert():
    parcelle = aligner(
        parcelle_rnb.appliquer(_theme(details={"contenance_m2": 1470}), _rnb())
    )
    batiment = aligner(
        parcelle_rnb.appliquer(
            _theme(
                id_="batiment",
                lien=Rattachement(
                    entite="batiment_du_point",
                    confiance="incertaine",
                    motif="aucun_batiment_au_point",
                ),
            ),
            _rnb(),
        )
    )
    assert parcelle.verdict == (
        "Point hors parcelle : le bâtiment que le RNB rattache à l'adresse est "
        "sur une parcelle de 1\u202f470 m², à moins d'un mètre."
    )
    phrase = phrase_rattachement([parcelle, batiment])
    assert phrase is not None
    assert phrase.endswith("adresse, à moins d'un mètre.")
    assert "parcelle AD 130 retenue" in phrase
    assert "Aucun bâtiment au point" not in phrase
