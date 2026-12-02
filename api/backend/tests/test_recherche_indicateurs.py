"""The catalogue of the criteria served to the panel (plan 04.14-10).

The page writes nothing about the criteria in the browser: themes, short
labels, units, operators, classes, plausible ranges and benchmarks come from
``GET /v1/communes/recherche/indicateurs``. The catalogue is the whitelist,
no key forgotten or added; a benchmark is absent, never a zero.
"""

from collections import Counter
from itertools import groupby

import pytest
from fastapi import HTTPException
from pydantic import SecretStr

from app.common.semantic_contract import get_field
from app.config import settings
from app.database import get_db
from app.main import app
from app.recherche import router as recherche_router
from app.recherche.criteres import INDICATEURS, ORDRE_CATALOGUE
from app.recherche.repere import Repere, construire_sql, lire_reperes

pytestmark = pytest.mark.unit

THEMES = [
    ("Prix d'achat", 4),
    ("Loyers", 3),
    ("Énergie et logement", 5),
    ("Habitants", 4),
    ("Impôts locaux", 3),
]


def test_the_catalogue_is_the_whitelist():
    assert len(ORDRE_CATALOGUE) == len(set(ORDRE_CATALOGUE)) == 19
    assert set(ORDRE_CATALOGUE) == set(INDICATEURS)


def test_every_indicator_has_a_theme_and_a_short_label():
    sans = [c for c, i in INDICATEURS.items() if not (i.theme and i.libelle_court)]
    assert sans == []


def test_themes_follow_one_another_in_a_fixed_order():
    themes = [INDICATEURS[cle].theme for cle in ORDRE_CATALOGUE]
    assert [(t, len(list(g))) for t, g in groupby(themes)] == THEMES


def test_a_benchmark_is_absent_where_nothing_is_served_never_zero():
    heberges = {cle: ["44"] for cle in INDICATEURS}
    heberges["fibre"] = []
    index = {cle: i for i, cle in enumerate(INDICATEURS)}
    brut = {
        "communes": 200,
        f"n{index['prix_maison']}": 150,
        f"m{index['prix_maison']}": 1838.333,
        f"n{index['zone_abc']}": 200,
        f"n{index['fibre']}": 0,
        f"n{index['vacance']}": 0,
        f"m{index['vacance']}": None,
    }
    lus = lire_reperes(brut, heberges)
    assert lus["prix_maison"] == Repere(1838.33, 150, 200)
    assert lus["zone_abc"] == Repere(None, 200, 200)
    assert lus["fibre"] is None  # hosted nowhere
    assert lus["vacance"] is None  # served by no commune
    assert lus["population"] is None


def test_the_benchmark_masks_a_source_where_it_is_not_hosted():
    select, params = construire_sql({"prix_maison": ["44"], "fibre": []})
    i = list(INDICATEURS).index("prix_maison")
    assert params[f"h{i}"] == ["44"]
    assert params[f"h{list(INDICATEURS).index('fibre')}"] == []
    assert "CASE WHEN" in select and "= ANY(:h" in select
    assert "percentile_cont(0.5)" in select
    zone = list(INDICATEURS).index("zone_abc")
    assert f"'m{zone}'" not in select  # a class has no median


@pytest.fixture
def route_sans_base(monkeypatch):
    async def session():
        yield object()

    app.dependency_overrides[get_db] = session
    yield monkeypatch
    app.dependency_overrides.pop(get_db, None)


async def test_the_route_serves_the_catalogue_in_order(client, route_sans_base):
    async def faux_reperes(db, servis, heberges, sources):
        assert servis and sources
        return {"prix_maison": Repere(1838.0, 20000, 34900)}

    route_sans_base.setattr(recherche_router, "reperes", faux_reperes)
    reponse = await client.get("/v1/communes/recherche/indicateurs")

    assert reponse.status_code == 200, reponse.text
    corps = reponse.json()
    donnees = corps["donnees"]
    assert [i["cle"] for i in donnees["indicateurs"]] == list(ORDRE_CATALOGUE)
    assert donnees["lecture_par_modele"] is False
    assert donnees["reperes_disponibles"] is True
    par_cle = {i["cle"]: i for i in donnees["indicateurs"]}
    maison = par_cle["prix_maison"]
    assert maison["theme"] == "Prix d'achat" and maison["libelle_court"] == "Maisons"
    assert maison["unite"] == "€/m²"
    assert maison["operateurs"] == ["lt", "lte", "gt", "gte", "between"]
    assert maison["source_nom"].startswith("Demandes de valeurs foncières")
    contrat = get_field("dvf.prix_m2_median_maison")
    assert maison["plage"] == {"min": contrat.range_min, "max": contrat.range_max}
    assert maison["repere"] == {
        "mediane": 1838.0,
        "communes_servies": 20000,
        "communes": 34900,
    }
    assert par_cle["zone_abc"]["classes"] == ["Abis", "A", "B1", "B2", "C"]
    assert par_cle["zone_abc"]["operateurs"] == ["in"]
    assert par_cle["zone_abc"]["plage"] is None
    assert par_cle["fibre"]["repere"] is None
    assert Counter(i["theme"] for i in donnees["indicateurs"]) == dict(THEMES)
    assert isinstance(corps["meta"]["source"], list) and corps["meta"]["source"]


async def test_an_outage_of_the_synthesis_keeps_the_catalogue(client, route_sans_base):
    async def en_panne(*args):
        raise HTTPException(503, "Synthèse communale temporairement indisponible.")

    route_sans_base.setattr(recherche_router, "reperes", en_panne)
    reponse = await client.get("/v1/communes/recherche/indicateurs")

    assert reponse.status_code == 200
    donnees = reponse.json()["donnees"]
    assert len(donnees["indicateurs"]) == 19
    assert donnees["reperes_disponibles"] is False
    assert all(i["repere"] is None for i in donnees["indicateurs"])


async def test_the_catalogue_says_when_a_model_may_read(client, route_sans_base):
    async def aucun(*args):
        return {}

    route_sans_base.setattr(recherche_router, "reperes", aucun)
    route_sans_base.setattr(settings, "recherche_modele_actif", True)
    route_sans_base.setattr(settings, "recherche_modele_cle", SecretStr("cle-zz-9"))
    reponse = await client.get("/v1/communes/recherche/indicateurs")
    assert reponse.json()["donnees"]["lecture_par_modele"] is True
    assert "cle-zz-9" not in reponse.text
