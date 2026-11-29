"""HTTP decision matrix for /v1/health (Phase 44-03, HEALTH-01, D-07/D-08).

Only a real technical unavailability (DB/PostGIS) returns 503. An editorial
degradation (delayed source, failed ETL run, aged matview) stays HTTP 200 with
technical_status=available and editorial_status=degraded. All cases run without
a real DB (CI-friendly).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock

import pytest

pytestmark = pytest.mark.unit

_NOW = datetime(2026, 7, 21, 12, 0, 0, tzinfo=UTC)


def _row(mapping: dict):
    return type("Row", (), {"_mapping": mapping})()


def _install_db(
    monkeypatch,
    *,
    dataset_row=None,
    dataset_rows=None,
    matview_row=None,
    matview_rows=None,
    source_runs=None,
    raise_postgis=False,
    now=_NOW,
):
    """Override get_db with a fake session dispatching on SQL text.

    ``source_runs`` maps a dataset to the start of its last successful run.
    """

    async def _execute(query, *args, **kwargs):
        sql = str(query)
        if "PostGIS_Version" in sql:
            if raise_postgis:
                raise RuntimeError("database failure carrying private SQL parameters")
            r = MagicMock()
            r.scalar = MagicMock(return_value="3.5 USE_GEOS=1")
            return r
        if "matview_metadata" in sql:
            mv = matview_rows if matview_rows is not None else [matview_row]
            r = MagicMock()
            r.__iter__ = lambda s: iter([m for m in mv if m])
            return r
        if "last_success_started_at" in sql:
            runs = [
                _row({"dataset_name": name, "last_success_started_at": started})
                for name, started in (source_runs or {}).items()
            ]
            r = MagicMock()
            r.__iter__ = lambda s: iter(runs)
            return r
        rows = (
            dataset_rows
            if dataset_rows is not None
            else ([dataset_row] if dataset_row else [])
        )
        r = MagicMock()
        r.__iter__ = lambda s: iter(rows)
        return r

    from app.database import get_db
    from app.main import app

    async def _fake_db():
        db = AsyncMock()
        db.execute = _execute
        return db

    app.dependency_overrides[get_db] = _fake_db
    monkeypatch.setattr("app.datasets.freshness._now", lambda: now)
    return app


@pytest.fixture()
def _teardown_overrides():
    yield
    from app.database import get_db
    from app.main import app

    app.dependency_overrides.pop(get_db, None)


class TestHealthDecisionMatrix:
    @pytest.mark.asyncio
    async def test_version_endpoint_exposes_actual_and_expected_schema(
        self, client, monkeypatch
    ):
        from app.database import get_db
        from app.main import app

        result = MagicMock()
        result.scalar_one_or_none.return_value = "actual-123"
        db = AsyncMock()
        db.execute.return_value = result

        async def _fake_db():
            return db

        script = MagicMock()
        script.get_heads.return_value = ["expected-456"]
        app.dependency_overrides[get_db] = _fake_db
        monkeypatch.setattr("app.health.router._load_script_directory", lambda: script)
        try:
            resp = await client.get("/v1/health/version")
        finally:
            app.dependency_overrides.pop(get_db, None)
        assert resp.status_code == 200
        assert resp.json() == {
            "environment": "production",
            "deployment_sha": "unknown",
            "schema_actual": "actual-123",
            "schema_expected": "expected-456",
        }

    @pytest.mark.asyncio
    async def test_nominal_is_available_current_200(
        self, client, monkeypatch, _teardown_overrides
    ):
        fresh_matview = _row(
            {
                "matview_name": "v_commune_synthese",
                "last_refresh_at": _NOW - timedelta(hours=1),
                "last_refresh_status": "success",
                "last_error": None,
                "freshness_threshold_days": 2,
            }
        )
        _install_db(monkeypatch, dataset_row=None, matview_row=fresh_matview)
        resp = await client.get("/v1/health")
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert data["technical_status"] == "available"
        assert data["editorial_status"] == "current"
        assert data["statut"] == "ok"
        assert data["environment"] == "production"
        assert data["deployment_sha"] == "unknown"

    @pytest.mark.asyncio
    async def test_exposes_configured_non_secret_deployment_markers(
        self, client, monkeypatch, _teardown_overrides
    ):
        _install_db(monkeypatch)
        monkeypatch.setattr(
            "app.health.router.settings.app_environment", "preproduction"
        )
        monkeypatch.setattr("app.health.router.settings.deployment_sha", "abc1234")
        resp = await client.get("/v1/health")
        assert resp.status_code == 200
        assert resp.json()["environment"] == "preproduction"
        assert resp.json()["deployment_sha"] == "abc1234"

    @pytest.mark.asyncio
    async def test_failed_etl_run_stays_200_degraded(
        self, client, monkeypatch, _teardown_overrides
    ):
        last_success = _NOW - timedelta(hours=4)
        dataset_row = _row(
            {
                "dataset_name": "dvf",
                "last_updated_at": last_success,
                "freshness_threshold_days": 1,
                "cron_schedule": None,
                "last_run_status": "failed",
                "last_run_started_at": _NOW - timedelta(hours=1),
                "last_success_at": last_success,
            }
        )
        _install_db(monkeypatch, dataset_row=dataset_row, matview_row=None)
        resp = await client.get("/v1/health")
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert data["technical_status"] == "available"
        assert data["editorial_status"] == "degraded"
        assert data["statut"] == "degradee"
        # etat_pipeline=echec still visible on the dataset entry
        dvf = next(d for d in data["datasets_status"] if d["nom"] == "dvf")
        assert dvf["etat_pipeline"] == "echec"

    @pytest.mark.asyncio
    async def test_stale_matview_stays_200_degraded(
        self, client, monkeypatch, _teardown_overrides
    ):
        stale_matview = _row(
            {
                "matview_name": "v_commune_synthese",
                "last_refresh_at": _NOW - timedelta(days=5),
                "last_refresh_status": "success",
                "last_error": None,
                "freshness_threshold_days": 2,
            }
        )
        # D-12: age alone no longer degrades; a source import after the rebuild does.
        _install_db(
            monkeypatch,
            dataset_row=None,
            matview_row=stale_matview,
            source_runs={"dvf": _NOW - timedelta(days=4)},
        )
        resp = await client.get("/v1/health")
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert data["technical_status"] == "available"
        assert data["editorial_status"] == "degraded"
        assert data["statut"] == "degradee"

    @pytest.mark.asyncio
    async def test_db_failure_is_unavailable_503_without_stacktrace(
        self, client, monkeypatch, _teardown_overrides
    ):
        _install_db(monkeypatch, raise_postgis=True)
        resp = await client.get("/v1/health")
        assert resp.status_code == 503, resp.text
        data = resp.json()
        assert data["technical_status"] == "unavailable"
        assert data["editorial_status"] == "unknown"
        assert data["base_de_donnees"] == "deconnectee"
        # No stack trace / private SQL leaked into the JSON body
        assert data["erreur"] == "database unavailable"
        assert "private SQL parameters" not in resp.text
        assert "Traceback" not in resp.text

    @pytest.mark.asyncio
    async def test_live_probe_unchanged(self, client):
        resp = await client.get("/v1/health/live")
        assert resp.status_code == 200
        assert resp.json() == {"statut": "ok"}

    @pytest.mark.asyncio
    async def test_exact_postgis_version_is_not_exposed(
        self, client, monkeypatch, _teardown_overrides
    ):
        """Audit S5: /v1/health is public — expose the major version, never the build.

        PostGIS_Version() returns e.g. "3.5 USE_GEOS=1 USE_PROJ=1", handing an
        unauthenticated caller the exact version to match against a CVE plus the
        build configuration. The field stays in the contract (backward compat)
        but carries the major version only.
        """
        _install_db(monkeypatch)
        resp = await client.get("/v1/health")
        assert resp.status_code == 200, resp.text
        assert resp.json()["version_postgis"] == "3"
        assert "USE_GEOS" not in resp.text


# State served by production on 2026-11-13 (4dccdba1): metadata rows as stored in
# the public base (threshold and cron of the time of the scheduler), last successes
# of the national imports of late October. Seven datasets were reported "degrade"
# although each had its upstream release imported: five only because a cron date
# passed (no scheduler runs since D-12), two quarantined sources still carrying a
# stored threshold.
_PROD_NOW = datetime(2026, 11, 13, 15, 0, 0, tzinfo=UTC)
_PROD_ROWS = [
    # name, stored threshold, stored cron, last success
    ("antennes", 45, "0 3 5 * *", datetime(2026, 10, 29, 23, 27, tzinfo=UTC)),
    ("ban", 10, "0 2 * * 0", datetime(2026, 10, 29, 19, 59, tzinfo=UTC)),
    ("dpe", 21, "0 3 1,15 * *", datetime(2026, 10, 31, 2, 12, tzinfo=UTC)),
    ("dvf", 270, "0 2 1 5,11 *", datetime(2026, 10, 31, 21, 18, tzinfo=UTC)),
    ("encadrement_loyers", 545, "0 2 1 2 *", None),
    ("permis", 45, "0 3 1 * *", datetime(2026, 10, 30, 19, 48, tzinfo=UTC)),
    ("transports", 45, "0 4 1 * *", datetime(2026, 10, 29, 23, 17, tzinfo=UTC)),
]


def _prod_rows(age_shift: timedelta = timedelta(0)):
    return [
        _row(
            {
                "dataset_name": name,
                "last_updated_at": last,
                "freshness_threshold_days": threshold,
                "cron_schedule": cron,
                "last_run_status": "success" if last else None,
                "last_run_started_at": last,
                "last_success_at": None if last is None else last - age_shift,
            }
        )
        for name, threshold, cron, last in _PROD_ROWS
    ]


class TestManualUpdateFreshness:
    """D-12: updates are manual, no scheduler runs; thresholds are the promise of a
    manual refresh sized on the upstream cadence (app.scheduler.config)."""

    @pytest.mark.asyncio
    async def test_production_state_of_2026_11_13_is_current(
        self, client, monkeypatch, _teardown_overrides
    ):
        _install_db(monkeypatch, dataset_rows=_prod_rows(), now=_PROD_NOW)
        resp = await client.get("/v1/health")
        assert resp.status_code == 200, resp.text
        data = resp.json()
        states = {d["nom"]: d["etat_pipeline"] for d in data["datasets_status"]}
        assert "permis" not in states and "encadrement_loyers" not in states
        assert states == dict.fromkeys(
            ["antennes", "ban", "dpe", "dvf", "transports"], "sain"
        )
        assert data["statut"] == "ok"
        assert data["editorial_status"] == "current"

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("name", "days_fresh", "days_stale"),
        [
            ("ban", 44, 46),
            ("dpe", 44, 46),
            ("antennes", 134, 136),
            ("transports", 544, 546),
            ("dvf", 269, 271),
        ],
    )
    async def test_thresholds_still_degrade_a_late_manual_refresh(
        self, client, monkeypatch, _teardown_overrides, name, days_fresh, days_stale
    ):
        for days, expected in ((days_fresh, "sain"), (days_stale, "degrade")):
            row = _row(
                {
                    "dataset_name": name,
                    "last_updated_at": _PROD_NOW,
                    "freshness_threshold_days": 1,  # stored value is not the policy
                    "cron_schedule": "0 2 * * *",
                    "last_run_status": "success",
                    "last_run_started_at": _PROD_NOW - timedelta(days=days),
                    "last_success_at": _PROD_NOW - timedelta(days=days),
                }
            )
            _install_db(monkeypatch, dataset_row=row, now=_PROD_NOW)
            resp = await client.get("/v1/health")
            entry = resp.json()["datasets_status"][0]
            assert entry["etat_pipeline"] == expected, (name, days, entry)


# State served by production on 2026-11-29 (d78d51bc): the 19 datasets sain, yet
# /v1/health degraded by its three materialized views. Their threshold of 2 days dates
# from the daily refresh timers, gone since updates became manual (D-12): a view is
# rebuilt only by the import of one of its sources (DependentMatviewHook), so it ages
# with its sources. Starts of the last successful runs read on the work base (CT 102)
# on 2026-11-29, which the public base was cloned from.
_MV_NOW = datetime(2026, 11, 29, 15, 0, 0, tzinfo=UTC)


def _ts(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=UTC)


_MV_DATASETS = [
    # name, stored threshold, last publication (= last success served)
    ("antennes", 45, "2026-10-29T23:27:58"),
    ("ban", 10, "2026-10-29T19:59:33"),
    ("batiments", 135, "2026-10-31T15:17:16"),
    ("cadastre", 135, "2026-11-01T00:31:09"),
    ("connectivite", 135, "2026-10-31T19:48:03"),
    ("copropriete", 135, "2026-11-11T19:08:24"),
    ("demographie", 545, "2026-10-30T19:47:35"),
    ("dpe", 21, "2026-10-31T02:12:00"),
    ("dvf", 270, "2026-10-31T21:18:53"),
    ("equipements", 545, "2026-10-29T23:32:43"),
    ("fiscalite", 545, "2026-11-02T13:32:00"),
    ("foncier_pm", 545, "2026-10-31T15:27:17"),
    ("loyers", 545, "2026-10-29T20:58:11"),
    ("monuments", 545, "2026-11-01T05:16:21"),
    ("revenus", 545, "2026-10-30T19:46:24"),
    ("scolaire", 545, "2026-10-30T19:45:23"),
    ("transports", 45, "2026-10-29T23:17:09"),
    ("vacance", 545, "2026-10-29T23:21:20"),
    ("zonage_abc", 545, "2026-10-29T23:18:21"),
]
_MV_SOURCE_STARTS = {
    name: _ts(started)
    for name, started in [
        ("ban", "2026-10-29T19:39:53"),
        ("connectivite", "2026-10-31T18:22:54"),
        ("demographie", "2026-10-30T19:47:15"),
        ("dpe", "2026-10-30T19:48:58"),
        ("dvf", "2026-10-31T20:50:42"),
        ("equipements", "2026-10-29T23:28:12"),
        ("fiscalite", "2026-11-02T13:30:59"),
        ("foncier_pm", "2026-10-31T15:17:48"),
        ("loyers", "2026-10-29T20:58:05"),
        ("monuments", "2026-11-01T05:16:08"),
        ("revenus", "2026-10-30T19:46:15"),
        ("scolaire", "2026-10-30T19:45:14"),
        ("vacance", "2026-10-29T23:21:17"),
        ("zonage_abc", "2026-10-29T23:18:20"),
        # not a source of any view: never compared
        ("copropriete", "2026-11-11T18:58:19"),
    ]
}
_MV_REFRESHES = {
    "scoring_renov_target": "2026-09-23T00:06:25",
    "communes_lookup": "2026-10-29T19:59:33",
    "v_commune_synthese": "2026-11-02T13:32:00",
}


def _mv_dataset_rows():
    return [
        _row(
            {
                "dataset_name": name,
                "last_updated_at": _ts(published),
                "freshness_threshold_days": threshold,
                "cron_schedule": None,
                "last_run_status": "success",
                "last_run_started_at": _ts(published),
                "last_success_at": _ts(published),
            }
        )
        for name, threshold, published in _MV_DATASETS
    ]


def _mv_row(name: str, refreshed: datetime | None, status: str = "success"):
    return _row(
        {
            "matview_name": name,
            "last_refresh_at": refreshed,
            "last_refresh_status": status,
            "last_error": None if status == "success" else "rebuild failed",
            "freshness_threshold_days": 2,  # stored value of the timers era
        }
    )


def _mv_rows(**overrides):
    rows = {name: _mv_row(name, _ts(at)) for name, at in _MV_REFRESHES.items()}
    rows.update(overrides)
    return list(rows.values())


class TestMatviewsUnderManualUpdates:
    """A view promises to be no older than its sources, not to be two days old."""

    async def _health(self, client, monkeypatch, *, matview_rows, source_runs):
        _install_db(
            monkeypatch,
            dataset_rows=_mv_dataset_rows(),
            matview_rows=matview_rows,
            source_runs=source_runs,
            now=_MV_NOW,
        )
        resp = await client.get("/v1/health")
        assert resp.status_code == 200, resp.text
        return resp.json()

    @pytest.mark.asyncio
    async def test_production_state_of_2026_11_29_is_current(
        self, client, monkeypatch, _teardown_overrides
    ):
        data = await self._health(
            client, monkeypatch, matview_rows=_mv_rows(), source_runs=_MV_SOURCE_STARTS
        )
        assert {d["etat_pipeline"] for d in data["datasets_status"]} == {"sain"}
        assert {m["nom"] for m in data["matviews"]} == set(_MV_REFRESHES)
        assert data["editorial_status"] == "current"
        assert data["statut"] == "ok"

    @pytest.mark.asyncio
    async def test_source_imported_after_the_refresh_degrades(
        self, client, monkeypatch, _teardown_overrides
    ):
        # A successful dvf import started after the last rebuild of the synthese:
        # the view no longer shows what its source serves.
        runs = {**_MV_SOURCE_STARTS, "dvf": _ts("2026-11-02T13:32:01")}
        data = await self._health(
            client, monkeypatch, matview_rows=_mv_rows(), source_runs=runs
        )
        assert data["editorial_status"] == "degraded"
        assert data["statut"] == "degradee"

    @pytest.mark.asyncio
    async def test_the_import_that_rebuilt_the_view_does_not_degrade(
        self, client, monkeypatch, _teardown_overrides
    ):
        # The hook rebuilds inside the publication, after the run row was written:
        # the run that refreshed the view started before the refresh.
        runs = {**_MV_SOURCE_STARTS, "fiscalite": _ts("2026-11-02T13:31:59")}
        data = await self._health(
            client, monkeypatch, matview_rows=_mv_rows(), source_runs=runs
        )
        assert data["editorial_status"] == "current"

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "row",
        [
            _mv_row("communes_lookup", _ts("2026-10-29T19:59:33"), status="failed"),
            _mv_row("v_commune_synthese", None),
        ],
        ids=["last-refresh-failed", "never-built"],
    )
    async def test_failed_or_missing_refresh_degrades(
        self, client, monkeypatch, _teardown_overrides, row
    ):
        overrides = {row._mapping["matview_name"]: row}
        data = await self._health(
            client,
            monkeypatch,
            matview_rows=_mv_rows(**overrides),
            source_runs=_MV_SOURCE_STARTS,
        )
        assert data["editorial_status"] == "degraded"

    @pytest.mark.asyncio
    async def test_a_view_without_a_served_source_promises_nothing(
        self, client, monkeypatch, _teardown_overrides
    ):
        # scoring_renov_target: its surface is quarantined (COR-09), no import
        # rebuilds it; like a quarantined dataset, its age is no promise.
        old = _mv_row("scoring_renov_target", _ts("2025-01-01T00:00:00"))
        data = await self._health(
            client,
            monkeypatch,
            matview_rows=_mv_rows(scoring_renov_target=old),
            source_runs=_MV_SOURCE_STARTS,
        )
        assert data["editorial_status"] == "current"
