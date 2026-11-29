"""04.14-01: the search by criteria against PostGIS.

The view is the one ``alembic upgrade head`` installs, filled with synthetic
communes and sales, the scope written by the production path. Each listed
commune must carry the value its fiche serves (``/v1/commune``, same
application, same base); a commune without a value is never listed and is
counted under the state its fiche would show; the counts always add up.

Communes (house sales at one price per m², 100 m² each):

- 44001 Alpha: 6 sales at 1 500 €/m², zone B1;
- 44002 Beta: 6 sales at 2 500 €/m², zone A;
- 44003 Gamma: 3 sales -> median not published (insufficient_sample);
- 44004 Delta: no sale -> no DVF row (not_reported);
- 44005 Epsilon: 6 sales at 3 000 €/m²;
- 44999: synthesis row without a ``geo_communes`` row (merged commune),
  6 sales at 1 000 €/m² -> never listed, would lead an ascending sort;
- 57001 Zeta: 6 sales at 1 000 €/m², DVF out of coverage in Moselle;
- 75056 Paris and 75101 (an arrondissement, not in ``geo_communes``, 6
  sales at 900 €/m², summed into Paris by the view): only Paris is listed;
- 85001 Eta: 6 sales at 1 800 €/m².
"""

from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import psycopg
import pytest
from alembic import command
from alembic.config import Config
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.common.exceptions import register_exception_handlers
from app.commune.dependencies import COMMUNE_INTERMEDIATES
from app.commune.router import router as commune_router
from app.config import settings
from app.database import get_db
from app.recherche.router import router as recherche_router
from tests.integration.instance_scope_fixture import HOSTABLE_KEYS, install_scope_at

pytestmark = pytest.mark.destructive

BACKEND = Path(__file__).resolve().parents[2]

# (code, nom, departement, population, house sales, price per m²)
COMMUNES = (
    ("44001", "Alpha", "44", 6000, 6, 1500),
    ("44002", "Beta", "44", 12000, 6, 2500),
    ("44003", "Gamma", "44", 3000, 3, 1200),
    ("44004", "Delta", "44", 800, 0, None),
    ("44005", "Epsilon", "44", 9000, 6, 3000),
    ("57001", "Zeta", "57", 5000, 6, 1000),
    ("75056", "Paris", "75", 2100000, 0, None),
    ("85001", "Eta", "85", 4000, 6, 1800),
)
# Synthesis rows the referential does not list: never served by the search.
HORS_REFERENTIEL = (("44999", "44", 700, 6, 1000), ("75101", "75", 16000, 6, 900))
ZONES = (("44001", "B1"), ("44002", "A"))


def _sales(conn, code: str, count: int, price: int | None) -> None:
    for index in range(count):
        conn.execute(
            """INSERT INTO mutations_grain (
                code_departement, id_mutation, date_mutation, classe_mutation,
                nb_lignes, nb_dispositions, nb_communes, nb_parcelles,
                mono_local, est_vente, valeur_fonciere, surface_bati_totale,
                code_commune)
            VALUES (%s, %s, '2025-06-01', 'residentiel_maison',
                1, 1, 1, 1, true, true, %s, 100, %s)""",
            (code[:2], f"{code}-{index}", price * 100, code),
        )


@pytest.fixture(scope="module")
def base(isolated_pg_dsn):
    with pytest.MonkeyPatch.context() as context:
        context.setenv("DATABASE_URL", isolated_pg_dsn)
        context.setattr(settings, "database_url", isolated_pg_dsn)
        cfg = Config()
        cfg.set_main_option("script_location", str(BACKEND / "migrations"))
        cfg.set_main_option("sqlalchemy.url", isolated_pg_dsn)
        command.upgrade(cfg, "head")
    with psycopg.connect(isolated_pg_dsn) as conn:
        for code, nom, dep, population, count, price in COMMUNES:
            conn.execute(
                "INSERT INTO geo_communes (code, nom, departement_code, "
                "population, geometry) VALUES (%s, %s, %s, %s, "
                "ST_Multi(ST_Buffer(ST_SetSRID(ST_MakePoint(0, 45), 4326), 0.01)))",
                (code, nom, dep, population),
            )
            conn.execute(
                "INSERT INTO demographie (code_insee, nom_commune, "
                "code_departement, annee, population) VALUES (%s, %s, %s, 2022, %s)",
                (code, nom, dep, population),
            )
            _sales(conn, code, count, price)
        for code, dep, population, count, price in HORS_REFERENTIEL:
            conn.execute(
                "INSERT INTO demographie (code_insee, nom_commune, "
                "code_departement, annee, population) "
                "VALUES (%s, 'Hors', %s, 2022, %s)",
                (code, dep, population),
            )
            _sales(conn, code, count, price)
        for code, zone in ZONES:
            conn.execute(
                "INSERT INTO zonage_abc (code_insee, code_departement, zone) "
                "VALUES (%s, '44', %s)",
                (code, zone),
            )
    install_scope_at(isolated_pg_dsn, sorted(HOSTABLE_KEYS), ("44", "57", "75", "85"))
    with psycopg.connect(isolated_pg_dsn, autocommit=True) as conn:
        for view in COMMUNE_INTERMEDIATES.values():
            conn.execute(f"REFRESH MATERIALIZED VIEW {view}")
        conn.execute("REFRESH MATERIALIZED VIEW v_commune_synthese")
    return isolated_pg_dsn


@pytest.fixture
async def client(base) -> AsyncIterator[httpx.AsyncClient]:
    engine = create_async_engine(base.replace("postgresql://", "postgresql+asyncpg://"))
    sessions = async_sessionmaker(engine, expire_on_commit=False)

    async def db():
        async with sessions() as session:
            yield session

    application = FastAPI()
    register_exception_handlers(application)
    application.include_router(recherche_router)
    application.include_router(commune_router)
    application.dependency_overrides[get_db] = db
    transport = httpx.ASGITransport(app=application)
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://t") as c:
            yield c
    finally:
        await engine.dispose()


async def _recherche(client: httpx.AsyncClient, query: str) -> dict:
    response = await client.get(f"/v1/communes/recherche?{query}")
    assert response.status_code == 200, response.text
    return response.json()["donnees"]


def _codes(donnees: dict) -> list[str]:
    return [row["code_insee"] for row in donnees["resultats"]]


def _additionne(donnees: dict) -> None:
    assert (
        donnees["total"] + donnees["exclues"]["total"] + donnees["ecartees"]
        == donnees["perimetre"]["communes"]
    )


async def test_a_commune_under_the_sample_threshold_is_excluded_and_counted(client):
    donnees = await _recherche(client, "f=prix_maison.lt.2000&dep=44")

    assert _codes(donnees) == ["44001"]
    assert donnees["total"] == 1
    assert donnees["exclues"]["par_critere"]["prix_maison"] == {
        "insufficient_sample": 1,
        "not_reported": 1,
    }
    assert donnees["exclues"]["total"] == 2
    assert donnees["ecartees"] == 2
    assert donnees["perimetre"]["communes"] == 5
    (critere,) = donnees["criteres"]
    assert critere["plage"] == {"min": 1500.0, "max": 3000.0}
    assert donnees["fenetre_mediane_dvf"] is not None
    _additionne(donnees)


async def test_an_ascending_sort_never_starts_with_a_commune_without_value(client):
    donnees = await _recherche(client, "tri=prix_maison.asc&dep=44&dep=57")

    # 44999 (1 000 €/m², no referential row) and 57001 (1 000 €/m², out of
    # coverage) would lead the list if either leaked in.
    assert _codes(donnees) == ["44001", "44002", "44005"]
    assert donnees["exclues"]["par_critere"]["prix_maison"] == {
        "insufficient_sample": 1,
        "not_reported": 1,
        "out_of_coverage": 1,
    }
    assert donnees["exclues"]["hors_couverture"] == [
        {
            "indicateur": "prix_maison",
            "motif": "source_sans_couverture",
            "departements": ["57"],
            "communes": 1,
        }
    ]
    assert donnees["perimetre"]["communes"] == 6
    _additionne(donnees)


async def test_moselle_is_out_of_coverage_for_prices_never_an_empty_answer(client):
    donnees = await _recherche(client, "f=prix_maison.lt.2000&dep=57")

    assert donnees["resultats"] == []
    assert donnees["total"] == 0
    assert donnees["exclues"]["par_critere"]["prix_maison"] == {"out_of_coverage": 1}
    assert donnees["exclues"]["hors_couverture"][0]["motif"] == (
        "source_sans_couverture"
    )
    # Its other values stay searchable.
    population = await _recherche(client, "f=population.gt.1000&dep=57")
    assert _codes(population) == ["57001"]


async def test_arrondissements_and_rows_outside_the_referential_are_never_listed(
    client,
):
    paris = await _recherche(client, "dep=75")
    tout = await _recherche(client, "par_page=100")

    assert _codes(paris) == ["75056"]
    assert paris["perimetre"]["communes"] == 1
    assert "75101" not in _codes(tout)
    assert "44999" not in _codes(tout)
    assert tout["perimetre"]["communes"] == len(COMMUNES)


async def test_every_listed_value_is_the_value_of_the_fiche(client):
    donnees = await _recherche(
        client, "f=prix_maison.lt.10000&f=population.gt.100&par_page=100"
    )

    assert sorted(_codes(donnees)) == ["44001", "44002", "44005", "75056", "85001"]
    for row in donnees["resultats"]:
        response = await client.get(
            "/v1/commune", params={"code_insee": row["code_insee"]}
        )
        assert response.status_code == 200, response.text
        fiche = response.json()["donnees"][0]
        prix = row["valeurs"]["prix_maison"]
        assert prix["valeur"] == fiche["prix_m2_median_maison"]
        assert prix["effectif"] == fiche["nb_mutations_12m_maison"]
        assert row["valeurs"]["population"]["valeur"] == fiche["population"]
        assert row["population"] == fiche["population"]


@pytest.mark.parametrize(
    "query",
    [
        "f=prix_maison.lt.2000",
        "f=prix_maison.between.1000..2600&f=population.gte.5000",
        "f=zone_abc.in.Abis,A&f=prix_maison.lt.5000",
        "f=prix_appartement.lt.5000&f=prix_maison.lt.5000",
    ],
)
async def test_listed_excluded_and_set_aside_add_up_to_the_scope(client, query):
    donnees = await _recherche(client, query)

    _additionne(donnees)
    for compte in donnees["exclues"]["par_critere"].values():
        assert sum(compte.values()) <= donnees["exclues"]["total"]


async def test_an_absence_on_two_criteria_counts_in_each_and_once_in_total(client):
    donnees = await _recherche(
        client, "f=prix_appartement.lt.5000&f=prix_maison.lt.5000&dep=44"
    )

    # No apartment sale anywhere: five communes, all without an apartment
    # median; 44003 and 44004 lack the house one too.
    assert donnees["exclues"]["total"] == 5
    assert sum(donnees["exclues"]["par_critere"]["prix_appartement"].values()) == 5
    assert sum(donnees["exclues"]["par_critere"]["prix_maison"].values()) == 2


async def test_a_class_criterion_reads_the_closed_vocabulary(client):
    donnees = await _recherche(client, "f=zone_abc.in.Abis,A&dep=44")

    assert _codes(donnees) == ["44002"]
    assert donnees["exclues"]["par_critere"]["zone_abc"] == {"not_reported": 3}
    assert donnees["criteres"][0]["libelle"] == "Zone ABC : A bis ou A"


async def test_pages_follow_a_stable_order(client):
    premiere = await _recherche(client, "dep=44&par_page=2")
    seconde = await _recherche(client, "dep=44&par_page=2&page=2")

    assert _codes(premiere) == ["44002", "44005"]
    assert premiere["has_next"] is True
    assert _codes(seconde) == ["44001", "44003"]
    assert premiere["tri"] == {
        "indicateur": "population",
        "sens": "desc",
        "par_defaut": True,
        "libelle": "Trié par population, ordre décroissant",
    }


async def test_an_outage_is_a_503_with_retry_after_never_an_empty_list(base, client):
    with psycopg.connect(base, autocommit=True) as conn:
        conn.execute(
            "ALTER MATERIALIZED VIEW v_commune_synthese RENAME TO v_commune_synthese_x"
        )
    try:
        response = await client.get("/v1/communes/recherche?f=prix_maison.lt.2000")
    finally:
        with psycopg.connect(base, autocommit=True) as conn:
            conn.execute(
                "ALTER MATERIALIZED VIEW v_commune_synthese_x "
                "RENAME TO v_commune_synthese"
            )

    assert response.status_code == 503, response.text
    assert response.headers["retry-after"] == "30"
    assert "total" not in response.text
