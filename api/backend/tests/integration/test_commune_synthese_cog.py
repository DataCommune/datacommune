"""A commune page keeps its sales after the DVF recoding to the current COG (D1).

Since the dvf run 142 (KI-D7), the sales of a commune whose code changed are
stored under its code of today (``etl_dvf/codes_communes_actuels.csv``), while
the census rows (``demographie``), from which ``v_commune_synthese`` starts,
keep the code of the census. On the work base, 2026-12-05: Orée d'Anjou is
49069 in the census and 49126 in the sales; same for 12076 -> 12218, 14011 ->
14581, 69159 -> 69114. The page of the census code must read the sales of its
code of today when it is the only census commune of it, never when two census
communes merged into it (their sum is the open question Q4 of Ianis), and
never when it still has sales of its own (a base imported before the run 142).

Proven both ways the chain exists: ``reconstruction`` (the application DDL)
and ``migration`` (the frozen statements of migration 120).

    pwsh -NoProfile -Command "& ./scripts/test-postgis.ps1 -Paths
        tests/integration/test_commune_synthese_cog.py; exit $LASTEXITCODE"
"""

from __future__ import annotations

import importlib.util
from datetime import date
from pathlib import Path

import pytest
from alembic import command

from app.commune.matview_ddl import recreate_commune_synthese

# ``migrated`` (and the ``migrated_dsn`` it needs) are fixtures: imported for
# pytest, not called.
from tests.integration.test_commune_coverage_contract import (  # noqa: F401
    _migrate,
    migrated,
    migrated_dsn,
)
from tests.integration.test_commune_dvf_annuel import APPARTEMENT, MAISON, _sale

pytestmark = pytest.mark.destructive

BACKEND = Path(__file__).resolve().parents[2]
# Latest sale of the base: 1 September 2025. The 12-month window starts on
# 1 September 2024; the closed years of the series are 2020 -> 2024.
DANS_12_MOIS = date(2025, 9, 1)
ANNEE_CLOSE = date(2024, 3, 1)

# Census codes and their passage (``cog_passage_communes`` as the pipeline
# cog_passage loads it: code_ancien, code_actuel, chemin, motif).
PASSAGE = (
    # Orée d'Anjou: one census commune, recoded on 2025-01-01.
    ("49069", "49126", ["49126"], None),
    ("49040", "49126", ["49069", "49126"], None),
    ("49126", "49126", [], None),
    # A true merger after the census: two census communes, one commune of today.
    ("85901", "85903", ["85903"], None),
    ("85902", "85903", ["85903"], None),
    ("85903", "85903", [], None),
    # A census code with sales of its own and a passage (a base imported
    # before the run 142): its own sales stay.
    ("44901", "44902", ["44902"], None),
    ("44902", "44902", [], None),
    # Nantes, never recoded.
    ("44109", "44109", [], None),
    # Saint-Martin: no commune of today.
    ("97127", None, [], "sans_passage"),
)
DEMOGRAPHIE = (
    ("49069", "Orée d'Anjou", "49", 16975),
    ("85901", "Fusionnée A", "85", 1000),
    ("85902", "Fusionnée B", "85", 2000),
    ("44901", "Ancien import", "44", 3000),
    ("44109", "Nantes", "44", 320732),
    ("97127", "Saint-Martin", "97", 32000),
)


def _migration_120():
    path = BACKEND / "migrations" / "versions" / "120_synthese_cog_courant.py"
    spec = importlib.util.spec_from_file_location("migration_120", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _seed(conn) -> None:
    conn.execute(
        "TRUNCATE demographie, mutations_grain, mutations, cog_passage_communes"
    )
    for code, nom, dept, population in DEMOGRAPHIE:
        conn.execute(
            "INSERT INTO demographie (code_insee, nom_commune, code_departement, "
            "population, annee) VALUES (%s, %s, %s, %s, 2022)",
            (code, nom, dept, population),
        )
    for ancien, actuel, chemin, motif in PASSAGE:
        conn.execute(
            "INSERT INTO cog_passage_communes (code_ancien, code_actuel, chemin, "
            "motif, millesime) VALUES (%s, %s, %s, %s, 2026)",
            (ancien, actuel, chemin, motif),
        )
    # Sales under the code of today (run 142): 2000 to 2400 €/m2, median 2200.
    for index, per_m2 in enumerate((2000, 2100, 2200, 2300, 2400)):
        _sale(conn, f"OA-{index}", "49126", per_m2, DANS_12_MOIS, classe=MAISON)
        _sale(conn, f"OA-Y{index}", "49126", per_m2, ANNEE_CLOSE, classe=MAISON)
    # The merged commune of today: its sales are neither A's nor B's.
    for index in range(5):
        _sale(conn, f"FU-{index}", "85903", 1500, DANS_12_MOIS, classe=MAISON)
        _sale(conn, f"FU-Y{index}", "85903", 1500, ANNEE_CLOSE, classe=MAISON)
    # The census code that kept its own sales, and sales under its successor.
    for index in range(5):
        _sale(conn, f"AI-{index}", "44901", 1800, DANS_12_MOIS, classe=MAISON)
        _sale(conn, f"AI-Y{index}", "44901", 1800, ANNEE_CLOSE, classe=MAISON)
        _sale(conn, f"AS-{index}", "44902", 9000, DANS_12_MOIS, classe=MAISON)
        _sale(conn, f"AS-Y{index}", "44902", 9000, ANNEE_CLOSE, classe=MAISON)
    # Nantes: flats, its own code.
    for index, per_m2 in enumerate((3000, 3100, 3200, 3300, 3400)):
        _sale(conn, f"NA-{index}", "44109", per_m2, DANS_12_MOIS)
        _sale(conn, f"NA-Y{index}", "44109", per_m2, ANNEE_CLOSE)


def _build(conn, construction: str) -> None:
    if construction == "reconstruction":
        recreate_commune_synthese(conn)
    else:
        for statement in _migration_120().UPGRADE_STATEMENTS:
            conn.execute(statement)


@pytest.fixture(params=["reconstruction", "migration"])
def chaine(request, migrated):  # noqa: F811
    conn, _, _ = migrated
    _seed(conn)
    _build(conn, request.param)
    return conn


def _synthese(conn) -> dict[str, tuple]:
    return {
        row[0]: row[1:]
        for row in conn.execute(
            "SELECT code_insee, prix_m2_median, nb_mutations_12m, "
            "prix_m2_median_maison, nb_mutations_12m_maison, "
            "prix_m2_median_appartement, nb_mutations_12m_appartement, population "
            "FROM v_commune_synthese"
        )
    }


def _annuel(conn) -> dict[tuple[str, str, int], tuple[int | None, int]]:
    return {
        (code, classe, annee): (mediane, nb)
        for code, classe, annee, mediane, nb in conn.execute(
            "SELECT code_insee, classe_mutation, annee, prix_m2_median, nb_ventes "
            "FROM v_commune_dvf_annuel"
        )
    }


def test_the_census_code_reads_the_sales_of_its_code_of_today(chaine):
    synthese = _synthese(chaine)
    # 49069: the five houses of 49126 in the last 12 months, its own census.
    assert synthese["49069"] == (2200, 5, 2200, 5, None, 0, 16975)
    # The series of the trend too: never a run of true zeros for 49069.
    assert _annuel(chaine)[("49069", MAISON, 2024)] == (2200, 5)


def test_the_code_of_today_keeps_its_rows(chaine):
    # The sales of the code of today stay where they are (map, departement,
    # address fiche): the census code borrows them, nothing moves.
    assert _annuel(chaine)[("49126", MAISON, 2024)] == (2200, 5)
    # No synthese row is invented for the code of today (no census row).
    assert "49126" not in _synthese(chaine)
    assert len(_synthese(chaine)) == len(DEMOGRAPHIE)


def test_two_census_communes_merged_since_never_share_the_sales(chaine):
    synthese = _synthese(chaine)
    # Neither A nor B is the merged commune: an absence, never its price.
    assert synthese["85901"][:2] == (None, None)
    assert synthese["85902"][:2] == (None, None)
    annuel = _annuel(chaine)
    assert not [key for key in annuel if key[0] in ("85901", "85902")]


def test_a_census_code_with_sales_of_its_own_keeps_them(chaine):
    synthese = _synthese(chaine)
    assert synthese["44901"][:2] == (1800, 5)
    annuel = _annuel(chaine)
    assert annuel[("44901", MAISON, 2024)] == (1800, 5)


def test_a_commune_never_recoded_is_unchanged(chaine):
    synthese = _synthese(chaine)
    assert synthese["44109"] == (3200, 5, None, 0, 3200, 5, 320732)
    assert _annuel(chaine)[("44109", APPARTEMENT, 2024)] == (3200, 5)
    # No commune of today: an absence.
    assert synthese["97127"][:2] == (None, None)


def test_one_row_per_census_code(chaine):
    codes = [
        row[0] for row in chaine.execute("SELECT code_insee FROM v_commune_synthese")
    ]
    assert len(codes) == len(set(codes))


def test_downgrade_restores_118_and_upgrade_serves_again(migrated):  # noqa: F811
    conn, dsn, _ = migrated
    _seed(conn)
    try:
        _migrate(dsn, command.downgrade, "119_recherche_rayon")
        # The views of 118: the census code without the sales (the defect).
        assert _synthese(conn)["49069"][:2] == (None, None)
        assert not [key for key in _annuel(conn) if key[0] == "49069"]
    finally:
        _migrate(dsn, command.upgrade, "head")
    assert _synthese(conn)["49069"][:2] == (2200, 5)
    assert _annuel(conn)[("49069", MAISON, 2024)] == (2200, 5)
