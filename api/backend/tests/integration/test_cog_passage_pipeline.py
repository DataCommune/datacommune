"""04.11-13: the passage of the INSEE codes, from its file to the national map.

Disposable wrapper database only. The real runner, the real pipeline
(``cog_passage``), its publication, its archive and the rebuild of the commune
chain load a synthetic file of the events on the communes, served instead of
the download: nothing is fetched. Every code is synthetic.

Run via the wrapper script, never directly:
    pwsh -NoProfile -Command "& ./scripts/test-postgis.ps1 -Paths
        tests/integration/test_cog_passage_pipeline.py; exit $LASTEXITCODE"
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import shutil
from collections.abc import AsyncIterator
from datetime import date
from pathlib import Path

import httpx
import psycopg
import pytest
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from tenacity import wait_none

from app.carte import contours as module_contours
from app.carte import nationale
from app.carte.router import carte_router
from app.common.exceptions import register_exception_handlers
from app.commune.matview_ddl import recreate_commune_synthese
from app.config import settings
from app.database import get_db
from app.etl import source_archive as sa
from app.etl.hooks import DependentMatviewHook, ValidationHook
from app.etl.runner import PipelineRunner
from app.etl_cog import config
from app.etl_cog import pipeline as module_pipeline
from app.etl_cog.pipeline import CogPassagePipeline
from app.rate_limit import _bucket_windows, _buckets
from app.scope import load_scope_sync
from tests.integration.instance_scope_fixture import install_scope_at
from tests.integration.test_adresse_ventes_contract import migrate
from tests.integration.test_carte_nationale_contract import _vente, publier

pytestmark = pytest.mark.destructive

POINTEUR = "/v1/carte/nationale/generation"
SQUARE = "ST_Multi(ST_SetSRID(ST_MakeEnvelope(-1.6, 47.2, -1.5, 47.3), 4326))"
HOTE = "44001"
ANCIENNE = "44901"
ENTETE = ",".join(config.EXPECTED_COLUMNS)


def ligne(mod: str, jour: str, av: str, ap: str, libelle_av: str) -> str:
    avant = [mod, jour, "COM", av, "0", libelle_av.upper(), libelle_av, libelle_av]
    return ",".join(
        [*avant, "COM", ap, "0", "COMMUNE HOTE", "Commune hôte", "Commune hôte"]
    )


# The tracer: a simple merger of a code without contour into a drawn commune.
FUSION_SIMPLE = (
    ligne("31", "2024-01-01", ANCIENNE, HOTE, "Ancienne A"),
    ligne("31", "2024-01-01", HOTE, HOTE, "Commune hôte"),
)


def _db_scope_loader(dsn):
    with psycopg.connect(dsn, connect_timeout=5) as conn:
        return load_scope_sync(conn)


@pytest.fixture(scope="module")
def migrated(isolated_pg_dsn):
    migrate(isolated_pg_dsn)
    with psycopg.connect(isolated_pg_dsn, autocommit=True) as conn:
        conn.execute(
            "INSERT INTO geo_departements (code, nom, geometry) VALUES "
            f"('44', 'Département A', {SQUARE})"
        )
        conn.execute(
            "INSERT INTO geo_communes (code, nom, departement_code, geometry) "
            f"VALUES (%s, 'Commune hôte', '44', {SQUARE})",
            (HOTE,),
        )
        # The latest sale closes 2025; two sales of the host, three of its
        # former code, in the closed years.
        _vente(conn, "H-DERNIERE", HOTE, 3000, date(2026, 6, 30))
        for index in range(2):
            _vente(conn, f"H-{index}", HOTE, 3000, date(2024, 3, 1))
        for index in range(3):
            _vente(conn, f"A-{index}", ANCIENNE, 2000, date(2022, 3, 1))
        recreate_commune_synthese(conn)
    publier(isolated_pg_dsn, "dvf", "mutations_grain")
    publier(isolated_pg_dsn, "dpe", "diagnostics_dpe")
    install_scope_at(isolated_pg_dsn, ("dvf", "dpe", "demographie"), ("44",))
    return isolated_pg_dsn


@pytest.fixture
def env(migrated, monkeypatch, tmp_path):
    monkeypatch.setenv("DATABASE_URL", migrated)
    monkeypatch.setattr(settings, "database_url", migrated)
    monkeypatch.setattr(settings, "etl_temp_dir", str(tmp_path / "etl"))
    archive = tmp_path / "archive"
    archive.mkdir()
    (archive / sa.SENTINEL_NAME).write_text(sa.SENTINEL_CONTENT + "\n", "utf-8")
    monkeypatch.setattr(settings, "source_archive_dir", str(archive))
    # A synthetic file of a few codes: the national floor is tested apart.
    monkeypatch.setattr(config, "MIN_CODES", 1)
    return migrated


def servir(monkeypatch, tmp_path: Path, *lignes: str) -> Path:
    """Serve *lignes* as the downloaded file; return the served copy."""
    source = tmp_path / "producteur" / "v_mvt_commune_2026.csv"
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_text("\n".join([ENTETE, *lignes]) + "\n", encoding="utf-8")
    demandes: list[str] = []

    async def copie(_client, url, output_path, **_kwargs):
        demandes.append(url)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, output_path)
        return True

    monkeypatch.setattr(module_pipeline, "streaming_download", copie)
    return source


def importer():
    runner = PipelineRunner(
        [ValidationHook(), DependentMatviewHook()], scope_loader=_db_scope_loader
    )
    return runner.run(CogPassagePipeline())


def _vider() -> None:
    _buckets.clear()
    _bucket_windows.clear()
    nationale.CACHE.clear()
    nationale.EN_COURS.clear()
    module_contours.CACHE.clear()
    module_contours.EN_COURS.clear()


@pytest.fixture
async def api(env) -> AsyncIterator[httpx.AsyncClient]:
    engine = create_async_engine(env.replace("postgresql://", "postgresql+asyncpg://"))
    sessions = async_sessionmaker(engine, expire_on_commit=False)

    async def db():
        async with sessions() as session:
            yield session

    application = FastAPI()
    register_exception_handlers(application)
    application.include_router(carte_router)
    application.dependency_overrides[get_db] = db
    _vider()
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=application), base_url="http://t"
        ) as client:
            yield client
    finally:
        await engine.dispose()
        _vider()


def vue(dsn: str, code: str, *colonnes: str):
    with psycopg.connect(dsn) as conn:
        return conn.execute(
            f"SELECT {', '.join(colonnes)} FROM v_carte_valeurs "
            "WHERE code = %s AND niveau <> 'departement'",
            (code,),
        ).fetchone()


async def test_tracer_a_merged_commune_reaches_its_current_commune_through_the_pipeline(
    env, api, monkeypatch, tmp_path
):
    # Before: the former code is an orphan of the map, its sales apart.
    assert vue(env, ANCIENNE, "n_5ans", "a_contour") == (3, False)
    assert vue(env, HOTE, "n_5ans") == (2,)
    source = servir(monkeypatch, tmp_path, *FUSION_SIMPLE)

    # Outside the loop of the test: the pipeline runs its own download loop.
    result = await asyncio.to_thread(importer)

    assert result.success, result.error
    with psycopg.connect(env) as conn:
        assert conn.execute(
            "SELECT status FROM etl_runs WHERE dataset_name = 'cog_passage' "
            "ORDER BY id DESC LIMIT 1"
        ).fetchone() == ("success",)
        assert conn.execute(
            "SELECT status FROM etl_publications WHERE dataset_name = 'cog_passage' "
            "ORDER BY id DESC LIMIT 1"
        ).fetchone() == ("published",)
        assert conn.execute(
            "SELECT code_ancien, code_actuel, chemin, motif, nom_ancien, "
            "date_evenement, millesime FROM cog_passage_communes ORDER BY 1"
        ).fetchall() == [
            (HOTE, HOTE, [], None, None, None, 2026),
            (ANCIENNE, HOTE, [HOTE], None, "Ancienne A", date(2024, 1, 1), 2026),
        ]
    (record,) = sorted(
        (Path(settings.source_archive_dir) / "cog_passage" / "runs").glob("*.json")
    )
    contenu = json.loads(record.read_text("utf-8"))
    assert contenu["source_period_label"] == "2026"
    (fichier,) = contenu["files"]
    assert fichier["sha256"] == hashlib.sha256(source.read_bytes()).hexdigest()

    # The chain was rebuilt: the former code has no row, its sales are the
    # host's, and the pointer says so.
    assert vue(env, ANCIENNE, "code") is None
    assert vue(env, HOTE, "n_5ans", "n_rattaches_5ans") == (5, 3)
    reponse = await api.get(POINTEUR)
    assert reponse.status_code == 200, reponse.text
    servi = reponse.json()["donnees"]
    rattachements = servi["rattachements"]
    assert rattachements["codes"] == 1
    assert rattachements["ventes_5ans"] == 3
    assert rattachements["millesime"] == 2026
    assert [(r["code_ancien"], r["code_actuel"]) for r in rattachements["liste"]] == [
        (ANCIENNE, HOTE)
    ]
    assert ANCIENNE not in {orphelin["code"] for orphelin in servi["orphelins"]}


# --- Refusals: nothing published, production unchanged (T-04.11-43) ---------------


def etat_publie(dsn: str) -> tuple:
    """The published passage and the latest publication of cog_passage."""
    with psycopg.connect(dsn) as conn:
        table = conn.execute(
            "SELECT * FROM cog_passage_communes ORDER BY code_ancien"
        ).fetchall()
        publication = conn.execute(
            "SELECT max(id) FROM etl_publications WHERE dataset_name = 'cog_passage' "
            "AND status = 'published'"
        ).fetchone()
        vue_carte = conn.execute(
            "SELECT code, niveau, n_5ans FROM v_carte_valeurs ORDER BY 1, 2"
        ).fetchall()
    return table, publication, vue_carte


def dernier_run(dsn: str) -> tuple:
    with psycopg.connect(dsn) as conn:
        return conn.execute(
            "SELECT status FROM etl_runs WHERE dataset_name = 'cog_passage' "
            "ORDER BY id DESC LIMIT 1"
        ).fetchone()


@pytest.mark.parametrize(
    "lignes",
    [
        # A kind of event outside the closed list.
        (ligne("99", "2024-01-01", "44902", HOTE, "Ancienne B"),),
        # An event after the date of the millesime.
        (ligne("31", "2026-02-01", "44902", HOTE, "Ancienne B"),),
    ],
    ids=["mod", "date"],
)
def test_a_file_outside_the_closed_lists_publishes_nothing(
    env, monkeypatch, tmp_path, lignes
):
    avant = etat_publie(env)
    servir(monkeypatch, tmp_path, *FUSION_SIMPLE, *lignes)

    result = importer()

    assert not result.success
    assert "fichier refusé" in result.error
    assert dernier_run(env) == ("failed",)
    assert etat_publie(env) == avant


def test_fewer_codes_than_the_floor_publishes_nothing(env, monkeypatch, tmp_path):
    avant = etat_publie(env)
    monkeypatch.setattr(config, "MIN_CODES", 3)
    servir(monkeypatch, tmp_path, *FUSION_SIMPLE)

    result = importer()

    assert not result.success
    assert "GATE-01" in result.error
    assert etat_publie(env) == avant


def test_a_download_failed_after_every_attempt_publishes_nothing(env, monkeypatch):
    avant = etat_publie(env)
    demande = httpx.Request("GET", config.DOWNLOAD_URL)

    async def indisponible(_client, url, output_path, **_kwargs):
        raise httpx.HTTPStatusError(
            "503", request=demande, response=httpx.Response(503, request=demande)
        )

    monkeypatch.setattr(module_pipeline, "streaming_download", indisponible)
    monkeypatch.setattr(module_pipeline, "ATTENTE", wait_none())

    result = importer()

    assert not result.success
    assert dernier_run(env) == ("failed",)
    assert etat_publie(env) == avant
