"""04.11-13: the downgrade of migration 118 leaves no publication it cannot anchor.

A publication of ``cog_passage`` names ``cog_passage_communes`` in its
``relation_oids``. The downgrade drops that table: a publication left behind
would make the re-anchoring of a restore (``infra/public/public-reanchor.sql``)
count it STALE forever, and ``public-db-restore.sh`` stop (review of 118,
2026-11-16). The check below is the second statement of that file.
"""

from pathlib import Path

import psycopg
import pytest
from alembic import command
from alembic.config import Config

from app.config import settings
from tests.integration.test_carte_nationale_contract import publier

pytestmark = pytest.mark.destructive

BACKEND = Path(__file__).resolve().parents[2]
REANCHOR = BACKEND.parents[1] / "infra" / "public" / "public-reanchor.sql"
STALE = """
    WITH latest AS (
      SELECT DISTINCT ON (dataset_name) * FROM etl_publications
      ORDER BY dataset_name, id DESC
    )
    SELECT count(*) FROM latest p, jsonb_each_text(p.relation_oids) r(n, o)
    WHERE p.status = 'published' AND to_regclass(r.n)::oid IS DISTINCT FROM r.o::oid
"""


def _alembic(dsn: str, action, revision: str) -> None:
    with pytest.MonkeyPatch.context() as context:
        context.setenv("DATABASE_URL", dsn)
        context.setattr(settings, "database_url", dsn)
        cfg = Config()
        cfg.set_main_option("script_location", str(BACKEND / "migrations"))
        cfg.set_main_option("sqlalchemy.url", dsn)
        action(cfg, revision)


def _compte(dsn: str, sql: str, *args) -> int:
    with psycopg.connect(dsn) as conn:
        return conn.execute(sql, args).fetchone()[0]


def test_the_check_is_the_one_of_the_reanchoring():
    # The STALE count of this test is the one the restore script reads.
    assert "to_regclass(r.n)::oid IS DISTINCT FROM r.o::oid" in REANCHOR.read_text(
        "utf-8"
    )


def test_a_downgrade_of_118_leaves_no_publication_of_the_passage(isolated_pg_dsn):
    _alembic(isolated_pg_dsn, command.upgrade, "head")
    publier(isolated_pg_dsn, "cog_passage", "cog_passage_communes")
    publier(isolated_pg_dsn, "dvf", "mutations_grain")
    assert _compte(isolated_pg_dsn, STALE) == 0

    _alembic(isolated_pg_dsn, command.downgrade, "117_carte_nationale")

    assert (
        _compte(
            isolated_pg_dsn,
            "SELECT count(*) FROM etl_publications WHERE dataset_name = %s",
            "cog_passage",
        )
        == 0
    )
    assert _compte(isolated_pg_dsn, STALE) == 0
    # Only the passage goes: the publication of another source stays.
    assert (
        _compte(
            isolated_pg_dsn,
            "SELECT count(*) FROM etl_publications WHERE dataset_name = %s",
            "dvf",
        )
        == 1
    )
    _alembic(isolated_pg_dsn, command.upgrade, "head")
