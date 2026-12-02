"""04.11-02: the values of the national map on PostGIS (D-01 to D-10).

``v_carte_valeurs`` is a view of the commune chain (migrations 117, 118): one row per
code of the universe (commune, arrondissement, Paris, Lyon and Marseille whole,
departement), with the medians and counts of the five closed years and of the
twelve months, the share of F and G among the DPE of known class and its
count, and the coverage of each source. ``GET /v1/carte/nationale/generation``
points to the current generations; ``GET /v1/carte/nationale/valeurs/
{generation}/{periode}.json`` serves the file of one period, immutable for its
generation.

Fixture: the latest sale is a 30 June 2026, so the closed years are 2021 to
2025 and the twelve months start on 30 June 2025. Every code is synthetic in
its name; codes follow the referential they test (Moselle, Mayotte, the
arrondissements of Paris and Marseille).

Run via the wrapper script, never directly:
    pwsh -NoProfile -Command "& ./scripts/test-postgis.ps1 -Paths
        tests/integration/test_carte_nationale_contract.py; exit $LASTEXITCODE"
"""

from __future__ import annotations

import importlib.util
import json
import math
import re
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import httpx
import psycopg
import pytest
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.carte import contours as module_contours
from app.carte import nationale
from app.carte.router import carte_router
from app.common.exceptions import register_exception_handlers
from app.commune.matview_ddl import (
    carte_statements,
    commune_view_drift,
    recreate_commune_synthese,
)
from app.database import get_db
from app.rate_limit import _bucket_windows, _buckets
from tests.integration.instance_scope_fixture import install_scope_at
from tests.integration.test_adresse_ventes_contract import migrate

pytestmark = pytest.mark.destructive

BACKEND = Path(__file__).resolve().parents[2]
MAISON, APPARTEMENT = "residentiel_maison", "residentiel_appartement"
SQUARE = "ST_Multi(ST_SetSRID(ST_MakeEnvelope(-1.6, 47.2, -1.5, 47.3), 4326))"
POINTEUR = "/v1/carte/nationale/generation"
IMMUABLE = "public, max-age=31536000, immutable"

# The latest sale of the base: 2026 is not closed.
DERNIERE = date(2026, 6, 30)
TRACEUR = "44001"
# Price per m2 of the six flats of the tracer in 2023 (50 m2 each): 3250.
TRACEUR_PRIX = (3000, 3100, 3200, 3300, 3400, 3500)
TRACEUR_MEDIANE = 3250
TYPES = "44002"
PEU = "44003"
ZERO = "44004"
SANS_VALEUR = "44005"
ORPHELIN = "44999"
ORPHELIN_SANS_NOM = "44998"
MOSELLE = "57001"
MAYOTTE = "97601"
BOUCHES = "13001"
MARSEILLE_8 = "13208"

# Each departement its own square (west, south), 0.1 degree of side; the 44
# holds the square of every commune. Only the 44 lies in its tile of zoom 5.
DEPARTEMENTS = (
    ("13", "Département C", (5.3, 43.2)),
    ("44", "Département A", (-1.6, 47.2)),
    ("57", "Département M", (6.1, 49.0)),
    ("75", "Département P", (2.3, 48.8)),
    ("85", "Département B", (8.0, 47.0)),
    ("976", "Département Y", (45.1, -12.9)),
)
COMMUNES = (
    (TRACEUR, "Commune traceur", "44"),
    (TYPES, "Commune types", "44"),
    (PEU, "Commune peu", "44"),
    (ZERO, "Commune zéro", "44"),
    (SANS_VALEUR, "Commune sans ligne", "44"),
    (MOSELLE, "Commune livre foncier", "57"),
    (MAYOTTE, "Commune de Mayotte", "976"),
    (BOUCHES, "Commune ordinaire du 13", "13"),
    ("13055", "Ville C", "13"),
    ("75056", "Ville P", "75"),
)
ARRONDISSEMENTS = (
    (MARSEILLE_8, "Ville C 8e", "13", "13055"),
    ("75101", "Ville P 1er", "75", "75056"),
    ("75112", "Ville P 12e", "75", "75056"),
)
# Census rows: the published communes and arrondissements (no row for the
# contour without value, one for an orphan code of the sales).
DEMOGRAPHIE = (
    (TRACEUR, "Commune traceur"),
    (TYPES, "Commune types"),
    (PEU, "Commune peu"),
    (ZERO, "Commune zéro"),
    (ORPHELIN, "Commune fusionnée"),
    (MOSELLE, "Commune livre foncier"),
    (MAYOTTE, "Commune de Mayotte"),
    (BOUCHES, "Commune ordinaire du 13"),
    ("13055", "Ville C"),
    ("75056", "Ville P"),
    ("75101", "Ville P 1er"),
    ("75112", "Ville P 12e"),
)


def _vente(
    conn,
    ident: str,
    code: str,
    per_m2: int,
    jour: date,
    *,
    classe: str = APPARTEMENT,
    lignes: tuple[str, ...] = (),
    vefa: bool = False,
) -> None:
    """One mutation of the grain (50 m2), and its lines when it spans communes."""
    dept = code[:3] if code.startswith("97") else code[:2]
    conn.execute(
        """INSERT INTO mutations_grain (
            code_departement, id_mutation, date_mutation, classe_mutation,
            nb_lignes, nb_dispositions, nb_communes, nb_parcelles,
            mono_local, est_vente, hors_stats_vefa, valeur_fonciere,
            surface_bati_totale, code_commune)
        VALUES (%s, %s, %s, %s, 1, 1, %s, 1, true, true, %s, %s, 50, %s)""",
        (dept, ident, jour, classe, max(1, len(lignes)), vefa, per_m2 * 50, code),
    )
    for ligne in lignes:
        conn.execute(
            "INSERT INTO mutations (code_departement, id_mutation, date_mutation, "
            "code_commune) VALUES (%s, %s, %s, %s)",
            (dept, ident, jour, ligne),
        )


def _ventes(conn) -> None:
    for index, per_m2 in enumerate(TRACEUR_PRIX):
        _vente(conn, f"T-{index}", TRACEUR, per_m2, date(2023, 3, 1 + index))
    # Not in the closed years: before them, and in the unclosed year.
    _vente(conn, "T-2020", TRACEUR, 9000, date(2020, 12, 31))
    _vente(conn, "T-2026", TRACEUR, 9000, date(2026, 3, 1))
    # What no DVF statistic retains.
    _vente(conn, "T-VEFA", TRACEUR, 9000, date(2023, 5, 1), vefa=True)
    _vente(conn, "T-2COM", TRACEUR, 9000, date(2023, 5, 2), lignes=(TRACEUR, TYPES))
    # Six houses and two flats.
    for index in range(6):
        _vente(conn, f"TY-M{index}", TYPES, 2000, date(2022, 4, 1), classe=MAISON)
    for index in range(2):
        _vente(conn, f"TY-A{index}", TYPES, 4000, date(2024, 4, 1))
    # Four sales in the closed years, a fifth on the latest day: insufficient
    # over five years, a value over twelve months.
    for index in range(4):
        _vente(conn, f"P-{index}", PEU, 2500, date(2025, 9 + index, 1))
    _vente(conn, "P-DERNIERE", PEU, 2500, DERNIERE)
    _vente(conn, "O-1", ORPHELIN, 2000, date(2024, 2, 1))
    _vente(conn, "OSN-1", ORPHELIN_SANS_NOM, 2000, date(2024, 2, 1))
    for index in range(2):
        _vente(conn, f"MO-{index}", MOSELLE, 1500, date(2024, 2, 1))
    # The 13: an ordinary commune and an arrondissement of Marseille.
    for index in range(3):
        _vente(conn, f"B-{index}", BOUCHES, 3000, date(2025, 9, 1))
    for index in range(4):
        _vente(conn, f"M8-{index}", MARSEILLE_8, 5000, date(2025, 9, 2))
    # Paris: two arrondissements, served whole at the commune.
    for index in range(2):
        _vente(conn, f"P1-{index}", "75101", 12000, date(2025, 10, 1))
    for index in range(5):
        _vente(conn, f"P12-{index}", "75112", 8000, date(2025, 10, 2))


def _document(conn, numero: str, code: str, etiquette: str | None, jour: date):
    conn.execute(
        "INSERT INTO diagnostics_dpe (numero_dpe, code_departement, code_insee, "
        "etiquette_dpe, date_etablissement_dpe) VALUES (%s, %s, %s, %s, %s)",
        (numero, code[:2], code, etiquette, jour),
    )


# A tombstone, retired by a complete source scope, its description purged (the
# shape the schema accepts, as tests/integration/test_departement_synthese.py).
_RETIRED_OBSERVATIONS = json.dumps(
    [
        {
            "source_slug": "dpe03existant",
            "department": "44",
            "source_version": "a" * 64,
            "observed_at": "2026-09-25T20:30:00Z",
            "last_seen_at": "2026-09-20T20:30:00Z",
            "state": "absent_from_complete_scope",
            "import_id": "import-synthetique",
        }
    ]
)
_NO_SUCCESSOR = json.dumps(
    {"replacement_state": "no_successor_known", "graph_issues": [], "date_issues": []}
)
DPE_DEBUT = date(2021, 7, 1)
DPE_FIN = date(2026, 9, 30)


def _documents(conn) -> None:
    # 29 documents of known class (10 F), one without a class, one tombstone
    # (its class purged: ck_dpe_tombstone_minimized forbids a classed one).
    etiquettes = ["C"] * 19 + ["F"] * 10 + [None]
    for index, etiquette in enumerate(etiquettes):
        jour = DPE_DEBUT if index == 0 else date(2024, 1, 1)
        _document(conn, f"T-{index}", TRACEUR, etiquette, jour)
    conn.execute(
        "INSERT INTO diagnostics_dpe (numero_dpe, code_departement, code_insee, "
        "source_state, source_snapshot_at, source_observations, is_tombstone, "
        "lifecycle_facts) VALUES ('T-TOMBE', '44', %s, "
        "'absent_from_complete_scope', '2026-09-25T20:30:00Z', %s::jsonb, true, "
        "%s::jsonb)",
        (TRACEUR, _RETIRED_OBSERVATIONS, _NO_SUCCESSOR),
    )
    # 30 documents of known class, 6 F and 3 G: 30.0 %.
    for index, etiquette in enumerate(["D"] * 21 + ["F"] * 6 + ["G"] * 3):
        jour = DPE_FIN if index == 0 else date(2024, 1, 1)
        _document(conn, f"TY-{index}", TYPES, etiquette, jour)
    # DPE covers Moselle: 40 documents, 10 F.
    for index, etiquette in enumerate(["E"] * 30 + ["F"] * 10):
        _document(conn, f"MO-{index}", MOSELLE, etiquette, date(2024, 1, 1))


def _referentiel(conn) -> None:
    for code, nom, (ouest, sud) in DEPARTEMENTS:
        conn.execute(
            "INSERT INTO geo_departements (code, nom, geometry) VALUES (%s, %s, "
            "ST_Multi(ST_SetSRID(ST_MakeEnvelope(%s, %s, %s, %s), 4326)))",
            (code, nom, ouest, sud, ouest + 0.1, sud + 0.1),
        )
    for code, nom, dept in COMMUNES:
        conn.execute(
            "INSERT INTO geo_communes (code, nom, departement_code, geometry) "
            f"VALUES (%s, %s, %s, {SQUARE})",
            (code, nom, dept),
        )
    for code, nom, dept, commune in ARRONDISSEMENTS:
        conn.execute(
            "INSERT INTO geo_arrondissements (code, nom, departement_code, "
            f"commune_code, geometry) VALUES (%s, %s, %s, %s, {SQUARE})",
            (code, nom, dept, commune),
        )
    for code, nom in DEMOGRAPHIE:
        dept = code[:3] if code.startswith("97") else code[:2]
        conn.execute(
            "INSERT INTO demographie (code_insee, nom_commune, code_departement, "
            "population, annee) VALUES (%s, %s, %s, 1000, 2022)",
            (code, nom, dept),
        )


def _migration_118():
    path = BACKEND / "migrations" / "versions" / "118_carte_passage_cog.py"
    spec = importlib.util.spec_from_file_location("migration_118", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def publier(dsn: str, dataset: str, table: str, status: str = "published") -> str:
    """A publication of *dataset* measuring *table* as it stands; its generation."""
    with psycopg.connect(dsn, autocommit=True) as conn:
        return str(
            conn.execute(
                "INSERT INTO etl_publications (generation, dataset_name, table_name, "
                "status, relation_oids, completed_at) VALUES (gen_random_uuid(), %s, "
                "%s, %s, jsonb_build_object(%s::text, to_regclass(%s)::oid), now()) "
                "RETURNING generation",
                (dataset, table, status, table, table),
            ).fetchone()[0]
        )


@pytest.fixture(scope="module")
def migrated(isolated_pg_dsn):
    migrate(isolated_pg_dsn)
    with psycopg.connect(isolated_pg_dsn, autocommit=True) as conn:
        _referentiel(conn)
        _ventes(conn)
        _documents(conn)
        # The chain on the seeded tables, as a publication rebuilds it; then
        # the view of values by the frozen statements of migration 118 (the
        # passage of the INSEE codes is empty here: 04.11-13).
        recreate_commune_synthese(conn)
        for statement in _migration_118().VALEURS_STATEMENTS:
            conn.execute(statement)
    publier(isolated_pg_dsn, "dvf", "mutations_grain")
    publier(isolated_pg_dsn, "dpe", "diagnostics_dpe")
    # The pointer and the files read the stored scope first (DATA-03).
    install_scope_at(isolated_pg_dsn, nationale.SOURCES_DE_LA_VUE, ("44",))
    return isolated_pg_dsn


@dataclass
class Api:
    client: httpx.AsyncClient


def _vider() -> None:
    _buckets.clear()
    _bucket_windows.clear()
    nationale.CACHE.clear()
    nationale.EN_COURS.clear()
    module_contours.CACHE.clear()
    module_contours.EN_COURS.clear()


@pytest.fixture
async def api(migrated) -> AsyncIterator[Api]:
    engine = create_async_engine(
        migrated.replace("postgresql://", "postgresql+asyncpg://")
    )
    sessions = async_sessionmaker(engine, expire_on_commit=False)

    async def db():
        async with sessions() as session:
            yield session

    application = FastAPI()
    register_exception_handlers(application)
    application.include_router(carte_router)
    application.dependency_overrides[get_db] = db
    transport = httpx.ASGITransport(app=application)
    _vider()
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://t") as c:
            yield Api(c)
    finally:
        await engine.dispose()
        _vider()


def generation_courante(dsn: str, dataset: str) -> str:
    with psycopg.connect(dsn) as conn:
        return str(
            conn.execute(
                "SELECT generation FROM etl_publications WHERE dataset_name = %s "
                "ORDER BY id DESC LIMIT 1",
                (dataset,),
            ).fetchone()[0]
        )


async def pointeur(api: Api) -> dict:
    reponse = await api.client.get(POINTEUR)
    assert reponse.status_code == 200, reponse.text
    return reponse.json()["donnees"]


async def fichier(api: Api, periode: str, generation: str | None = None) -> dict:
    """The served file of *periode*: its header and its rows by (code, niveau)."""
    if generation is None:
        generation = (await pointeur(api))["generation"]
    reponse = await api.client.get(
        f"/v1/carte/nationale/valeurs/{generation}/{periode}.json"
    )
    assert reponse.status_code == 200, reponse.text
    assert reponse.headers["cache-control"] == IMMUABLE
    assert reponse.headers["x-content-type-options"] == "nosniff"
    donnees = reponse.json()["donnees"]
    colonnes = donnees["colonnes"]
    donnees["par_code"] = {
        (ligne[0], ligne[1]): dict(zip(colonnes, ligne, strict=True))
        for ligne in donnees["lignes"]
    }
    return donnees


def vue(dsn: str, code: str, *colonnes: str) -> tuple:
    with psycopg.connect(dsn) as conn:
        return conn.execute(
            f"SELECT {', '.join(colonnes)} FROM v_carte_valeurs WHERE code = %s",
            (code,),
        ).fetchone()


# --- The tracer ---------------------------------------------------------------


async def test_tracer_a_commune_goes_from_the_view_to_the_served_file(api, migrated):
    # After the migration: six sales of the closed years, their median.
    assert vue(migrated, TRACEUR, "n_5ans", "prix_5ans") == (6, TRACEUR_MEDIANE)

    servi = await pointeur(api)
    assert servi["generation_dvf"] == generation_courante(migrated, "dvf")

    donnees = await fichier(api, "5ans", servi["generation"])
    assert donnees["generation"] == servi["generation"]
    assert donnees["periode"] == "5ans"
    ligne = donnees["par_code"][(TRACEUR, "commune")]
    assert (ligne["etat"], ligne["prix"], ligne["n"]) == (
        "valeur",
        TRACEUR_MEDIANE,
        6,
    )


def tuile(lon: float, lat: float, z: int) -> tuple[int, int]:
    """Indices of the Web Mercator tile of zoom *z* holding a point."""
    n = 2**z
    y = (1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n
    return int((lon + 180) / 360 * n), int(y)


async def tuile_servie(api: Api, version: str, z: int, x: int, y: int) -> dict:
    """The served tile of contours: its body and its features by code."""
    reponse = await api.client.get(
        f"/v1/carte/nationale/contours/{version}/{z}/{x}/{y}.json"
    )
    assert reponse.status_code == 200, reponse.text
    assert reponse.headers["cache-control"] == IMMUABLE
    assert reponse.headers["x-content-type-options"] == "nosniff"
    donnees = reponse.json()["donnees"]
    donnees["par_code"] = {f["id"]: f for f in donnees["collection"]["features"]}
    return donnees


def version_de_la_vue(dsn: str) -> str:
    with psycopg.connect(dsn) as conn:
        (version,) = conn.execute(
            "SELECT DISTINCT version FROM v_carte_contours"
        ).fetchone()
    return version


async def test_tracer_a_departement_goes_from_the_view_to_a_tile_of_zoom_5(
    api, migrated
):
    with psycopg.connect(migrated) as conn:
        assert conn.execute(
            "SELECT niveau, nom FROM v_carte_contours WHERE code = '44'"
        ).fetchall() == [("departement", "Département A")]
    version = version_de_la_vue(migrated)
    servi = await pointeur(api)
    assert servi["version_contours"] == version

    donnees = await tuile_servie(api, version, 5, *tuile(-1.55, 47.25, 5))

    assert list(donnees["par_code"]) == ["44"]
    entite = donnees["par_code"]["44"]
    assert entite["type"] == "Feature"
    assert entite["geometry"]["type"] == "MultiPolygon"
    assert entite["properties"]["code"] == "44"
    assert entite["properties"]["nom"] == "Département A"
    assert entite["properties"]["niveau"] == "departement"
    lon, lat = entite["properties"]["point"]
    assert -1.6 < lon < -1.5 and 47.2 < lat < 47.3
    assert donnees["version"] == version


# --- The view: periods, types, departements, DPE --------------------------------

COLONNES_DVF = [
    "code",
    "niveau",
    "motif",
    "etat",
    "prix",
    "n",
    "etat_maison",
    "prix_maison",
    "n_maison",
    "etat_appartement",
    "prix_appartement",
    "n_appartement",
    # 04.11-13: what came from former codes of merged communes.
    "n_rattaches",
]
COLONNES_DPE = ["code", "niveau", "motif", "etat", "part_fg", "n", "n_rattaches"]


def _cellules(ligne: dict, type_: str = "") -> tuple:
    return ligne[f"etat{type_}"], ligne[f"prix{type_}"], ligne[f"n{type_}"]


async def test_the_departement_13_counts_the_sales_of_its_arrondissements(
    api, migrated
):
    """D-03: three sales of an ordinary commune and four of Marseille 8e.

    Joining ``mutations_grain.code_commune`` to ``geo_communes`` loses the
    arrondissement (its code is not a commune of the referential): 3 sales and
    no median. The rule of ``v_departement_synthese`` keeps all seven.
    """
    assert vue(migrated, "13", "n_5ans", "prix_5ans", "n_12m", "prix_12m") == (
        7,
        5000,
        7,
        5000,
    )
    for periode in ("5ans", "12m"):
        donnees = await fichier(api, periode)
        assert _cellules(donnees["par_code"][("13", "departement")]) == (
            "valeur",
            5000,
            7,
        )
    # Marseille whole is served from its arrondissement, never as an orphan.
    assert vue(migrated, "13055", "niveau", "n_5ans", "a_contour") == (
        "commune_plm",
        4,
        False,
    )


async def test_insufficient_zero_and_out_of_coverage_are_served_by_code(api):
    lignes = (await fichier(api, "5ans"))["par_code"]

    assert _cellules(lignes[(PEU, "commune")]) == ("insuffisant", None, 4)
    assert _cellules(lignes[(ZERO, "commune")]) == ("zero", None, 0)
    moselle = lignes[(MOSELLE, "commune")]
    # Two sales in the table: out of coverage whatever its rows (D-05).
    assert moselle["motif"] == "livre_foncier"
    for type_ in ("", "_maison", "_appartement"):
        assert _cellules(moselle, type_) == ("hors_couverture", None, None)
    # Null out of coverage like every count; zero where nothing was attached.
    assert moselle["n_rattaches"] is None
    assert lignes[(ZERO, "commune")]["n_rattaches"] == 0
    assert lignes[(MAYOTTE, "commune")]["motif"] == "mayotte"
    assert _cellules(lignes[(MAYOTTE, "commune")]) == ("hors_couverture", None, None)
    assert lignes[("57", "departement")]["motif"] == "livre_foncier"
    assert lignes[("976", "departement")]["motif"] == "mayotte"
    assert _cellules(lignes[("85", "departement")]) == ("zero", None, 0)
    assert lignes[(TRACEUR, "commune")]["motif"] is None


async def test_each_type_has_its_own_state(api):
    ligne = (await fichier(api, "5ans"))["par_code"][(TYPES, "commune")]

    # Six houses at 2000 and two flats at 4000: the median of all is 2000.
    assert _cellules(ligne) == ("valeur", 2000, 8)
    assert _cellules(ligne, "_maison") == ("valeur", 2000, 6)
    assert _cellules(ligne, "_appartement") == ("insuffisant", None, 2)


async def test_five_years_are_the_closed_years_and_twelve_months_the_window(
    api, migrated
):
    servi = await pointeur(api)
    assert servi["periode_5ans"] == {
        "debut": "2021-01-01",
        "fin": "2025-12-31",
        "annee_debut": 2021,
        "annee_fin": 2025,
    }
    assert servi["periode_12m"] == {
        "debut": "2025-06-30",
        "fin": "2026-06-30",
        "annee_debut": None,
        "annee_fin": None,
    }
    cinq_ans = await fichier(api, "5ans")
    douze_mois = await fichier(api, "12m")
    assert cinq_ans["bornes"] == servi["periode_5ans"]
    assert douze_mois["bornes"] == servi["periode_12m"]
    assert cinq_ans["colonnes"] == douze_mois["colonnes"] == COLONNES_DVF
    assert cinq_ans["seuil"] == douze_mois["seuil"] == 5
    # The sale of 2026 is in the twelve months only; those of 2020, the VEFA
    # and the sale on two communes in neither.
    assert _cellules(cinq_ans["par_code"][(TRACEUR, "commune")]) == (
        "valeur",
        TRACEUR_MEDIANE,
        6,
    )
    assert _cellules(douze_mois["par_code"][(TRACEUR, "commune")]) == (
        "insuffisant",
        None,
        1,
    )
    assert _cellules(douze_mois["par_code"][(PEU, "commune")]) == ("valeur", 2500, 5)
    assert _cellules(cinq_ans["par_code"][("44", "departement")]) == (
        "valeur",
        2500,
        18,
    )
    assert _cellules(douze_mois["par_code"][("44", "departement")])[2] == 6


def test_five_years_are_the_sales_of_the_yearly_series(migrated):
    """The median over five years is recomputed on the sales the yearly series
    counts, never drawn from its yearly medians (D-02)."""
    with psycopg.connect(migrated) as conn:
        series = dict(
            conn.execute(
                "SELECT code_insee, sum(nb_ventes)::int FROM v_commune_dvf_annuel "
                "GROUP BY code_insee"
            ).fetchall()
        )
        carte = dict(
            conn.execute(
                "SELECT code, n_5ans FROM v_carte_valeurs "
                "WHERE niveau <> 'departement' AND n_5ans > 0"
            ).fetchall()
        )
    assert carte == series


def test_twelve_months_follow_the_commune_and_departement_views(migrated):
    with psycopg.connect(migrated) as conn:
        communes = conn.execute(
            "SELECT code_insee, nb_mutations_12m, prix_m2_median, "
            "nb_mutations_12m_maison, prix_m2_median_maison, "
            "nb_mutations_12m_appartement, prix_m2_median_appartement "
            "FROM v_commune_dvf ORDER BY 1"
        ).fetchall()
        carte = conn.execute(
            "SELECT code, n_12m, prix_12m, n_12m_maison, prix_12m_maison, "
            "n_12m_appartement, prix_12m_appartement FROM v_carte_valeurs "
            "WHERE niveau <> 'departement' AND n_12m > 0 ORDER BY 1"
        ).fetchall()
        departements = conn.execute(
            "SELECT code_departement, nb_mutations_12m_maison, "
            "prix_m2_median_maison, nb_mutations_12m_appartement, "
            "prix_m2_median_appartement FROM v_departement_synthese "
            "WHERE fenetre_fin IS NOT NULL ORDER BY 1"
        ).fetchall()
        carte_departements = conn.execute(
            "SELECT code, n_12m_maison, prix_12m_maison, n_12m_appartement, "
            "prix_12m_appartement FROM v_carte_valeurs "
            "WHERE niveau = 'departement' AND n_12m > 0 ORDER BY 1"
        ).fetchall()
    assert carte == communes
    assert carte_departements == departements


async def test_dpe_share_needs_thirty_documents_of_known_class(api, migrated):
    servi = await pointeur(api)
    assert servi["seuils"] == {"ventes": 5, "dpe": 30}
    assert servi["periode_dpe"] == {
        "debut": DPE_DEBUT.isoformat(),
        "fin": DPE_FIN.isoformat(),
        "annee_debut": None,
        "annee_fin": None,
    }
    donnees = await fichier(api, "dpe")
    assert donnees["generation"] == servi["generation"]
    assert donnees["colonnes"] == COLONNES_DPE
    assert donnees["seuil"] == 30
    assert donnees["bornes"] == servi["periode_dpe"]
    lignes = donnees["par_code"]

    def dpe(code: str, niveau: str = "commune") -> tuple:
        ligne = lignes[(code, niveau)]
        return ligne["etat"], ligne["part_fg"], ligne["n"]

    # 29 of known class: no share; the document without a class and the
    # tombstone are not counted.
    assert dpe(TRACEUR) == ("insuffisant", None, 29)
    assert dpe(TYPES) == ("valeur", 30.0, 30)
    # DPE covers Moselle: its own coverage, not the one of DVF.
    assert dpe(MOSELLE) == ("valeur", 25.0, 40)
    assert lignes[(MOSELLE, "commune")]["motif"] is None
    assert dpe(PEU) == ("zero", None, 0)
    # 19 F or G among the 59 of the departement: 32.2 %.
    assert dpe("44", "departement") == ("valeur", 32.2, 59)
    assert vue(migrated, TRACEUR, "n_dpe", "part_fg") == (29, None)


async def test_orphans_are_counted_and_listed_paris_whole_is_not_one(api, migrated):
    servi = await pointeur(api)

    # The passage of the INSEE codes was never loaded: that is why (D-23).
    assert servi["orphelins"] == [
        {
            "code": ORPHELIN_SANS_NOM,
            "niveau": "commune",
            "nom": None,
            "motif": "passage_non_charge",
        },
        {
            "code": ORPHELIN,
            "niveau": "commune",
            "nom": "Commune fusionnée",
            "motif": "passage_non_charge",
        },
    ]
    assert servi["rattachements"] == {
        "millesime": None,
        "generation": None,
        "publie_le": None,
        "codes": 0,
        "ventes_5ans": 0,
        "ventes_12m": 0,
        "dpe": 0,
        "liste": [],
    }
    lignes = (await fichier(api, "5ans"))["par_code"]
    # Served all the same, with their counts (D-06).
    assert _cellules(lignes[(ORPHELIN, "commune")]) == ("insuffisant", None, 1)
    paris = lignes[("75056", "commune_plm")]
    assert _cellules(paris) == ("valeur", 8000, 7)
    assert _cellules(lignes[("75101", "arrondissement")]) == ("insuffisant", None, 2)
    assert _cellules(lignes[("75112", "arrondissement")]) == ("valeur", 8000, 5)
    assert vue(migrated, "75101", "a_contour") == (True,)
    assert vue(migrated, TRACEUR, "a_contour") == (True,)
    assert vue(migrated, ORPHELIN, "a_contour") == (False,)
    # The file depends on its generation only: no contour in it.
    assert "a_contour" not in (await fichier(api, "5ans"))["colonnes"]


async def test_the_pointer_counts_contours_without_value_and_short_communes(api):
    servi = await pointeur(api)

    # The commune of the referential without any row.
    assert servi["contours_sans_valeur"] == {
        "departement": 0,
        "commune": 1,
        "arrondissement": 0,
    }
    # T-07: communes of metropolitan France under 5 sales, zero excluded.
    assert servi["sous_le_seuil"] == {"periode_5ans": 6, "periode_12m": 4}


# --- Outage, stale generation, drift ---------------------------------------------


async def test_an_outage_serves_no_value_and_is_never_kept(api, migrated):
    servi = await pointeur(api)
    with psycopg.connect(migrated, autocommit=True) as conn:
        conn.execute(
            "INSERT INTO etl_publications (generation, dataset_name, table_name, "
            "status) VALUES (gen_random_uuid(), 'dvf', 'mutations_grain', 'pending')"
        )
    try:
        for chemin in (
            POINTEUR,
            f"/v1/carte/nationale/valeurs/{servi['generation']}/5ans.json",
            f"/v1/carte/nationale/valeurs/{servi['generation']}/dpe.json",
        ):
            reponse = await api.client.get(chemin)
            assert reponse.status_code == 503, chemin
            assert reponse.headers["cache-control"] == "no-store"
            assert reponse.headers["retry-after"] == "60"
            assert reponse.headers["x-content-type-options"] == "nosniff"
            assert "donnees" not in reponse.text
    finally:
        with psycopg.connect(migrated, autocommit=True) as conn:
            conn.execute("DELETE FROM etl_publications WHERE status = 'pending'")
    assert (await api.client.get(POINTEUR)).status_code == 200


async def test_a_stale_generation_is_refused_never_served(api, migrated):
    ancienne = (await pointeur(api))["generation"]
    avant = await fichier(api, "5ans", ancienne)
    inconnue = await api.client.get(
        f"/v1/carte/nationale/valeurs/{uuid.uuid4()}/5ans.json"
    )
    assert inconnue.status_code == 404
    assert inconnue.json()["code"] == "generation_perimee"
    assert inconnue.headers["cache-control"] == "no-store"

    publier(migrated, "dvf", "mutations_grain")
    nouvelle = (await pointeur(api))["generation"]

    assert nouvelle != ancienne
    perimee = await api.client.get(f"/v1/carte/nationale/valeurs/{ancienne}/5ans.json")
    assert perimee.status_code == 404
    assert perimee.json()["code"] == "generation_perimee"
    assert not [cle for cle in nationale.CACHE if cle[0] == ancienne]
    apres = await fichier(api, "5ans", nouvelle)
    assert apres["generation"] == nouvelle
    assert apres["lignes"] == avant["lignes"]


@pytest.mark.parametrize("periode", ["5ans", "12m", "dpe"])
async def test_a_publication_of_the_census_changes_the_key_of_every_file(
    api, migrated, periode
):
    """I-7: the census rebuilds the view (it brings the codes without a sale,
    the zeros of every file) without changing the generation of DVF or DPE; a
    file keyed by those two alone could change under one immutable URL."""
    avant = await pointeur(api)
    await fichier(api, periode, avant["generation"])

    publier(migrated, "demographie", "demographie")
    apres = await pointeur(api)

    assert (apres["generation_dvf"], apres["generation_dpe"]) == (
        avant["generation_dvf"],
        avant["generation_dpe"],
    )
    assert apres["generation"] != avant["generation"]
    perimee = await api.client.get(
        f"/v1/carte/nationale/valeurs/{avant['generation']}/{periode}.json"
    )
    assert perimee.status_code == 404
    assert perimee.json()["code"] == "generation_perimee"
    assert (await fichier(api, periode, apres["generation"]))["generation"] == apres[
        "generation"
    ]


def test_the_key_of_the_files_follows_the_referential(migrated):
    """I-7: a new referential (a commune moved to another departement) rebuilds
    the views without any publication; the version of the contours, part of
    the key, changes with it."""
    avant = version_de_la_vue(migrated)
    with psycopg.connect(migrated) as conn, conn.transaction(force_rollback=True):
        conn.execute(
            "UPDATE geo_communes SET departement_code = '85' WHERE code = %s",
            (TRACEUR,),
        )
        for statement in carte_statements():
            conn.execute(statement)
        (apres,) = conn.execute(
            "SELECT DISTINCT version FROM v_carte_contours"
        ).fetchone()
    assert apres != avant


def test_the_application_ddl_gives_the_rows_of_the_migration(migrated):
    requete = "SELECT * FROM v_carte_valeurs ORDER BY code, niveau"
    with psycopg.connect(migrated, autocommit=True) as conn:
        par_la_migration = conn.execute(requete).fetchall()
        for statement in carte_statements():
            conn.execute(statement)
        assert conn.execute(requete).fetchall() == par_la_migration
        assert commune_view_drift(conn) == []


def test_a_missing_or_older_view_is_a_drift(migrated):
    with psycopg.connect(migrated, autocommit=True) as conn:
        try:
            conn.execute("DROP MATERIALIZED VIEW v_carte_valeurs")
            assert commune_view_drift(conn) == ["v_carte_valeurs"]
            conn.execute(
                "CREATE MATERIALIZED VIEW v_carte_valeurs AS "
                "SELECT '44001'::text AS code, 'commune'::text AS niveau"
            )
            assert commune_view_drift(conn) == ["v_carte_valeurs"]
        finally:
            for statement in carte_statements():
                conn.execute(statement)
        assert commune_view_drift(conn) == []


def test_a_missing_or_older_contour_view_is_a_drift(migrated):
    with psycopg.connect(migrated, autocommit=True) as conn:
        try:
            conn.execute("DROP MATERIALIZED VIEW v_carte_contours")
            assert commune_view_drift(conn) == ["v_carte_contours"]
            conn.execute(
                "CREATE MATERIALIZED VIEW v_carte_contours AS "
                "SELECT code, 'departement'::text AS niveau FROM geo_departements"
            )
            assert commune_view_drift(conn) == ["v_carte_contours"]
        finally:
            for statement in carte_statements():
                conn.execute(statement)
        assert commune_view_drift(conn) == []


# --- Contours: the three levels, the referential of the values -------------------

# Every commune of the fixture lies in this square, and the departement 44.
CENTRE = (-1.55, 47.25)
COMMUNES_DES_TUILES = {
    code for code, _, _ in COMMUNES if code not in ("13055", "75056")
} | {code for code, _, _, _ in ARRONDISSEMENTS}


async def _tuile_du_centre(api: Api, version: str, z: int) -> dict:
    return await tuile_servie(api, version, z, *tuile(*CENTRE, z))


async def test_zoom_9_holds_the_departements_only(api, migrated):
    donnees = await _tuile_du_centre(api, version_de_la_vue(migrated), 9)

    assert list(donnees["par_code"]) == ["44"]


@pytest.mark.parametrize(
    ("z", "colonne", "decimales"),
    [(10, "geom_z10_11", 5), (12, "geom_z12_13", 5), (13, "geom_z12_13", 5)],
)
async def test_zooms_10_to_13_hold_the_communes_and_their_departement(
    api, migrated, z, colonne, decimales
):
    donnees = await _tuile_du_centre(api, version_de_la_vue(migrated), z)
    niveaux = {
        code: entite["properties"]["niveau"]
        for code, entite in donnees["par_code"].items()
    }

    assert niveaux.pop("44") == "departement"
    assert set(niveaux) == COMMUNES_DES_TUILES
    with psycopg.connect(migrated) as conn:
        attendu = json.loads(
            conn.execute(
                f"SELECT ST_AsGeoJSON({colonne}, {decimales}) FROM v_carte_contours "
                "WHERE code = %s",
                (TRACEUR,),
            ).fetchone()[0]
        )
    assert donnees["par_code"][TRACEUR]["geometry"] == attendu


async def test_a_commune_across_two_tiles_is_in_both_whole(api, migrated):
    version = version_de_la_vue(migrated)
    # At zoom 12 the square spans the columns 2029 and 2030.
    x, y = tuile(*CENTRE, 12)
    gauche = await tuile_servie(api, version, 12, 2029, y)
    droite = await tuile_servie(api, version, 12, 2030, y)

    assert x in (2029, 2030)
    assert (
        gauche["par_code"][TRACEUR]["geometry"]
        == droite["par_code"][TRACEUR]["geometry"]
    )
    # Never cut to the tile: the whole square, both edges.
    anneau = gauche["par_code"][TRACEUR]["geometry"]["coordinates"][0][0]
    assert {lon for lon, _ in anneau} == {-1.6, -1.5}


async def test_paris_is_drawn_by_its_arrondissements_only(api, migrated):
    codes = set(
        (await _tuile_du_centre(api, version_de_la_vue(migrated), 10))["par_code"]
    )

    assert {"75101", "75112"} <= codes
    assert "75056" not in codes and "13055" not in codes
    assert MARSEILLE_8 in codes


def test_a_commune_without_its_arrondissements_keeps_its_contour(migrated):
    with psycopg.connect(migrated) as conn, conn.transaction(force_rollback=True):
        conn.execute("DELETE FROM geo_arrondissements WHERE commune_code = '13055'")
        for statement in carte_statements():
            conn.execute(statement)
        niveaux = dict(
            conn.execute(
                "SELECT code, niveau FROM v_carte_contours WHERE code IN ('13055', %s)",
                (MARSEILLE_8,),
            ).fetchall()
        )
    assert niveaux == {"13055": "commune"}


async def test_every_code_of_a_tile_has_a_value_or_is_counted_without_one(
    api, migrated
):
    """D-06, I-3: the tiles and the values read one referential.

    Over the whole fixture (one tile of zoom 10 holds every commune): a code of
    a tile is a row of the values with a contour, or one of the contours
    without a value the pointer counts; nothing is lost between the two.
    """
    servi = await pointeur(api)
    entites = (await _tuile_du_centre(api, servi["version_contours"], 10))[
        "par_code"
    ].values()
    # A row of the values matches a contour by its code and by being a
    # departement or not (Paris, Lyon and Marseille whole are ``commune_plm``).
    with psycopg.connect(migrated) as conn:
        avec_contour = set(
            conn.execute(
                "SELECT code, niveau = 'departement' FROM v_carte_valeurs "
                "WHERE a_contour"
            ).fetchall()
        )
    sans_valeur = {"departement": 0, "commune": 0, "arrondissement": 0}
    for entite in entites:
        code, niveau = entite["id"], entite["properties"]["niveau"]
        if (code, niveau == "departement") not in avec_contour:
            sans_valeur[niveau] += 1
    assert sans_valeur == servi["contours_sans_valeur"]
    # And every code of a commune or arrondissement with a contour is drawn.
    dessines = {(e["id"], e["properties"]["niveau"] == "departement") for e in entites}
    assert {
        (code, departement) for code, departement in avec_contour if not departement
    } <= dessines


async def test_a_tile_of_another_version_or_off_the_grid_is_refused(api, migrated):
    version = version_de_la_vue(migrated)
    autre = await api.client.get(
        f"/v1/carte/nationale/contours/{'0' * 32}/5/15/11.json"
    )
    assert autre.status_code == 404
    assert autre.json()["code"] == "version_perimee"
    assert autre.headers["cache-control"] == "no-store"
    for chemin in (f"{version}/4/7/5", f"{version}/14/0/0", f"{version}/5/32/0"):
        reponse = await api.client.get(f"/v1/carte/nationale/contours/{chemin}.json")
        assert reponse.status_code == 422, chemin
        assert reponse.headers["cache-control"] == "no-store"


async def test_a_tile_at_sea_is_an_empty_collection(api, migrated):
    donnees = await tuile_servie(api, version_de_la_vue(migrated), 10, 0, 0)

    assert donnees["collection"] == {"type": "FeatureCollection", "features": []}


# --- Paths of the image -------------------------------------------------------------


async def test_the_paths_of_the_image_are_metropolitan_france_in_lambert_93(
    api, migrated
):
    version = version_de_la_vue(migrated)
    reponse = await api.client.get(
        f"/v1/carte/nationale/contours/{version}/metropole.json"
    )

    assert reponse.status_code == 200, reponse.text
    assert reponse.headers["cache-control"] == IMMUABLE
    assert reponse.headers["x-content-type-options"] == "nosniff"
    donnees = reponse.json()["donnees"]
    assert donnees["version"] == version
    assert donnees["projection"] == "EPSG:2154"
    assert donnees["tolerance_m"] == 400
    assert donnees["colonnes"] == ["code", "niveau", "chemin"]
    lignes = {(code, niveau): chemin for code, niveau, chemin in donnees["lignes"]}
    # Every metropolitan place of the referential, nothing overseas.
    lieux = [
        *((code, "departement") for code, _, _ in DEPARTEMENTS),
        *((code, "commune") for code, _, _ in COMMUNES),
        *((code, "arrondissement") for code, _, _, _ in ARRONDISSEMENTS),
    ]
    assert set(lignes) == {
        (code, niveau)
        for code, niveau in lieux
        if not code.startswith("97") and code not in ("13055", "75056")
    }
    nombres = [
        float(n)
        for chemin in lignes.values()
        for n in re.findall(r"-?\d+(?:\.\d+)?", chemin)
    ]
    assert all(chemin.startswith("M") for chemin in lignes.values())
    # Rounded to 100 m, ordinates counted downwards.
    assert nombres and all(n % 100 == 0 for n in nombres)
    emprise = donnees["emprise"]
    assert emprise["ouest"] < emprise["est"] and emprise["sud"] < emprise["nord"]
    # The extent holds every path (an ordinate y of a path is the northing -y).
    xs, ys = nombres[0::2], [-n for n in nombres[1::2]]
    assert emprise["ouest"] <= min(xs) and max(xs) <= emprise["est"]
    assert emprise["sud"] <= min(ys) and max(ys) <= emprise["nord"]


async def test_the_paths_of_another_version_are_refused(api):
    reponse = await api.client.get(
        f"/v1/carte/nationale/contours/{'0' * 32}/metropole.json"
    )

    assert reponse.status_code == 404
    assert reponse.json()["code"] == "version_perimee"
    assert reponse.headers["cache-control"] == "no-store"
