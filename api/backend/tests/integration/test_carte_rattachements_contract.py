"""04.11-13: former codes of merged communes on the national map (D-23).

One synthetic base in three states, read in order by a module fixture:

1. the view of migration 117 on the seeded tables;
2. the view of 118 with the passage of the INSEE codes empty (the state of a
   base just migrated): the same counts and medians, every orphan
   ``passage_non_charge``;
3. the passage loaded (a synthetic file of events, read and resolved by the
   pipeline's functions) and the chain rebuilt.

Cases, all with synthetic codes: a simple merger (44901), a chain of two
mergers (44911, 44912), a new commune with a delegated commune of the same code
(44921), a restoration on the chain (44931), a commune of today outside the
referential (44941), a code without passage (44951), a code of the census
only (44961), a referential one millesime late (44971: the last commune drawn
is kept), a passage towards Paris whole (44981), and a host whose median
comes from the union of its sales (44004, 44991). The latest sale is a 30 June
2026: the closed years are 2021 to 2025, the twelve months start on 30 June
2025.

Run via the wrapper script, never directly:
    pwsh -NoProfile -Command "& ./scripts/test-postgis.ps1 -Paths
        tests/integration/test_carte_rattachements_contract.py; exit $LASTEXITCODE"
"""

from __future__ import annotations

import importlib.util
from collections.abc import AsyncIterator
from datetime import date
from pathlib import Path
from statistics import median

import httpx
import psycopg
import pytest
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.carte import contours as module_contours
from app.carte import nationale
from app.carte.router import carte_router
from app.common.exceptions import register_exception_handlers
from app.commune.matview_ddl import recreate_commune_synthese
from app.database import get_db
from app.etl_cog import config
from app.etl_cog.passage import lire_fichier, resolve_passages
from app.rate_limit import _bucket_windows, _buckets
from tests.integration.instance_scope_fixture import install_scope_at
from tests.integration.test_adresse_ventes_contract import migrate
from tests.integration.test_carte_nationale_contract import (
    _document,
    _vente,
    publier,
)

pytestmark = pytest.mark.destructive

BACKEND = Path(__file__).resolve().parents[2]
SQUARE = "ST_Multi(ST_SetSRID(ST_MakeEnvelope(-1.6, 47.2, -1.5, 47.3), 4326))"
POINTEUR = "/v1/carte/nationale/generation"
ENTETE = ",".join(config.EXPECTED_COLUMNS)

# Communes of the referential (drawn).
HOTE_A, HOTE_B, NOUVELLE, HOTE_MEDIANE, EN_RETARD = (
    "44001",
    "44002",
    "44003",
    "44004",
    "44005",
)
# Former codes, without contour.
FUSION = "44901"
CHAINE_1, CHAINE_2 = "44911", "44912"
DELEGUEE = "44921"
RETABLIE = "44931"
HORS_REFERENTIEL = "44941"
# Current for the INSEE (a change of name only), but not drawn by the map.
ACTUEL_NON_DESSINE = "44945"
SANS_PASSAGE = "44951"
RECENSEMENT_SEUL = "44961"
RETARD = "44971"
VERS_PARIS = "44981"
ANCIENNE_MEDIANE = "44991"

RATTACHES = {
    FUSION: HOTE_A,
    CHAINE_1: HOTE_B,
    CHAINE_2: HOTE_B,
    DELEGUEE: NOUVELLE,
    RECENSEMENT_SEUL: HOTE_A,
    RETARD: EN_RETARD,
    ANCIENNE_MEDIANE: HOTE_MEDIANE,
}
ORPHELINS_RESTANTS = {
    RETABLIE: "scission_ou_retablissement",
    HORS_REFERENTIEL: "hors_referentiel",
    ACTUEL_NON_DESSINE: "hors_referentiel",
    SANS_PASSAGE: "sans_passage",
    VERS_PARIS: "hors_referentiel",
}

# Price per m2 of the host of the median (two sales) and of its former code
# (four): 6 sales, median of the union 3050, mean of the medians 2100.
PRIX_HOTE = (1000, 1100)
PRIX_ANCIENNE = (3000, 3100, 3200, 3300)
MEDIANE_REUNION = 3050


def ligne(
    mod: str, jour: str, av: str, ap: str, typecom_av="COM", typecom_ap="COM"
) -> str:
    def cote(typecom: str, code: str) -> list[str]:
        return [typecom, code, "0", f"LIEU {code}", f"Lieu {code}", f"Lieu {code}"]

    return ",".join([mod, jour, *cote(typecom_av, av), *cote(typecom_ap, ap)])


EVENEMENTS = (
    # Simple merger.
    ligne("31", "2024-01-01", FUSION, HOTE_A),
    ligne("31", "2024-01-01", HOTE_A, HOTE_A),
    # Chain of two mergers.
    ligne("31", "2016-01-01", CHAINE_1, CHAINE_2),
    ligne("31", "2016-01-01", CHAINE_2, CHAINE_2),
    ligne("31", "2019-01-01", CHAINE_2, HOTE_B),
    ligne("31", "2019-01-01", HOTE_B, HOTE_B),
    # New commune: the delegated commune keeps the code of the former one.
    ligne("32", "2019-01-01", DELEGUEE, NOUVELLE),
    ligne("32", "2019-01-01", DELEGUEE, DELEGUEE, typecom_ap="COMD"),
    ligne("32", "2019-01-01", NOUVELLE, NOUVELLE),
    ligne("32", "2019-01-01", NOUVELLE, NOUVELLE, typecom_ap="COMD"),
    # A merger into 44932, then a restoration out of it (the host 44932 is
    # not drawn: nothing would be attached anyway, the reason must say why).
    ligne("31", "2016-01-01", RETABLIE, "44932"),
    ligne("31", "2016-01-01", "44932", "44932"),
    ligne("21", "2020-01-01", "44932", "44933"),
    ligne("21", "2020-01-01", "44932", "44932"),
    # A change of departement towards a code outside the referential.
    ligne("41", "2022-01-01", HORS_REFERENTIEL, "85941"),
    # A code still current, only renamed: no path, and no contour either.
    ligne("10", "2021-01-01", ACTUEL_NON_DESSINE, ACTUEL_NON_DESSINE),
    # The census only.
    ligne("31", "2024-01-01", RECENSEMENT_SEUL, HOTE_A),
    # A referential one millesime late: 44005 merged into 44006 on the date of
    # the millesime, 44006 not drawn yet.
    ligne("31", "2020-01-01", RETARD, EN_RETARD),
    ligne("31", "2020-01-01", EN_RETARD, EN_RETARD),
    ligne("32", "2026-01-01", EN_RETARD, "44006"),
    ligne("32", "2026-01-01", EN_RETARD, EN_RETARD, typecom_ap="COMD"),
    # Towards Paris whole: never a target.
    ligne("31", "2019-01-01", VERS_PARIS, "75056"),
    # The host of the median.
    ligne("31", "2023-01-01", ANCIENNE_MEDIANE, HOTE_MEDIANE),
    ligne("31", "2023-01-01", HOTE_MEDIANE, HOTE_MEDIANE),
)


def _referentiel(conn) -> None:
    for code, nom in (("44", "Département A"), ("75", "Département P")):
        conn.execute(
            "INSERT INTO geo_departements (code, nom, geometry) "
            f"VALUES (%s, %s, {SQUARE})",
            (code, nom),
        )
    for code, dept in (
        (HOTE_A, "44"),
        (HOTE_B, "44"),
        (NOUVELLE, "44"),
        (HOTE_MEDIANE, "44"),
        (EN_RETARD, "44"),
        ("75056", "75"),
    ):
        conn.execute(
            "INSERT INTO geo_communes (code, nom, departement_code, geometry) "
            f"VALUES (%s, %s, %s, {SQUARE})",
            (code, f"Commune {code}", dept),
        )
    for code in ("75101", "75102"):
        conn.execute(
            "INSERT INTO geo_arrondissements (code, nom, departement_code, "
            f"commune_code, geometry) VALUES (%s, %s, '75', '75056', {SQUARE})",
            (code, f"Arrondissement {code}"),
        )
    for code in (HOTE_A, FUSION, RECENSEMENT_SEUL, "75056"):
        conn.execute(
            "INSERT INTO demographie (code_insee, nom_commune, code_departement, "
            "population, annee) VALUES (%s, %s, %s, 1000, 2022)",
            (code, f"Recensement {code}", code[:2]),
        )


def _ventes(conn) -> None:
    # This fixture compares migrations 117/118 and the current view over
    # five whole years. Bound the delivery at both ends: the off-plan sale
    # supplies the lower bound without adding any sale to the statistics.
    _vente(conn, "DEBUT-VEFA", HOTE_A, 2500, date(2021, 1, 1), vefa=True)
    _vente(conn, "DERNIERE", HOTE_A, 2500, date(2026, 6, 30))
    ventes = {
        HOTE_A: 3,
        FUSION: 2,
        CHAINE_1: 1,
        CHAINE_2: 1,
        DELEGUEE: 1,
        RETABLIE: 1,
        HORS_REFERENTIEL: 1,
        ACTUEL_NON_DESSINE: 1,
        SANS_PASSAGE: 1,
        RETARD: 1,
        VERS_PARIS: 1,
        "75101": 2,
        "75102": 3,
    }
    for code, nombre in ventes.items():
        for index in range(nombre):
            # In the closed years and in the twelve months.
            _vente(conn, f"{code}-{index}", code, 2000, date(2025, 9, 1 + index))
    for index, prix in enumerate(PRIX_HOTE):
        _vente(conn, f"HM-{index}", HOTE_MEDIANE, prix, date(2025, 9, 1))
    for index, prix in enumerate(PRIX_ANCIENNE):
        _vente(conn, f"AM-{index}", ANCIENNE_MEDIANE, prix, date(2025, 9, 1))


def _documents(conn) -> None:
    # DPE: the host 20 of known class (5 F), its former code 15 (6 G): the
    # share appears on the union (35 >= 30).
    for index, etiquette in enumerate(["C"] * 15 + ["F"] * 5):
        _document(conn, f"DH-{index}", HOTE_MEDIANE, etiquette, date(2024, 1, 1))
    for index, etiquette in enumerate(["D"] * 9 + ["G"] * 6):
        _document(conn, f"DA-{index}", ANCIENNE_MEDIANE, etiquette, date(2024, 1, 1))
    for index in range(3):
        _document(conn, f"DF-{index}", FUSION, "E", date(2024, 1, 1))
    _document(conn, "DF-X", FUSION, None, date(2024, 1, 1))


def _migration(nom: str):
    path = BACKEND / "migrations" / "versions" / nom
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _lignes(conn) -> dict[tuple[str, str], dict]:
    curseur = conn.execute("SELECT * FROM v_carte_valeurs ORDER BY code, niveau")
    noms = [colonne.name for colonne in curseur.description]
    return {
        (ligne[0], ligne[1]): dict(zip(noms, ligne, strict=True))
        for ligne in curseur.fetchall()
    }


def charger(conn, tmp_path: Path) -> None:
    """The passage of the synthetic file, as the pipeline loads it."""
    fichier = tmp_path / "v_mvt_commune.csv"
    fichier.write_text("\n".join([ENTETE, *EVENEMENTS]) + "\n", encoding="utf-8")
    for r in resolve_passages(lire_fichier(fichier)):
        conn.execute(
            f"INSERT INTO {config.PASSAGE_TABLE} (code_ancien, code_actuel, chemin, "
            "motif, nom_ancien, date_evenement, millesime) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s)",
            (
                r.code_ancien,
                r.code_actuel,
                list(r.chemin),
                r.motif,
                r.nom_ancien,
                r.date_evenement,
                config.MILLESIME,
            ),
        )
    recreate_commune_synthese(conn)


@pytest.fixture(scope="module")
def etats(isolated_pg_dsn, tmp_path_factory):
    migrate(isolated_pg_dsn)
    with psycopg.connect(isolated_pg_dsn, autocommit=True) as conn:
        _referentiel(conn)
        _ventes(conn)
        _documents(conn)
        recreate_commune_synthese(conn)
        for statement in _migration("117_carte_nationale.py").CARTE_STATEMENTS[:3]:
            conn.execute(statement)
        avant_117 = _lignes(conn)
        for statement in _migration("118_carte_passage_cog.py").VALEURS_STATEMENTS:
            conn.execute(statement)
        vide = _lignes(conn)
        charger(conn, tmp_path_factory.mktemp("cog"))
        charge = _lignes(conn)
    publier(isolated_pg_dsn, "dvf", "mutations_grain")
    publier(isolated_pg_dsn, "dpe", "diagnostics_dpe")
    install_scope_at(isolated_pg_dsn, ("dvf", "dpe", "demographie"), ("44", "75"))
    return {"117": avant_117, "vide": vide, "charge": charge, "dsn": isolated_pg_dsn}


def _vider() -> None:
    _buckets.clear()
    _bucket_windows.clear()
    nationale.CACHE.clear()
    nationale.EN_COURS.clear()
    module_contours.CACHE.clear()
    module_contours.EN_COURS.clear()


@pytest.fixture
async def api(etats) -> AsyncIterator[httpx.AsyncClient]:
    dsn = etats["dsn"]
    engine = create_async_engine(dsn.replace("postgresql://", "postgresql+asyncpg://"))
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


async def lire_pointeur(api: httpx.AsyncClient) -> dict:
    reponse = await api.get(POINTEUR)
    assert reponse.status_code == 200, reponse.text
    return reponse.json()["donnees"]


@pytest.fixture
async def pointeur(api) -> dict:
    return await lire_pointeur(api)


async def lire_fichier_servi(api: httpx.AsyncClient, periode: str) -> dict:
    """The rows of the served file of *periode*, by (code, niveau)."""
    generation = (await lire_pointeur(api))["generation"]
    reponse = await api.get(f"/v1/carte/nationale/valeurs/{generation}/{periode}.json")
    assert reponse.status_code == 200, reponse.text
    donnees = reponse.json()["donnees"]
    return {
        (ligne[0], ligne[1]): dict(zip(donnees["colonnes"], ligne, strict=True))
        for ligne in donnees["lignes"]
    }


def _orphelins(lignes: dict) -> dict[str, str | None]:
    return {
        code: ligne["motif_orphelin"]
        for (code, niveau), ligne in lignes.items()
        if not ligne["a_contour"] and niveau != "commune_plm"
    }


def _communes(lignes: dict) -> dict:
    return {
        cle: ligne
        for cle, ligne in lignes.items()
        if ligne["niveau"] in ("commune", "arrondissement")
    }


# --- Passage empty: the view of 117, every orphan said not loaded -----------------


def test_an_empty_passage_serves_the_counts_and_medians_of_117(etats):
    avant, vide = etats["117"], etats["vide"]
    assert set(vide) == set(avant)
    for cle, ligne in avant.items():
        for colonne, valeur in ligne.items():
            assert vide[cle][colonne] == valeur, (cle, colonne)
    for ligne in vide.values():
        assert (ligne["n_rattaches_5ans"], ligne["n_rattaches_12m"]) == (0, 0)
        assert (ligne["n_rattaches_dpe"], ligne["rattachements"]) == (0, None)
        assert ligne["millesime_cog"] is None


def test_comparison_uses_the_same_closed_years_before_and_after_attachment(etats):
    for version in ("117", "vide", "charge"):
        assert {
            (row["debut_5ans"], row["fin_5ans"]) for row in etats[version].values()
        } == {(date(2021, 1, 1), date(2025, 12, 31))}


def test_an_empty_passage_says_why_for_every_orphan(etats):
    orphelins = _orphelins(etats["vide"])
    assert set(orphelins) == set(RATTACHES) | set(ORPHELINS_RESTANTS)
    assert set(orphelins.values()) == {"passage_non_charge"}


# --- Passage loaded: attached, counted once, reasons ------------------------------


def test_a_former_code_is_attached_to_its_commune_of_today(etats):
    charge = etats["charge"]
    for ancien in RATTACHES:
        assert (ancien, "commune") not in charge, ancien
    hote = charge[(HOTE_A, "commune")]
    # Three own sales, the latest one, two of the simple merger.
    assert (hote["n_5ans"], hote["n_rattaches_5ans"]) == (5, 2)
    assert (hote["n_12m"], hote["n_rattaches_12m"]) == (6, 2)
    assert [r["code_ancien"] for r in hote["rattachements"]] == [
        FUSION,
        RECENSEMENT_SEUL,
    ]
    assert charge[(HOTE_B, "commune")]["n_5ans"] == 2
    assert charge[(NOUVELLE, "commune")]["n_5ans"] == 1
    # The referential one millesime late: the last commune drawn.
    assert charge[(EN_RETARD, "commune")]["n_rattaches_5ans"] == 1


def test_each_remaining_orphan_has_its_reason(etats):
    assert _orphelins(etats["charge"]) == ORPHELINS_RESTANTS
    assert {
        etats["charge"][(code, "commune")]["millesime_cog"]
        for code in ORPHELINS_RESTANTS
    } == {config.MILLESIME}


def test_orphans_before_are_the_attached_and_the_orphans_after(etats):
    avant = set(_orphelins(etats["vide"]))
    apres = set(_orphelins(etats["charge"]))
    assert avant == set(RATTACHES) | apres
    assert not set(RATTACHES) & apres


@pytest.mark.parametrize("colonne", ["n_5ans", "n_12m", "n_dpe"])
def test_no_sale_nor_document_is_lost_or_counted_twice(etats, colonne):
    vide, charge = _communes(etats["vide"]), _communes(etats["charge"])
    assert sum(ligne[colonne] for ligne in charge.values()) == sum(
        ligne[colonne] for ligne in vide.values()
    )


@pytest.mark.parametrize(
    ("colonne", "rattachee"), [("n_5ans", 2 + 1 + 1 + 1 + 1 + 4), ("n_dpe", 3 + 15)]
)
def test_the_departement_grows_by_exactly_what_was_attached(etats, colonne, rattachee):
    avant = etats["vide"][("44", "departement")]
    apres = etats["charge"][("44", "departement")]
    assert apres[colonne] - avant[colonne] == rattachee
    assert apres[f"n_rattaches_{colonne.removeprefix('n_')}"] == rattachee


def test_the_median_of_the_host_is_the_median_of_the_union_of_the_sales(etats):
    avant = etats["vide"][(HOTE_MEDIANE, "commune")]
    apres = etats["charge"][(HOTE_MEDIANE, "commune")]
    moyenne_des_medianes = (median(PRIX_HOTE) + median(PRIX_ANCIENNE)) / 2
    assert moyenne_des_medianes != MEDIANE_REUNION
    assert (avant["n_5ans"], avant["prix_5ans"]) == (2, None)
    assert (apres["n_5ans"], apres["prix_5ans"]) == (6, MEDIANE_REUNION)
    assert (apres["n_12m"], apres["prix_12m"]) == (6, MEDIANE_REUNION)
    # DPE: 20 then 35 documents of known class, the share recomputed.
    assert (avant["n_dpe"], avant["part_fg"]) == (20, None)
    assert apres["n_dpe"] == 35
    assert float(apres["part_fg"]) == round(11 * 100 / 35, 1)


def test_no_row_for_an_attached_code_census_included(etats):
    assert (RECENSEMENT_SEUL, "commune") in etats["vide"]
    assert (RECENSEMENT_SEUL, "commune") not in etats["charge"]
    assert (FUSION, "commune") not in etats["charge"]


def test_paris_and_its_arrondissements_never_move(etats):
    for code, niveau in (
        ("75056", "commune_plm"),
        ("75101", "arrondissement"),
        ("75102", "arrondissement"),
        ("75", "departement"),
    ):
        avant = dict(etats["vide"][(code, niveau)])
        apres = dict(etats["charge"][(code, niveau)])
        avant.pop("millesime_cog")
        apres.pop("millesime_cog")
        assert apres == avant, code
    assert etats["charge"][(VERS_PARIS, "commune")]["motif_orphelin"] == (
        "hors_referentiel"
    )


async def test_the_pointer_says_what_was_attached_and_why_the_others_stay(
    pointeur,
):
    rattachements = pointeur["rattachements"]
    liste = {r["code_ancien"]: r for r in rattachements["liste"]}
    assert {code: r["code_actuel"] for code, r in liste.items()} == RATTACHES
    assert [r["code_ancien"] for r in rattachements["liste"]] == sorted(RATTACHES)
    assert rattachements["codes"] == len(RATTACHES)
    assert rattachements["ventes_5ans"] == sum(r["n_5ans"] for r in liste.values())
    assert rattachements["ventes_5ans"] == 10
    assert rattachements["dpe"] == 3 + 15
    assert rattachements["millesime"] == config.MILLESIME
    assert liste[RECENSEMENT_SEUL]["n_5ans"] == 0
    assert {o["code"]: o["motif"] for o in pointeur["orphelins"]} == ORPHELINS_RESTANTS


# --- The files, their key, their binding (task 3) ---------------------------------


@pytest.mark.parametrize(
    ("periode", "attendu"),
    [("5ans", (5, 2)), ("12m", (6, 2)), ("dpe", (3, 3))],
)
async def test_each_file_counts_what_came_from_former_codes(api, periode, attendu):
    lignes = await lire_fichier_servi(api, periode)
    hote = lignes[(HOTE_A, "commune")]
    assert (hote["n"], hote["n_rattaches"]) == attendu
    # The median host: four sales, fifteen documents from its former code.
    mediane = lignes[(HOTE_MEDIANE, "commune")]
    assert mediane["n_rattaches"] == (15 if periode == "dpe" else 4)
    # A row without former code counts zero, never null.
    assert lignes[("75101", "arrondissement")]["n_rattaches"] == 0


async def test_a_publication_of_the_passage_changes_the_key_of_every_file(api, etats):
    avant = await lire_pointeur(api)
    for periode in ("5ans", "12m", "dpe"):
        await lire_fichier_servi(api, periode)

    generation = publier(etats["dsn"], "cog_passage", config.PASSAGE_TABLE)
    apres = await lire_pointeur(api)

    assert apres["generation"] != avant["generation"]
    assert apres["rattachements"]["generation"] == generation
    for periode in ("5ans", "12m", "dpe"):
        perimee = await api.get(
            f"/v1/carte/nationale/valeurs/{avant['generation']}/{periode}.json"
        )
        assert perimee.status_code == 404
        assert perimee.json()["code"] == "generation_perimee"


async def test_a_view_bound_to_an_older_passage_is_an_outage(api, etats):
    """A swap of the passage without the rebuild of the chain: the view still
    reads the former relation, never served as the current one (I-7)."""
    cle = (await lire_pointeur(api))["generation"]
    table = config.PASSAGE_TABLE
    with psycopg.connect(etats["dsn"], autocommit=True) as conn:
        conn.execute(f"CREATE TABLE {table}_neuve (LIKE {table} INCLUDING ALL)")
        conn.execute(f"INSERT INTO {table}_neuve SELECT * FROM {table}")
        conn.execute(f"ALTER TABLE {table} RENAME TO {table}_ancienne")
        conn.execute(f"ALTER TABLE {table}_neuve RENAME TO {table}")
    try:
        _vider()
        for chemin in (POINTEUR, f"/v1/carte/nationale/valeurs/{cle}/5ans.json"):
            reponse = await api.get(chemin)
            assert reponse.status_code == 503, chemin
            assert "donnees" not in reponse.text
    finally:
        with psycopg.connect(etats["dsn"], autocommit=True) as conn:
            conn.execute(f"DROP TABLE {table}")
            conn.execute(f"ALTER TABLE {table}_ancienne RENAME TO {table}")
        _vider()
    assert (await lire_pointeur(api))["generation"] == cle
