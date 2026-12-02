"""GET /v1/communes/recherche -- the whitelist and its refusals (plan 04.14-01).

Only keys of ``app.recherche.criteres.INDICATEURS``, operators of the closed
list and values in the plausible range of ``fiche-fields`` pass; anything else
is a 422 naming the parameter, before any read (no session is ever opened
here). The SQL is proven on PostGIS by
``tests/integration/test_recherche_postgis.py``.
"""

from decimal import Decimal

import pytest

from app.common.exceptions import ErreurApiError
from app.database import get_db
from app.main import app
from app.recherche.criteres import (
    ESPACE_FINE,
    ESPACE_INSECABLE,
    INDICATEURS,
    Critere,
    format_nombre,
    lire_critere,
    lire_recherche,
)

pytestmark = pytest.mark.unit

URL = "/v1/communes/recherche"


def _fr(texte: str) -> str:
    """*texte* with ``~`` as a narrow no-break space and ``^`` as a no-break one."""
    return texte.replace("~", ESPACE_FINE).replace("^", ESPACE_INSECABLE)


@pytest.fixture
def sans_base():
    """A session that fails the test if the route ever touches it."""

    async def interdit():
        pytest.fail("the route read the database before refusing its input")
        yield  # pragma: no cover

    app.dependency_overrides[get_db] = interdit
    yield
    app.dependency_overrides.pop(get_db, None)


@pytest.mark.parametrize(
    ("query", "parametre"),
    [
        ("f=nom_commune.lt.1", "f"),
        ("f=prix_maison.lt.1;DROP", "f"),
        ("f=prix_maison.lt.1%27%20OR%201=1", "f"),
        ("f=population.gt.-1", "f"),
        ("f=prix_maison.lt.50001", "f"),
        ("f=prix_maison.eq.2000", "f"),
        ("f=prix_maison.lt.1e3", "f"),
        ("f=prix_maison.lt.NaN", "f"),
        ("f=prix_maison.between.3000..2000", "f"),
        ("f=zone_abc.lt.2", "f"),
        ("f=zone_abc.in.A,Z", "f"),
        ("f=prix_maison.in.A", "f"),
        ("f=prix_maison.lt.2000&f=prix_maison.lte.1800", "f"),
        ("f=prix_maison.lt.2000&f=prix_maison.between.1000..1500", "f"),
        ("&".join(f"f={k}.gt.1" for k in list(INDICATEURS)[:7]), "f"),
        ("dep=999", "dep"),
        ("dep=975", "dep"),
        ("&".join(f"dep={d:02d}" for d in range(1, 14)), "dep"),
        ("region=99", "region"),
        ("tri=zone_abc.asc", "tri"),
        ("tri=prix_maison.up", "tri"),
        ("tri=nom.asc", "tri"),
        ("page=0", "page"),
        ("par_page=101", "par_page"),
        ("par_page=abc", "par_page"),
        ("arrondissements=true", "arrondissements"),
        ("q=maison", "q"),
    ],
)
async def test_every_input_outside_the_whitelist_is_a_422_naming_it(
    client, sans_base, query, parametre
):
    response = await client.get(f"{URL}?{query}")

    assert response.status_code == 422, response.text
    assert response.json()["detail"].startswith(f"{parametre} : ")


def test_a_whitelisted_criterion_is_read_and_normalised():
    critere = lire_critere("prix_maison.lt.2000")

    assert critere == Critere("prix_maison", "lt", valeur=Decimal("2000"))
    assert critere.parametre() == "prix_maison.lt.2000"
    assert critere.libelle() == _fr("Prix médian des maisons inférieur à 2~000^€/m²")


@pytest.mark.parametrize(
    ("texte", "parametre", "libelle"),
    [
        (
            "population.gt.5000",
            "population.gt.5000",
            "Population supérieure à 5~000^habitants",
        ),
        (
            "loyer_maison.lte.9.50",
            "loyer_maison.lte.9.5",
            "Loyer d'annonce des maisons de 9,5^€/m²/mois au plus",
        ),
        (
            "prix_maison.between.1500..2000",
            "prix_maison.between.1500..2000",
            "Prix médian des maisons entre 1~500 et 2~000^€/m²",
        ),
        ("zone_abc.in.A,Abis", "zone_abc.in.Abis,A", "Zone ABC : A bis ou A"),
        (
            "dpe_median.in.D,C,B,A",
            "dpe_median.in.A,B,C,D",
            "Classe DPE médiane : A, B, C ou D",
        ),
        (
            "annee_construction.gt.2000",
            "annee_construction.gt.2000",
            "Année de construction médiane des logements diagnostiqués "
            "supérieure à 2000",
        ),
        (
            "passoires.lte.0",
            "passoires.lte.0",
            "Part des DPE classés F ou G de 0^% au plus",
        ),
    ],
)
def test_criteria_have_one_canonical_form_and_one_label(texte, parametre, libelle):
    critere = lire_critere(texte)

    assert critere.parametre() == parametre
    assert critere.libelle() == _fr(libelle)


def test_the_default_sort_follows_the_first_numeric_criterion():
    sous = lire_recherche({"f": ["zone_abc.in.A", "prix_maison.lt.2000"]})
    sur = lire_recherche({"f": ["population.gte.5000"]})
    sans = lire_recherche({})

    assert (sous.tri.indicateur, sous.tri.sens, sous.tri.par_defaut) == (
        "prix_maison",
        "asc",
        True,
    )
    assert (sur.tri.indicateur, sur.tri.sens) == ("population", "desc")
    assert (sans.tri.indicateur, sans.tri.sens) == ("population", "desc")
    # A default sort is never written into the URL of the criteria.
    assert sous.requete() == "f=zone_abc.in.A&f=prix_maison.lt.2000"


def test_the_scope_joins_departements_and_regions_without_repetition():
    recherche = lire_recherche({"dep": ["2a", "44"], "region": ["52"]})

    assert recherche.departements == ("2A", "44")
    assert recherche.perimetre_demande() == ("2A", "44", "49", "53", "72", "85")
    assert recherche.indicateurs() == ("population",)


def test_the_sort_key_is_a_required_value_after_the_criteria():
    recherche = lire_recherche({"f": ["population.gt.5000"], "tri": ["prix_m2.asc"]})

    assert recherche.indicateurs() == ("population", "prix_m2")
    assert recherche.requete() == "f=population.gt.5000&tri=prix_m2.asc"


def test_french_numbers_use_a_narrow_space_and_a_decimal_comma():
    assert format_nombre(Decimal("1234567")) == _fr("1~234~567")
    assert format_nombre(Decimal("9.50")) == "9,5"
    assert format_nombre(2000, annee=True) == "2000"


def test_a_refusal_is_an_api_error_not_a_silent_drop():
    with pytest.raises(ErreurApiError) as refus:
        lire_recherche({"f": ["prix_maison.lt.2000"], "dep": ["44"], "x": ["1"]})

    assert refus.value.code == 422
    assert refus.value.detail.startswith("x : ")


@pytest.mark.parametrize(
    "query",
    [
        "rayon=33063.0",
        "rayon=33063.51",
        "rayon=33063.-5",
        "rayon=33063.2.5",
        "rayon=33063",
        "rayon=Bordeaux.20",
        "rayon=33063.20&rayon=44109.20",
    ],
)
async def test_a_radius_outside_its_bounds_is_a_422_before_any_read(
    client, sans_base, query
):
    response = await client.get(f"{URL}?{query}")

    assert response.status_code == 422, response.text
    assert response.json()["detail"].startswith("rayon : ")


def test_a_radius_is_part_of_the_canonical_query():
    for km in (1, 20, 50):
        recherche = lire_recherche(
            {"f": ["prix_maison.lt.2000"], "rayon": [f"2a004.{km}"], "dep": ["2A"]}
        )
        assert recherche.rayon is not None
        assert (recherche.rayon.code_insee, recherche.rayon.km) == ("2A004", km)
        assert recherche.requete() == f"f=prix_maison.lt.2000&dep=2A&rayon=2A004.{km}"
