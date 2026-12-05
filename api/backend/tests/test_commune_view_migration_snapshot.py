"""The latest snapshot migration carries the application DDL of the chain.

Migrations cannot import ``app.commune.matview_ddl`` (migrations never import
app code, tests/test_migrations_never_import_app.py): each one that changes
the chain ships a frozen copy (098, 106 for plan 04.1-16, 111 for plan 04.7-09,
112 for plan 04.7-10, 115 for the yearly price series, 117 for the national
map, 118 for the passage of the INSEE codes on the map).
This test keeps the latest copy and the application DDL equal, so a migrated
base and a rebuilt one never serve different values again (KI-D4, plan 02-09).
"""

import importlib.util
import re
from pathlib import Path
from typing import get_args

import pytest

from app.carte.schemas import MotifOrphelin
from app.commune import matview_ddl
from app.commune.matview_ddl import (
    CARTE_CONTOURS_VIEW,
    CARTE_VALEURS_VIEW,
    COMMUNE_VIEW_NAMES,
    carte_statements,
    commune_synthese_statements,
)
from app.etl_cog.config import MOTIFS_RESOLVEUR, PASSAGE_TABLE

pytestmark = pytest.mark.unit

MIGRATION = (
    Path(__file__).resolve().parents[1]
    / "migrations"
    / "versions"
    / "118_carte_passage_cog.py"
)
# The latest snapshot migration: its frozen chain is the application DDL.
LATEST = MIGRATION.with_name("120_synthese_cog_courant.py")
_NEW_MIGRATION = (
    "The application DDL of the commune view chain "
    "(app/commune/matview_ddl.py) differs from the frozen copy of migration "
    "120. Every change of that DDL needs a NEW migration shipping the new "
    "snapshot (see the matview_ddl.py docstring); never edit 098, 106, 111, "
    "112, 115, 117, 118 nor 120 once it left its branch."
)
# The statements of the view of values in the map: its DROP, CREATE, index.
_VALEURS = slice(0, 3)


def _module(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _migration():
    return _module(MIGRATION, "migration_snapshot")


def _migration_117():
    return _module(MIGRATION.with_name("117_carte_nationale.py"), "m117")


def _latest():
    return _module(LATEST, "migration_latest")


def test_frozen_statements_equal_the_application_ddl():
    frozen = _latest().STATEMENTS
    assert tuple(commune_synthese_statements()) == frozen, _NEW_MIGRATION


def test_frozen_view_names_equal_the_application_chain():
    assert _latest().VIEW_NAMES == COMMUNE_VIEW_NAMES, _NEW_MIGRATION
    assert _latest().VIEW_NAMES == _migration().VIEW_NAMES
    assert COMMUNE_VIEW_NAMES[-2:] == (CARTE_VALEURS_VIEW, CARTE_CONTOURS_VIEW)
    # No view added nor removed since 117.
    assert _migration().VIEW_NAMES == _migration_117().VIEW_NAMES


def test_frozen_publication_lock_equals_the_application_lock():
    # WR-06: 098 takes the commune publication lock under a copied literal.
    from app.commune.dependencies import PUBLICATION_LOCK_ID

    assert _latest().PUBLICATION_LOCK_ID == PUBLICATION_LOCK_ID
    assert _migration().PUBLICATION_LOCK_ID == PUBLICATION_LOCK_ID, (
        "migration 118 must lock the commune publication lock "
        "(app.commune.dependencies.PUBLICATION_LOCK_ID)"
    )


def test_only_the_view_of_values_differs_from_migration_117():
    """``v_carte_contours`` and every other view are those of 117, text for
    text: the version of the contours and the keys of the tiles stay."""
    avant, apres = _migration_117().STATEMENTS, _migration().STATEMENTS
    assert len(avant) == len(apres)
    differents = [
        index for index, (a, b) in enumerate(zip(avant, apres, strict=True)) if a != b
    ]
    assert len(differents) == 1
    (index,) = differents
    assert apres[index] == _latest().STATEMENTS[index]
    assert (
        apres[index]
        .lstrip()
        .startswith(f"CREATE MATERIALIZED VIEW {CARTE_VALEURS_VIEW} AS")
    )


def test_the_upgrade_rebuilds_the_view_of_values_only():
    valeurs = _migration().VALEURS_STATEMENTS
    assert tuple(carte_statements()[_VALEURS]) == valeurs
    assert valeurs == (
        f"DROP MATERIALIZED VIEW IF EXISTS {CARTE_VALEURS_VIEW}",
        matview_ddl.CARTE_VALEURS_CREATE_SQL,
        "CREATE UNIQUE INDEX idx_carte_valeurs_code_niveau "
        f"ON {CARTE_VALEURS_VIEW} (code, niveau)",
    )
    assert _migration().down_revision == "117_carte_nationale"
    assert _migration().revision == "118_carte_passage_cog"


class _Recorder:
    """``op`` and its bind: every statement a migration sends, in order."""

    def __init__(self) -> None:
        self.sent: list[str] = []

    def execute(self, statement) -> None:
        self.sent.append(str(statement))

    def get_bind(self) -> "_Recorder":
        return self

    def exec_driver_sql(self, statement, *_parameters) -> None:
        self.sent.append(statement)


def _sent(migration, step) -> list[str]:
    """Statements *step* (a function of *migration*) sends to the database."""
    recorder = _Recorder()
    migration.op = recorder
    step()
    return recorder.sent


def _locked(migration, *statements: str) -> list[str]:
    from app.commune.dependencies import PUBLICATION_LOCK_ID

    return [
        migration.LOCK_TIMEOUT,
        f"SELECT pg_advisory_xact_lock({PUBLICATION_LOCK_ID})",
        *statements,
    ]


def test_upgrade_sends_the_lock_the_table_then_the_view_of_values():
    migration = _migration()
    assert _sent(migration, migration.upgrade) == _locked(
        migration, *migration.PASSAGE_TABLE_SQL, *carte_statements()[_VALEURS]
    )


def test_the_table_is_the_one_the_view_reads():
    table, index = _migration().PASSAGE_TABLE_SQL
    assert table.lstrip().startswith(f"CREATE TABLE {PASSAGE_TABLE} (")
    assert re.search(
        rf"\b(?:FROM|JOIN)\s+{PASSAGE_TABLE}\b", matview_ddl.CARTE_VALEURS_CREATE_SQL
    )
    assert index == (
        f"CREATE INDEX idx_{PASSAGE_TABLE}_code_actuel ON {PASSAGE_TABLE} (code_actuel)"
    )


def test_downgrade_drops_the_view_and_the_tables_then_rebuilds_117():
    migration = _migration()
    assert _sent(migration, migration.downgrade) == _locked(
        migration,
        # The publications of the passage go with its table: one naming a
        # dropped table is never re-anchored after a restore (review of 118).
        "DELETE FROM etl_publications WHERE dataset_name = 'cog_passage'",
        f"DROP MATERIALIZED VIEW IF EXISTS {CARTE_VALEURS_VIEW}",
        f"DROP TABLE IF EXISTS {PASSAGE_TABLE}_staging",
        f"DROP TABLE IF EXISTS {PASSAGE_TABLE}_old",
        f"DROP TABLE IF EXISTS {PASSAGE_TABLE}",
        *_migration_117().CARTE_STATEMENTS[_VALEURS],
    )


def test_no_statement_of_the_migration_holds_a_percent_sign():
    # exec_driver_sql hands the statement to psycopg with an empty parameter
    # mapping: a percent sign is read as a placeholder and the upgrade fails
    # (``LIKE '97%'``, seen on 2026-11-15 in plan 04.11-02).
    migration = _migration()
    sent = _sent(migration, migration.upgrade) + _sent(migration, migration.downgrade)
    assert not [s for s in sent if "%" in s]


def test_120_changes_the_synthese_and_the_yearly_series_only():
    """D1: every other view is that of 118, text for text."""
    avant, apres = _migration().STATEMENTS, _latest().STATEMENTS
    assert len(avant) == len(apres)
    differents = {
        b.lstrip().split(" AS")[0] for a, b in zip(avant, apres, strict=True) if a != b
    }
    assert differents == {
        "CREATE MATERIALIZED VIEW v_commune_synthese",
        "CREATE MATERIALIZED VIEW v_commune_dvf_annuel",
    }
    assert _latest().down_revision == "119_recherche_rayon"
    assert _latest().revision == "120_synthese_cog_courant"


def test_120_upgrade_rebuilds_both_views_and_downgrade_restores_118():
    latest = _latest()
    synthese = matview_ddl.CREATE_SQL
    attendus = [
        matview_ddl.DROP_SQL,
        synthese,
        *matview_ddl.INDEX_SQLS,
        *matview_ddl.annuel_statements(),
    ]
    assert _sent(latest, latest.upgrade) == _locked(latest, *attendus)
    avant = _migration().STATEMENTS
    restaures = _sent(latest, latest.downgrade)
    assert restaures[:2] == _locked(latest)[:2]
    assert restaures[2] == matview_ddl.DROP_SQL
    assert all(s in avant for s in restaures[2:])
    assert len(restaures) == len(attendus) + 2
    assert not [s for s in restaures if "%" in s]
    assert not [s for s in _sent(latest, latest.upgrade) if "%" in s]


def test_the_map_views_read_the_tables_never_a_view():
    # One definition of « this code has a contour » (D-06): the values and the
    # contours read the same fragment; neither reads a view of the chain, so the
    # CASCADE at its head never reaches them.
    contours = matview_ddl.CARTE_CONTOURS_CREATE_SQL
    valeurs = matview_ddl.CARTE_VALEURS_CREATE_SQL
    assert matview_ddl._CARTE_REFERENTIEL in contours
    assert matview_ddl._CARTE_REFERENTIEL in valeurs
    assert not re.search(r"\b(?:FROM|JOIN)\s+v_", contours)
    assert not re.search(r"\b(?:FROM|JOIN)\s+v_", valeurs)
    assert contours.rstrip().endswith("WITH DATA")


def test_the_reasons_of_the_view_are_the_closed_list_of_the_contract():
    assert get_args(MotifOrphelin) == matview_ddl.MOTIFS_ORPHELIN
    assert set(MOTIFS_RESOLVEUR) <= set(matview_ddl.MOTIFS_ORPHELIN)
    for motif in matview_ddl.MOTIFS_ORPHELIN:
        assert f"'{motif}'" in matview_ddl.CARTE_VALEURS_CREATE_SQL


_MESURES = (
    Path(__file__).resolve().parents[3]
    / ".planning"
    / "phases"
    / "04.11-carte-nationale"
    / "04.11-MESURES.md"
)


@pytest.mark.skipif(not _MESURES.exists(), reason="internal tracking not shipped")
@pytest.mark.parametrize(
    "nom",
    ["TOLERANCE_Z5_9", "TOLERANCE_Z10_11", "TOLERANCE_Z12_13", "TOLERANCE_IMAGE_M"],
)
def test_the_tolerances_are_the_measured_ones(nom):
    # Plan 04.11-01 measured them on the national base; the view uses them.
    lignes = dict(
        ligne.split("=", 1)
        for ligne in _MESURES.read_text(encoding="utf-8").splitlines()
        if re.fullmatch(r"[A-Z0-9_]+=\S+", ligne)
    )
    assert float(lignes[nom]) == getattr(matview_ddl, nom)
