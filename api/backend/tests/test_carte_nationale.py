"""04.11-02: the routes of the national map, without a database.

``GET /v1/carte/nationale/generation`` (the pointer) and
``GET /v1/carte/nationale/valeurs/{generation}/{periode}.json`` (one file of
values). What is proven here needs no PostGIS: each route spends its own
per-visitor bucket before anything else (the middleware skips ``/v1/carte/``),
an outage of the publication guard is a 503 that keeps no value and is never
stored, a stale generation is a constant 404, a bad path a constant 422, every
answer carries ``nosniff``, and a file is read once per key however many ask
for it at the same time. The guard and the readers are stubs; the session
fails on any statement.

The two served envelopes of ``contracts/carte/exemples`` are the contract
shared with the site (plan 06): each one loads into ``ReponseApi`` of its model
and comes back identical.

The readings themselves are proven on PostGIS
(``tests/integration/test_carte_nationale_contract.py``).
"""

import asyncio
import json
import re
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from fastapi import APIRouter, Depends, HTTPException
from fastapi.dependencies.utils import get_flat_dependant
from fastapi.openapi.utils import get_openapi_security_definitions
from fastapi.routing import APIRoute
from fastapi.security import APIKeyHeader
from httpx import ASGITransport, AsyncClient
from starlette.routing import Match

from app.carte import contours, nationale, router
from app.carte.schemas import (
    ContoursMetropole,
    GenerationCarte,
    TuileContours,
    ValeursCarte,
)
from app.common.schemas import ReponseApi
from app.config import settings
from app.database import get_db
from app.main import app
from app.rate_limit import _bucket_windows, _buckets
from app.scope import InstanceScope
from app.scope.dependencies import get_instance_scope

pytestmark = pytest.mark.unit

DEPOT = Path(__file__).resolve().parents[3]
EXEMPLES = DEPOT / "contracts/carte/exemples"
GABARIT_POINTEUR = "/v1/carte/nationale/generation"
GABARIT_VALEURS = "/v1/carte/nationale/valeurs/{generation}/{periode}.json"
IMMUABLE = "public, max-age=31536000, immutable"
TITRE_VALIDATION = "Erreur de validation des donnees"


def _exemple(nom: str) -> dict:
    return json.loads((EXEMPLES / nom).read_text(encoding="utf-8"))


def _generation() -> str:
    return _exemple("generation.json")["donnees"]["generation"]


def _valeurs() -> str:
    return f"/v1/carte/nationale/valeurs/{_generation()}/5ans.json"


class SessionSansLecture:
    """Any statement fails the test: these routes are proven without SQL."""

    async def execute(self, statement, params=None):
        raise AssertionError("no statement is expected in a unit test")

    async def rollback(self):
        return None


def _vider():
    _buckets.clear()
    _bucket_windows.clear()
    nationale.CACHE.clear()
    nationale.EN_COURS.clear()
    contours.CACHE.clear()
    contours.EN_COURS.clear()


@pytest.fixture(autouse=True)
def garde(monkeypatch):
    """Empty buckets and memory; the publication guard is a stub that admits."""
    _vider()
    stub = AsyncMock(return_value=None)
    monkeypatch.setattr(router, "guard_publication", stub)
    yield stub
    _vider()


@pytest.fixture(autouse=True)
def pointeur(monkeypatch):
    exemple = _exemple("generation.json")["donnees"]
    stub = AsyncMock(
        side_effect=lambda *a, **k: GenerationCarte.model_validate(exemple)
    )
    monkeypatch.setattr(nationale, "lire_pointeur", stub)
    return stub


@pytest.fixture(autouse=True)
def valeurs(monkeypatch):
    corps = (EXEMPLES / "valeurs.json").read_bytes()
    stub = AsyncMock(return_value=corps)
    monkeypatch.setattr(nationale, "lire_valeurs", stub)
    return stub


@pytest.fixture()
async def client(full_scope_loader):
    async def _db():
        yield SessionSansLecture()

    app.dependency_overrides[get_db] = _db
    # The whole catalogue is hosted; a test of the scope replaces it.
    perimetre = full_scope_loader("")
    app.dependency_overrides[get_instance_scope] = lambda: perimetre
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as c:
        yield c
    app.dependency_overrides.clear()


def _route(gabarit: str) -> APIRoute:
    return next(r for r in app.routes if isinstance(r, APIRoute) and r.path == gabarit)


def _appels(dependant):
    for dep in dependant.dependencies:
        yield dep.call
        yield from _appels(dep)


def _routes_de(chemin: str) -> list[str]:
    scope = {"type": "http", "path": chemin, "method": "GET"}
    return [
        route.path
        for route in app.routes
        if isinstance(route, APIRoute) and route.matches(scope)[0] == Match.FULL
    ]


def _securite(route: APIRoute) -> list[dict]:
    """The ``security`` FastAPI would publish for the route, read as it does.

    The routes are out of the schema (``NATIONALE_DANS_LE_SCHEMA``), so the
    absence of a key is read from the dependencies the schema is built from,
    never from ``app.openapi()``.
    """
    flat = get_flat_dependant(route.dependant, skip_repeats=True)
    return get_openapi_security_definitions(flat_dependant=flat)[1]


# --- Served -------------------------------------------------------------------


async def test_the_pointer_is_public_for_a_minute_behind_the_guard(
    client, garde, pointeur
):
    reponse = await client.get(GABARIT_POINTEUR)

    assert reponse.status_code == 200
    assert reponse.headers["cache-control"] == "public, max-age=60"
    assert reponse.headers["x-content-type-options"] == "nosniff"
    assert reponse.json() == _exemple("generation.json")
    assert garde.await_args.args[1] == ["dvf", "dpe"]
    assert pointeur.await_count == 1


async def test_a_file_is_served_immutable_as_the_reader_wrote_it(
    client, garde, valeurs
):
    reponse = await client.get(_valeurs())

    assert reponse.status_code == 200
    assert reponse.headers["cache-control"] == IMMUABLE
    assert reponse.headers["x-content-type-options"] == "nosniff"
    assert reponse.headers["content-type"].startswith("application/json")
    assert reponse.content == (EXEMPLES / "valeurs.json").read_bytes()
    assert garde.await_args.args[1] == ["dvf", "dpe"]
    assert valeurs.await_args.args[1:] == (_generation(), "5ans")


# --- Scope of the instance (DATA-03) -------------------------------------------


@pytest.mark.parametrize("gabarit", [GABARIT_POINTEUR, GABARIT_VALEURS])
def test_the_pointer_and_the_files_declare_the_sources_of_the_view(gabarit):
    declarees = {
        cle
        for appel in _appels(_route(gabarit).dependant)
        for cle in getattr(appel, "served_keys", ())
    }

    assert declarees == set(nationale.SOURCES_DE_LA_VUE)


@pytest.mark.parametrize("chemin", [GABARIT_POINTEUR, "valeurs"])
async def test_an_instance_hosting_none_of_the_sources_reads_nothing(
    client, garde, pointeur, valeurs, chemin
):
    vide = InstanceScope(frozenset(), ())
    app.dependency_overrides[get_instance_scope] = lambda: vide

    reponse = await client.get(_valeurs() if chemin == "valeurs" else chemin)

    assert reponse.status_code == 404
    assert reponse.headers["cache-control"] == "no-store"
    assert reponse.json()["title"] == (
        "Carte nationale hors couverture de cette instance"
    )
    assert "code" not in reponse.json()
    assert garde.await_count == 0
    assert pointeur.await_count == 0 and valeurs.await_count == 0


@pytest.mark.parametrize("periode", ["5ans", "12m", "dpe"])
async def test_the_three_periods_are_served(client, valeurs, periode):
    generation = _generation()
    chemin = f"/v1/carte/nationale/valeurs/{generation}/{periode}.json"

    assert (await client.get(chemin)).status_code == 200
    assert valeurs.await_args.args[1:] == (generation, periode)


# --- Own buckets ----------------------------------------------------------------

ROUTES = [
    pytest.param(
        GABARIT_POINTEUR,
        "carte_nationale_generation_rate_limit_per_ip",
        "carte:nationale:generation:ip:",
        "pointeur",
        id="pointeur",
    ),
    pytest.param(
        None,
        "carte_nationale_valeurs_rate_limit_per_ip",
        "carte:nationale:valeurs:ip:",
        "valeurs",
        id="valeurs",
    ),
]


@pytest.mark.parametrize(("chemin", "reglage", "prefixe", "lecteur"), ROUTES)
async def test_each_route_has_its_own_bucket_spent_before_any_read(
    client, monkeypatch, request, chemin, reglage, prefixe, lecteur
):
    chemin = chemin or _valeurs()
    monkeypatch.setattr(settings, reglage, 2)
    # The buckets of the other map routes are smaller: were one spent here,
    # the second call would stop.
    for autre in (
        "carte_parcelles_rate_limit_per_ip",
        "carte_rate_limit_per_ip",
        "carte_nationale_generation_rate_limit_per_ip",
        "carte_nationale_valeurs_rate_limit_per_ip",
    ):
        if autre != reglage:
            monkeypatch.setattr(settings, autre, 1)
    stub = request.getfixturevalue(lecteur)

    statuts = [(await client.get(chemin)).status_code for _ in range(2)]
    stub.reset_mock()
    refusee = await client.get(chemin)

    assert statuts == [200, 200]
    assert refusee.status_code == 429
    assert re.fullmatch(r"[1-9][0-9]*", refusee.headers["retry-after"])
    assert refusee.headers["cache-control"] == "no-store"
    assert refusee.headers["x-content-type-options"] == "nosniff"
    assert refusee.headers["content-type"].startswith("application/problem+json")
    assert "donnees" not in refusee.text
    stub.assert_not_awaited()
    assert [cle for cle in _buckets if cle.startswith("carte:")] == [
        cle for cle in _buckets if cle.startswith(prefixe)
    ]


async def test_a_bucket_is_per_visitor(client, monkeypatch):
    monkeypatch.setattr(settings, "trust_proxy_headers", True)
    monkeypatch.setattr(settings, "carte_nationale_valeurs_rate_limit_per_ip", 1)
    un = {"CF-Connecting-IP": "203.0.113.10"}
    autre = {"CF-Connecting-IP": "203.0.113.11"}

    assert (await client.get(_valeurs(), headers=un)).status_code == 200
    assert (await client.get(_valeurs(), headers=un)).status_code == 429
    assert (await client.get(_valeurs(), headers=autre)).status_code == 200


@pytest.mark.parametrize(
    ("gabarit", "limite"),
    [
        (GABARIT_POINTEUR, "limite_generation"),
        (GABARIT_VALEURS, "limite_valeurs"),
    ],
)
def test_each_route_declares_its_bucket_and_no_key(gabarit, limite):
    from app.auth.dependencies import check_quota_hybrid

    appels = set(_appels(_route(gabarit).dependant))

    assert getattr(router, limite) in appels
    assert check_quota_hybrid not in appels
    assert _securite(_route(gabarit)) == []


def test_the_limits_are_the_planned_ones():
    defauts = {nom: champ.default for nom, champ in type(settings).model_fields.items()}

    assert defauts["carte_nationale_generation_rate_limit_per_ip"] == 120
    assert defauts["carte_nationale_valeurs_rate_limit_per_ip"] == 60
    assert defauts["carte_nationale_pointeur_cache_secondes"] == 60


# --- Outage, stale generation, bad path -----------------------------------------


def _panne_constatee(reponse) -> None:
    assert reponse.status_code == 503
    assert reponse.headers["retry-after"] == "60"
    assert reponse.headers["cache-control"] == "no-store"
    assert reponse.headers["x-content-type-options"] == "nosniff"
    assert reponse.headers["content-type"].startswith("application/problem+json")
    assert "donnees" not in reponse.text and "lignes" not in reponse.text


@pytest.mark.parametrize("chemin", [GABARIT_POINTEUR, None])
async def test_a_refused_publication_is_an_outage_without_any_value(
    client, garde, pointeur, valeurs, chemin
):
    garde.side_effect = HTTPException(503, "Publication temporairement indisponible.")

    _panne_constatee(await client.get(chemin or _valeurs()))
    pointeur.assert_not_awaited()
    valeurs.assert_not_awaited()


@pytest.mark.parametrize("chemin", [GABARIT_POINTEUR, None])
async def test_an_unreadable_view_is_an_outage(client, pointeur, valeurs, chemin):
    pointeur.side_effect = nationale.ValeursIndisponiblesError
    valeurs.side_effect = nationale.ValeursIndisponiblesError

    _panne_constatee(await client.get(chemin or _valeurs()))


async def test_another_refusal_of_the_guard_is_not_hidden(client, garde):
    # A defect stays a defect (500 of the application), never an outage.
    garde.side_effect = ValueError("Unknown publication reader dataset")

    assert (await client.get(_valeurs())).status_code == 500


async def test_a_stale_generation_is_a_constant_404(client, valeurs):
    valeurs.side_effect = nationale.GenerationPerimeeError

    reponse = await client.get(_valeurs())

    assert reponse.status_code == 404
    assert reponse.headers["cache-control"] == "no-store"
    assert reponse.headers["x-content-type-options"] == "nosniff"
    corps = reponse.json()
    assert corps["code"] == "generation_perimee"
    assert corps["instance"] == GABARIT_VALEURS
    assert _generation() not in reponse.text


@pytest.mark.parametrize(
    ("generation", "periode"),
    [
        ("0b6c3a52-6f2e-4c1d-9a55-3f1e2d4c5b6a", "7ans"),
        ("0b6c3a52-6f2e-4c1d-9a55-3f1e2d4c5b6a", "5ANS"),
        ("0B6C3A52-6F2E-4C1D-9A55-3F1E2D4C5B6A", "5ans"),
        ("pas-une-generation", "5ans"),
        ("0b6c3a526f2e4c1d9a553f1e2d4c5b6a", "dpe"),
        ("0b6c3a52-6f2e-4c1d-9a55-3f1e2d4c5b6a7", "12m"),
    ],
)
async def test_a_bad_path_is_a_constant_422(
    client, garde, valeurs, generation, periode
):
    reponse = await client.get(
        f"/v1/carte/nationale/valeurs/{generation}/{periode}.json"
    )

    assert reponse.status_code == 422
    assert reponse.headers["cache-control"] == "no-store"
    assert reponse.headers["x-content-type-options"] == "nosniff"
    corps = reponse.json()
    assert corps["title"] == TITRE_VALIDATION
    assert corps["instance"] == GABARIT_VALEURS
    assert generation not in reponse.text and periode not in reponse.text
    garde.assert_not_awaited()
    valeurs.assert_not_awaited()


def test_each_path_matches_one_route_only():
    assert _routes_de(GABARIT_POINTEUR) == [GABARIT_POINTEUR]
    assert _routes_de(_valeurs()) == [GABARIT_VALEURS]


# --- One reading per key, memory of the current generation only ------------------


@pytest.fixture()
def lecture(monkeypatch):
    """The service with its reads stubbed: the current key, binding, one file."""
    etat = {"courante": "cle-1", "lectures": 0, "libre": asyncio.Event()}

    async def etat_courant(_session):
        return nationale.EtatCourant({}, "contours-1", etat["courante"])

    async def produire(_session, generation, periode):
        etat["lectures"] += 1
        await etat["libre"].wait()
        if etat.get("panne"):
            raise nationale.ValeursIndisponiblesError
        return f"{generation}/{periode}".encode()

    monkeypatch.undo()  # the real lire_valeurs, not the stub of the routes
    _vider()
    monkeypatch.setattr(nationale, "etat_courant", etat_courant)
    monkeypatch.setattr(nationale, "_verifier_la_vue", AsyncMock(return_value=None))
    monkeypatch.setattr(nationale, "_produire", produire)
    return etat


async def test_two_simultaneous_requests_read_the_view_once(lecture):
    demandes = [
        asyncio.create_task(
            nationale.lire_valeurs(SessionSansLecture(), "cle-1", "5ans")
        )
        for _ in range(2)
    ]
    await asyncio.sleep(0)
    lecture["libre"].set()

    assert await asyncio.gather(*demandes) == [b"cle-1/5ans"] * 2
    assert lecture["lectures"] == 1
    assert nationale.EN_COURS == {}
    # Kept for its generation: a third request reads nothing.
    assert (
        await nationale.lire_valeurs(SessionSansLecture(), "cle-1", "5ans")
        == b"cle-1/5ans"
    )
    assert lecture["lectures"] == 1


async def test_a_failed_reading_is_shared_and_never_kept(lecture):
    lecture["panne"] = True
    demandes = [
        asyncio.create_task(
            nationale.lire_valeurs(SessionSansLecture(), "cle-1", "dpe")
        )
        for _ in range(2)
    ]
    await asyncio.sleep(0)
    lecture["libre"].set()

    resultats = await asyncio.gather(*demandes, return_exceptions=True)

    assert all(isinstance(r, nationale.ValeursIndisponiblesError) for r in resultats)
    assert lecture["lectures"] == 1
    assert nationale.CACHE == {} and nationale.EN_COURS == {}


async def test_a_new_generation_drops_the_memory_and_refuses_the_old_one(lecture):
    lecture["libre"].set()
    await nationale.lire_valeurs(SessionSansLecture(), "cle-1", "5ans")
    await nationale.lire_valeurs(SessionSansLecture(), "cle-1", "dpe")
    lecture["courante"] = "cle-2"

    with pytest.raises(nationale.GenerationPerimeeError):
        await nationale.lire_valeurs(SessionSansLecture(), "cle-1", "5ans")
    # Every file of the old key is gone: they all depend on every input.
    assert nationale.CACHE == {}


async def test_a_file_read_while_its_key_changed_is_never_served(lecture, monkeypatch):
    async def produire_puis_publier(_session, generation, periode):
        lecture["courante"] = "cle-2"  # a publication commits during the read
        return b"lu"

    monkeypatch.setattr(nationale, "_produire", produire_puis_publier)
    with pytest.raises(nationale.GenerationPerimeeError):
        await nationale.lire_valeurs(SessionSansLecture(), "cle-1", "5ans")
    assert nationale.CACHE == {} and nationale.EN_COURS == {}


# The inputs of the key of the files, as the service reads them.
_GENERATIONS = {
    "dvf": "0b6c3a52-6f2e-4c1d-9a55-3f1e2d4c5b6a",
    "dpe": "7d1f0e3c-2b4a-4e8f-8c6d-1a2b3c4d5e6f",
    "demographie": "9e8d7c6b-5a49-4382-9716-a5b4c3d2e1f0",
    "cog_passage": "5e4d3c2b-1a09-4f8e-9d7c-6b5a4f3e2d1c",
}
_CONTOURS = "5f2b8c1e9d4a7036b1e2c3d4f5a6b7c8"


@pytest.mark.parametrize(
    ("entree", "generations", "version_contours"),
    [
        ("dvf", {**_GENERATIONS, "dvf": "1" * 8}, _CONTOURS),
        ("dpe", {**_GENERATIONS, "dpe": "2" * 8}, _CONTOURS),
        ("demographie", {**_GENERATIONS, "demographie": "3" * 8}, _CONTOURS),
        ("demographie absente", {**_GENERATIONS, "demographie": None}, _CONTOURS),
        # 04.11-13: the passage of the INSEE codes attaches former codes.
        ("cog_passage", {**_GENERATIONS, "cog_passage": "4" * 8}, _CONTOURS),
        ("cog_passage absente", {**_GENERATIONS, "cog_passage": None}, _CONTOURS),
        ("contours", _GENERATIONS, "0" * 32),
    ],
)
def test_the_key_of_the_files_changes_with_each_of_its_inputs(
    entree, generations, version_contours
):
    """I-7: every input that can change a file is in its key.

    The generations of the datasets whose tables the view reads (a publication
    of any of them rebuilds the view) and the version of the contours (the
    referential: which code has a contour, which departement a commune is in).
    """
    cle = nationale.cle_des_valeurs(_GENERATIONS, _CONTOURS)

    assert nationale.cle_des_valeurs(dict(_GENERATIONS), _CONTOURS) == cle
    assert nationale.cle_des_valeurs(generations, version_contours) != cle, entree
    assert re.fullmatch(router.GENERATION_UUID_PATTERN, cle)


def test_the_key_covers_every_dataset_the_view_reads():
    from app.commune.dependencies import COMMUNE_SOURCES
    from app.commune.matview_ddl import CARTE_VALEURS_CREATE_SQL
    from app.etl_cog.pipeline import CogPassagePipeline

    passage = CogPassagePipeline()
    tables = {**COMMUNE_SOURCES, passage.dataset_name: passage.production_table_name}
    lues = {
        dataset
        for dataset, table in tables.items()
        if re.search(rf"\b(?:FROM|JOIN)\s+{table}\b", CARTE_VALEURS_CREATE_SQL)
    }
    assert lues == {"dvf", "dpe", "demographie", "cog_passage"}
    vue = set(nationale.SOURCES_DE_LA_VUE) | set(nationale.REFERENTIELS_DE_LA_VUE)
    assert vue == lues
    # The referential is never a declared source of the routes.
    assert not set(nationale.REFERENTIELS_DE_LA_VUE) & set(nationale.SOURCES_DE_LA_VUE)


@pytest.mark.parametrize(
    ("n", "motif", "attendu"),
    [
        (None, None, "zero"),
        (0, None, "zero"),
        (1, None, "insuffisant"),
        (4, None, "insuffisant"),
        (5, None, "valeur"),
        (40, "livre_foncier", "hors_couverture"),
        (0, "mayotte", "hors_couverture"),
    ],
)
def test_the_state_of_a_count(n, motif, attendu):
    assert nationale.etat(n, motif, 5) == attendu


# --- The shared contract: two served envelopes ------------------------------------


@pytest.mark.parametrize(
    ("nom", "modele"),
    [
        ("generation.json", GenerationCarte),
        ("valeurs.json", ValeursCarte),
        ("tuile-contours.json", TuileContours),
        ("contours-metropole.json", ContoursMetropole),
    ],
)
def test_each_example_is_a_served_envelope_that_comes_back_identical(nom, modele):
    exemple = _exemple(nom)

    assert list(exemple) == ["statut", "donnees", "meta"]
    servi = ReponseApi[modele].model_validate(exemple).model_dump(mode="json")
    assert json.dumps(servi, ensure_ascii=False) == json.dumps(
        exemple, ensure_ascii=False
    )
    assert exemple["meta"]["source"]


def test_the_file_example_holds_every_state_and_level():
    pointeur = _exemple("generation.json")["donnees"]
    fichier = _exemple("valeurs.json")["donnees"]
    colonnes = fichier["colonnes"]

    assert fichier["generation"] == pointeur["generation"]
    assert fichier["bornes"] == pointeur["periode_5ans"]
    assert colonnes == list(nationale.COLONNES_DVF)
    # 04.11-13: the sales of the row that came from former codes, last cell.
    assert colonnes[-1] == "n_rattaches"
    assert nationale.COLONNES_DPE[-1] == "n_rattaches"
    assert nationale.FORME_DES_FICHIERS == 2
    lignes = [dict(zip(colonnes, ligne, strict=True)) for ligne in fichier["lignes"]]
    etats = {
        ligne[cle] for ligne in lignes for cle in colonnes if cle.startswith("etat")
    }
    assert etats == {"valeur", "insuffisant", "zero", "hors_couverture"}
    assert {ligne["niveau"] for ligne in lignes} == {
        "departement",
        "commune",
        "arrondissement",
        "commune_plm",
    }
    assert {ligne["motif"] for ligne in lignes} == {None, "livre_foncier", "mayotte"}
    for ligne in lignes:
        for type_ in nationale.TYPES_DVF:
            etat, prix, n = (ligne[f"{c}{type_}"] for c in ("etat", "prix", "n"))
            # The count always travels with the value; nothing out of coverage.
            assert etat == nationale.etat(n, ligne["motif"], fichier["seuil"])
            assert n is not None or etat == "hors_couverture"
            assert (prix is not None) == (etat == "valeur")
        # Null out of coverage like every count, a count otherwise.
        hors = ligne["etat"] == "hors_couverture"
        assert (ligne["n_rattaches"] is None) == hors
    assert any((ligne["n_rattaches"] or 0) > 0 for ligne in lignes)
    assert [(ligne["code"], ligne["niveau"]) for ligne in lignes] == sorted(
        (ligne["code"], ligne["niveau"]) for ligne in lignes
    )


# --- Tiles of contours (04.11-03) -------------------------------------------------

GABARIT_CONTOURS = "/v1/carte/nationale/contours/{version}/{z}/{x}/{y}.json"


def _version() -> str:
    return _exemple("generation.json")["donnees"]["version_contours"]


def _tuile(z: int = 10, x: int = 507, y: int = 359) -> str:
    return f"/v1/carte/nationale/contours/{_version()}/{z}/{x}/{y}.json"


@pytest.fixture(autouse=True)
def tuile_contours(monkeypatch):
    corps = (EXEMPLES / "tuile-contours.json").read_bytes()
    stub = AsyncMock(return_value=corps)
    monkeypatch.setattr(contours, "lire_tuile", stub)
    return stub


@pytest.mark.parametrize("z", [5, 9, 10, 11, 12, 13])
async def test_a_tile_of_each_zoom_is_served_immutable(
    client, garde, tuile_contours, z
):
    reponse = await client.get(_tuile(z, 0, 0))

    assert reponse.status_code == 200
    assert reponse.headers["cache-control"] == IMMUABLE
    assert reponse.headers["x-content-type-options"] == "nosniff"
    assert reponse.content == (EXEMPLES / "tuile-contours.json").read_bytes()
    assert tuile_contours.await_args.args[1:] == (_version(), z, 0, 0)
    # The contours depend on no journalized source: no publication guard.
    garde.assert_not_awaited()


@pytest.mark.parametrize(
    "chemin",
    [
        "{v}/4/0/0",
        "{v}/14/0/0",
        "{v}/5/32/0",
        "{v}/5/0/32",
        "{v}/13/8192/0",
        "{v}/-1/0/0",
        "{v}/10/x/0",
        "5F2B8C1E9D4A7036B1E2C3D4F5A6B7C8/10/0/0",
        "pas-une-version/10/0/0",
        "5f2b8c1e9d4a7036b1e2c3d4f5a6b7c8a/10/0/0",
    ],
)
async def test_a_tile_off_the_grid_or_a_bad_version_is_a_422(
    client, tuile_contours, chemin
):
    reponse = await client.get(
        "/v1/carte/nationale/contours/" + chemin.format(v=_version()) + ".json"
    )

    assert reponse.status_code == 422
    assert reponse.headers["cache-control"] == "no-store"
    assert "pas-une-version" not in reponse.text
    tuile_contours.assert_not_awaited()


async def test_a_stale_version_is_a_constant_404(client, tuile_contours):
    tuile_contours.side_effect = contours.VersionPerimeeError

    reponse = await client.get(_tuile())

    assert reponse.status_code == 404
    assert reponse.headers["cache-control"] == "no-store"
    assert reponse.headers["x-content-type-options"] == "nosniff"
    corps = reponse.json()
    assert corps["code"] == "version_perimee"
    assert corps["instance"] == GABARIT_CONTOURS
    assert _version() not in reponse.text


async def test_unreadable_contours_are_an_outage(client, tuile_contours):
    tuile_contours.side_effect = contours.ContoursIndisponiblesError

    _panne_constatee(await client.get(_tuile()))


async def test_the_tiles_have_their_own_bucket_per_visitor(
    client, monkeypatch, tuile_contours
):
    monkeypatch.setattr(settings, "trust_proxy_headers", True)
    monkeypatch.setattr(settings, "carte_nationale_contours_rate_limit_per_ip", 2)
    un = {"CF-Connecting-IP": "203.0.113.10"}
    autre = {"CF-Connecting-IP": "203.0.113.11"}

    statuts = [(await client.get(_tuile(), headers=un)).status_code for _ in range(2)]
    tuile_contours.reset_mock()
    refusee = await client.get(_tuile(), headers=un)

    assert statuts == [200, 200]
    assert refusee.status_code == 429
    assert re.fullmatch(r"[1-9][0-9]*", refusee.headers["retry-after"])
    assert refusee.headers["cache-control"] == "no-store"
    tuile_contours.assert_not_awaited()
    assert (await client.get(_tuile(), headers=autre)).status_code == 200
    assert [cle for cle in _buckets if cle.startswith("carte:")] == [
        cle for cle in _buckets if cle.startswith("carte:nationale:contours:ip:")
    ]


def test_the_tile_route_declares_its_bucket_and_no_key():
    from app.auth.dependencies import check_quota_hybrid

    appels = set(_appels(_route(GABARIT_CONTOURS).dependant))

    assert router.limite_contours in appels
    assert check_quota_hybrid not in appels
    assert _securite(_route(GABARIT_CONTOURS)) == []
    assert _routes_de(_tuile()) == [GABARIT_CONTOURS]


def test_the_limits_of_the_contours_are_the_planned_ones():
    defauts = {nom: champ.default for nom, champ in type(settings).model_fields.items()}

    assert defauts["carte_nationale_contours_rate_limit_per_ip"] == 600
    assert defauts["carte_nationale_contours_cache_octets"] == 64 * 1024 * 1024


# --- One reading per tile, memory of the current version only ----------------------


@pytest.fixture()
def lecture_contours(monkeypatch):
    """The reader with its reads stubbed: the version, one tile."""
    etat = {"courante": "v1", "lectures": 0, "libre": asyncio.Event()}

    async def version_courante(_session):
        return etat["courante"]

    async def produire(_session, _groupe, cle):
        etat["lectures"] += 1
        await etat["libre"].wait()
        if etat.get("panne"):
            raise contours.ContoursIndisponiblesError
        return "/".join(map(str, cle)).encode()

    monkeypatch.undo()  # the real lire_tuile, not the stub of the routes
    _vider()
    monkeypatch.setattr(contours, "version_courante", version_courante)
    monkeypatch.setattr(contours, "_produire", produire)
    return etat


async def test_two_simultaneous_requests_read_one_tile_once(lecture_contours):
    demandes = [
        asyncio.create_task(contours.lire_tuile(SessionSansLecture(), "v1", 10, 1, 2))
        for _ in range(2)
    ]
    await asyncio.sleep(0)
    lecture_contours["libre"].set()

    assert await asyncio.gather(*demandes) == [b"v1/10/1/2"] * 2
    assert lecture_contours["lectures"] == 1
    assert contours.EN_COURS == {}
    assert await contours.lire_tuile(SessionSansLecture(), "v1", 10, 1, 2) == (
        b"v1/10/1/2"
    )
    assert lecture_contours["lectures"] == 1


async def test_a_failed_tile_is_shared_and_never_kept(lecture_contours):
    lecture_contours["panne"] = True
    demandes = [
        asyncio.create_task(contours.lire_tuile(SessionSansLecture(), "v1", 5, 0, 0))
        for _ in range(2)
    ]
    await asyncio.sleep(0)
    lecture_contours["libre"].set()

    resultats = await asyncio.gather(*demandes, return_exceptions=True)

    assert all(isinstance(r, contours.ContoursIndisponiblesError) for r in resultats)
    assert lecture_contours["lectures"] == 1
    assert len(contours.CACHE) == 0 and contours.EN_COURS == {}


async def test_a_new_version_drops_the_tiles_and_refuses_the_old_one(
    lecture_contours,
):
    lecture_contours["libre"].set()
    await contours.lire_tuile(SessionSansLecture(), "v1", 5, 0, 0)
    lecture_contours["courante"] = "v2"

    with pytest.raises(contours.VersionPerimeeError):
        await contours.lire_tuile(SessionSansLecture(), "v1", 5, 0, 0)
    assert len(contours.CACHE) == 0


def test_the_tile_memory_is_bounded_in_bytes(monkeypatch):
    assert contours.CACHE.maxsize == settings.carte_nationale_contours_cache_octets
    assert contours.CACHE.getsizeof(b"x" * 10) == 10


@pytest.mark.parametrize(
    ("z", "colonne", "niveaux"),
    [
        (5, "geom_z5_9", ("departement",)),
        (9, "geom_z5_9", ("departement",)),
        (10, "geom_z10_11", ("departement", "commune", "arrondissement")),
        (11, "geom_z10_11", ("departement", "commune", "arrondissement")),
        (12, "geom_z12_13", ("departement", "commune", "arrondissement")),
        (13, "geom_z12_13", ("departement", "commune", "arrondissement")),
    ],
)
def test_each_zoom_reads_its_group(z, colonne, niveaux):
    groupe = contours.groupe(z)

    assert (groupe.colonne, set(groupe.niveaux)) == (colonne, set(niveaux))


# --- Paths of the image (04.11-03) -------------------------------------------------

GABARIT_METROPOLE = "/v1/carte/nationale/contours/{version}/metropole.json"


def _metropole() -> str:
    return f"/v1/carte/nationale/contours/{_version()}/metropole.json"


@pytest.fixture(autouse=True)
def chemins(monkeypatch):
    corps = (EXEMPLES / "contours-metropole.json").read_bytes()
    stub = AsyncMock(return_value=corps)
    monkeypatch.setattr(contours, "lire_metropole", stub)
    return stub


async def test_the_paths_are_served_immutable_without_a_guard(client, garde, chemins):
    reponse = await client.get(_metropole())

    assert reponse.status_code == 200
    assert reponse.headers["cache-control"] == IMMUABLE
    assert reponse.headers["x-content-type-options"] == "nosniff"
    assert reponse.content == (EXEMPLES / "contours-metropole.json").read_bytes()
    assert chemins.await_args.args[1:] == (_version(),)
    garde.assert_not_awaited()


async def test_the_paths_have_their_own_bucket(client, monkeypatch, chemins):
    monkeypatch.setattr(
        settings, "carte_nationale_contours_metropole_rate_limit_per_ip", 2
    )
    monkeypatch.setattr(settings, "carte_nationale_contours_rate_limit_per_ip", 1)

    statuts = [(await client.get(_metropole())).status_code for _ in range(2)]
    chemins.reset_mock()
    refusee = await client.get(_metropole())

    assert statuts == [200, 200]
    assert refusee.status_code == 429
    assert re.fullmatch(r"[1-9][0-9]*", refusee.headers["retry-after"])
    assert refusee.headers["cache-control"] == "no-store"
    chemins.assert_not_awaited()
    assert [cle for cle in _buckets if cle.startswith("carte:")] == [
        cle for cle in _buckets if cle.startswith("carte:nationale:metropole:ip:")
    ]


async def test_the_paths_of_a_stale_or_bad_version_are_refused(client, chemins):
    chemins.side_effect = contours.VersionPerimeeError
    perimee = await client.get(_metropole())
    mal_formee = await client.get(
        "/v1/carte/nationale/contours/pas-une-version/metropole.json"
    )
    chemins.side_effect = contours.ContoursIndisponiblesError
    panne = await client.get(_metropole())

    assert perimee.status_code == 404
    assert perimee.json()["code"] == "version_perimee"
    assert perimee.json()["instance"] == GABARIT_METROPOLE
    assert mal_formee.status_code == 422
    assert "pas-une-version" not in mal_formee.text
    _panne_constatee(panne)


def test_the_paths_route_declares_its_bucket_and_no_key():
    from app.auth.dependencies import check_quota_hybrid

    appels = set(_appels(_route(GABARIT_METROPOLE).dependant))

    assert router.limite_contours_metropole in appels
    assert check_quota_hybrid not in appels
    assert _securite(_route(GABARIT_METROPOLE)) == []
    assert _routes_de(_metropole()) == [GABARIT_METROPOLE]
    defauts = {nom: champ.default for nom, champ in type(settings).model_fields.items()}
    assert defauts["carte_nationale_contours_metropole_rate_limit_per_ip"] == 10


@pytest.fixture()
def lecture_metropole(monkeypatch):
    etat = {"courante": "v1", "lectures": 0}

    async def version_courante(_session):
        return etat["courante"]

    async def produire(_session, version):
        etat["lectures"] += 1
        await asyncio.sleep(0)
        return f"chemins {version}".encode()

    monkeypatch.undo()
    _vider()
    monkeypatch.setattr(contours, "version_courante", version_courante)
    monkeypatch.setattr(contours, "_produire_metropole", produire)
    return etat


async def test_the_paths_are_read_once_and_kept_for_the_current_version_only(
    lecture_metropole,
):
    demandes = [
        asyncio.create_task(contours.lire_metropole(SessionSansLecture(), "v1"))
        for _ in range(2)
    ]
    assert await asyncio.gather(*demandes) == [b"chemins v1"] * 2
    assert lecture_metropole["lectures"] == 1
    assert set(contours.METROPOLE) == {"v1"}

    lecture_metropole["courante"] = "v2"
    with pytest.raises(contours.VersionPerimeeError):
        await contours.lire_metropole(SessionSansLecture(), "v1")
    assert contours.METROPOLE == {}


def test_the_examples_of_the_contours_hold_every_level():
    tuile_ = _exemple("tuile-contours.json")["donnees"]
    chemins_ = _exemple("contours-metropole.json")["donnees"]
    version = _exemple("generation.json")["donnees"]["version_contours"]

    assert tuile_["version"] == chemins_["version"] == version
    assert re.fullmatch(contours.VERSION_PATTERN, version)
    assert {f["properties"]["niveau"] for f in tuile_["collection"]["features"]} == {
        "departement",
        "commune",
    }
    assert all(
        f["id"] == f["properties"]["code"] for f in tuile_["collection"]["features"]
    )
    assert chemins_["colonnes"] == ["code", "niveau", "chemin"]
    assert {ligne[1] for ligne in chemins_["lignes"]} == {
        "departement",
        "commune",
        "arrondissement",
    }
    assert chemins_["projection"] == "EPSG:2154"
    assert chemins_["tolerance_m"] == 400


# --- The passage of the INSEE codes (04.11-13) -------------------------------------


def test_the_pointer_example_lists_what_was_attached_and_every_reason():
    from typing import get_args

    from app.carte.schemas import MotifOrphelin

    pointeur = _exemple("generation.json")["donnees"]
    rattachements = pointeur["rattachements"]
    assert rattachements["liste"]
    assert rattachements["codes"] == len(rattachements["liste"])
    sommes = (("ventes_5ans", "n_5ans"), ("ventes_12m", "n_12m"), ("dpe", "n_dpe"))
    for cle, n in sommes:
        assert rattachements[cle] == sum(r[n] for r in rattachements["liste"])
    assert {o["motif"] for o in pointeur["orphelins"]} == set(get_args(MotifOrphelin))


@pytest.mark.parametrize("nom", ["generation.json", "valeurs.json"])
def test_the_pointer_and_the_files_credit_the_insee_for_the_passage(nom):
    sources = _exemple(nom)["meta"]["source"]
    assert nationale.ATTRIBUTION_COG.model_dump() in sources
    assert nationale.ATTRIBUTION_COG.producteur == "Insee"
    assert "Licence Ouverte" in nationale.ATTRIBUTION_COG.licence


@pytest.mark.parametrize("periode", nationale.PERIODES)
def test_the_meta_of_a_file_is_its_source_and_the_passage(periode):
    from app.common.sources import get_meta_sources

    source = nationale.SOURCE_DE_LA_PERIODE[periode]
    meta = nationale.meta_de_la_carte([source])
    assert meta.model_dump()["source"] == [
        *get_meta_sources([source])["source"],
        nationale.ATTRIBUTION_COG.model_dump(),
    ]


# --- Out of the public schema (decision of Ianis, 2026-11-29) ---------------------
#
# « Les retirer de la doc » : the four routes answer but are absent from
# app.openapi(), /docs and contracts/openapi.v1.json. Lifted when the /carte page
# is published: set router.NATIONALE_DANS_LE_SCHEMA to True, regenerate the
# contract (python -m scripts.export_openapi) and turn these tests around.

GABARITS_NATIONAUX = (
    GABARIT_POINTEUR,
    GABARIT_VALEURS,
    GABARIT_CONTOURS,
    GABARIT_METROPOLE,
)
# The parcel map of the address fiche (phase 4.10), public and documented.
GABARITS_PARCELLES = {
    "/v1/carte/fond/{z}/{x}/{y}.png",
    "/v1/carte/parcelles/{z}/{x}/{y}",
    "/v1/carte/{ban_id}/contexte",
    "/v1/carte/{ban_id}/parcelle/{id_parcelle}/ventes",
    "/v1/carte/{ban_id}/{couche}.png",
}


async def test_the_national_routes_answer(client):
    for chemin in (GABARIT_POINTEUR, _valeurs(), _tuile(), _metropole()):
        assert (await client.get(chemin)).status_code == 200, chemin


@pytest.mark.parametrize("gabarit", GABARITS_NATIONAUX)
def test_the_national_routes_stay_out_of_the_public_schema(gabarit):
    contrat = json.loads(
        (Path(__file__).resolve().parents[3] / "contracts/openapi.v1.json").read_text(
            encoding="utf-8"
        )
    )

    assert router.NATIONALE_DANS_LE_SCHEMA is False
    assert _route(gabarit).include_in_schema is False
    assert gabarit not in app.openapi()["paths"]
    assert gabarit not in contrat["paths"]


def test_the_parcel_map_stays_documented():
    documentees = {
        chemin for chemin in app.openapi()["paths"] if chemin.startswith("/v1/carte/")
    }

    assert documentees == GABARITS_PARCELLES
    assert all(_route(gabarit).include_in_schema for gabarit in GABARITS_PARCELLES)


def test_a_key_required_by_a_hidden_route_is_still_seen():
    """Mutation: the reading of ``_securite`` does not depend on the schema."""
    temoin = APIRouter()

    @temoin.get(
        "/temoin",
        include_in_schema=False,
        dependencies=[Depends(APIKeyHeader(name="X-API-Key"))],
    )
    async def lire() -> None:
        return None

    (route,) = temoin.routes
    assert _securite(route) == [{"APIKeyHeader": []}]
