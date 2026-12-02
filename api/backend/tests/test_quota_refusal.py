"""Every 429 of the API writes one ``quota_refused`` event, never an IP.

The real limiters, dependencies, exception handler and middleware are played in
a small application; the lines are read as the production JSON formatter writes
them (``configure_logging(json_output=True)``). The refused request carries a
search sentence in its query and an identifier in its path: neither may reach
the log, nor the visitor's address, nor the API key sent.
"""

import ast
import io
import json
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
import structlog
from fastapi import Depends, FastAPI
from httpx import ASGITransport, AsyncClient, Response

from app import quota_refusal
from app.admin import dependencies as admin_dependencies
from app.auth import dependencies as auth_dependencies
from app.auth.models import ApiKeyInfo
from app.carte import router as carte_router
from app.common.exceptions import ErreurApiError, register_exception_handlers
from app.config import settings
from app.database import get_db
from app.logging_config import configure_logging
from app.main import app as real_app
from app.quota_refusal import QUOTA_REFUSED_EVENT, visitor_fingerprint
from app.rate_limit import RateLimitMiddleware, limite_authentification
from app.signalement.router import limite_signalement

pytestmark = pytest.mark.unit

IPV4 = "198.51.100.77"
IPV6 = "2001:db8:abcd:12::77"
SAME_64 = "2001:db8:abcd:12:ffff::1"
ID_IN_PATH = "ABCD1234"
SENTENCE = "rue des Lilas"
PATH = f"/v1/essai/{ID_IN_PATH}?q=12+{SENTENCE.replace(' ', '+')}"
TEMPLATE = "/v1/essai/{ban_id}"
# Visibly fake: the export gitleaks judges a key by its entropy, not by intent.
API_KEY = "dc_live_" + "Q" * 24
EVENT_KEYS = {
    "event",
    "level",
    "logger",
    "timestamp",
    "limit_type",
    "limit",
    "window_s",
    "retry_after",
    "route",
    "visitor",
}


class _Journal:
    def __init__(self, stream: io.StringIO) -> None:
        self._stream = stream

    def text(self) -> str:
        return self._stream.getvalue()

    def refusals(self) -> list[dict]:
        events = [json.loads(line) for line in self.text().splitlines() if line]
        return [e for e in events if e.get("event") == QUOTA_REFUSED_EVENT]


@pytest.fixture
def journal_json():
    """Every line logged during the test, as the production formatter writes it.

    ``configure_logging(json_output=True)`` replaces the root handlers: its
    formatter is taken, then the root logger is restored (pytest's capture
    handler included) and structlog reset.
    """
    root = logging.getLogger()
    handlers, level = list(root.handlers), root.level
    try:
        configure_logging(json_output=True)
        formatter = root.handlers[0].formatter
    finally:
        root.handlers[:] = handlers
        root.setLevel(level)
        structlog.reset_defaults()
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(formatter)
    root.addHandler(handler)
    root.setLevel(logging.INFO)
    try:
        yield _Journal(stream)
    finally:
        root.removeHandler(handler)
        root.setLevel(level)


def _key(quota_monthly: int = 500) -> ApiKeyInfo:
    return ApiKeyInfo(
        id=7,
        name="cle personnelle",
        quota_monthly=quota_monthly,
        revoked=False,
        created_at=datetime.now(UTC),
        key_prefix="dc_live_Q7rT...",
    )


def _personal_key(monkeypatch, *, monthly_refused: bool) -> None:
    monkeypatch.setattr(
        auth_dependencies, "_resolve_api_key", AsyncMock(return_value=_key())
    )
    monkeypatch.setattr(auth_dependencies, "get_rate_limit_for_quota", lambda _q: 1)
    reserve = AsyncMock(return_value=None if monthly_refused else 1)
    monkeypatch.setattr(auth_dependencies, "reserve_quota", reserve)


def _spend_upstream() -> None:
    carte_router._depenser(carte_router.AMONT_BUCKET, 1)


@dataclass(frozen=True)
class Case:
    id: str
    limit_type: str
    limit: int
    window_s: int | None
    dependencies: tuple[Callable, ...] = ()
    middleware: bool = False
    settings: dict = field(default_factory=dict)
    setup: Callable | None = None
    api_key: bool = False
    requests: int = 2


CASES = [
    Case(
        "infra", "infra_ip_minute", 1, 60, middleware=True,
        settings={"rate_limit_per_ip": 1},
    ),
    Case(
        "visitor-minute", "visitor_minute", 1, 60,
        dependencies=(auth_dependencies.check_quota_hybrid,),
        settings={"keyless_access_enabled": True, "anon_rate_limit_per_ip_minute": 1},
    ),
    Case(
        "visitor-day", "visitor_day", 1, 86_400,
        dependencies=(auth_dependencies.check_quota_hybrid,),
        settings={"keyless_access_enabled": True, "anon_rate_limit_per_ip_day": 1},
    ),
    Case(
        "key-minute", "key_minute", 1, 60,
        dependencies=(auth_dependencies.check_quota_hybrid,),
        setup=lambda mp: _personal_key(mp, monthly_refused=False),
        api_key=True,
    ),
    Case(
        "key-monthly", "key_monthly", 500, None,
        dependencies=(auth_dependencies.check_quota_hybrid,),
        setup=lambda mp: _personal_key(mp, monthly_refused=True),
        api_key=True,
        requests=1,
    ),
    Case(
        "auth", "auth", 1, 60,
        dependencies=(limite_authentification,),
        settings={"rate_limit_auth_per_ip": 1},
    ),
    Case(
        "admin", "admin_minute", 1, 60,
        dependencies=(admin_dependencies.require_admin,),
        setup=lambda mp: mp.setattr(admin_dependencies, "ADMIN_RATE_LIMIT_PER_MIN", 1),
    ),
    *(
        Case(
            f"map-{dependency.__name__}", "map_visitor", 1, 60,
            dependencies=(dependency,),
            settings={setting: 1},
        )
        for dependency, setting in (
            (carte_router.limite_carte, "carte_rate_limit_per_ip"),
            (carte_router.limite_parcelles, "carte_parcelles_rate_limit_per_ip"),
            (carte_router.limite_fond, "carte_fond_rate_limit_per_ip"),
            (carte_router.limite_ventes_carte, "carte_ventes_rate_limit_per_ip"),
            (
                carte_router.limite_generation,
                "carte_nationale_generation_rate_limit_per_ip",
            ),
            (carte_router.limite_valeurs, "carte_nationale_valeurs_rate_limit_per_ip"),
            (
                carte_router.limite_contours,
                "carte_nationale_contours_rate_limit_per_ip",
            ),
            (
                carte_router.limite_contours_metropole,
                "carte_nationale_contours_metropole_rate_limit_per_ip",
            ),
        )
    ),
    Case("map-upstream", "map_upstream", 1, 60, dependencies=(_spend_upstream,)),
    Case(
        "signalement", "signalement_visitor", 1, 600,
        dependencies=(limite_signalement,),
        settings={"signalement_par_ip_10_min": 1},
    ),
]  # fmt: skip


def _app(case: Case) -> FastAPI:
    mini = FastAPI()
    register_exception_handlers(mini)
    if case.middleware:
        mini.add_middleware(RateLimitMiddleware)
    mini.dependency_overrides[get_db] = lambda: None
    mini.dependency_overrides[admin_dependencies.get_current_user] = lambda: (
        SimpleNamespace(id=3, is_admin=True)
    )

    @mini.get(TEMPLATE, dependencies=[Depends(d) for d in case.dependencies])
    async def essai(ban_id: str) -> dict[str, str]:
        return {}

    return mini


async def _calls(
    asgi_app, ip: str, count: int, *, path: str = PATH, headers=None
) -> list[Response]:
    transport = ASGITransport(app=asgi_app, client=(ip, 40000))
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        return [await client.get(path, headers=headers) for _ in range(count)]


async def _refuse(case: Case, monkeypatch, ip: str = IPV4) -> list[Response]:
    for name, value in case.settings.items():
        monkeypatch.setattr(settings, name, value)
    if case.setup is not None:
        case.setup(monkeypatch)
    headers = {"X-API-Key": API_KEY} if case.api_key else None
    responses = await _calls(_app(case), ip, case.requests, headers=headers)
    statuses = [r.status_code for r in responses]
    assert statuses == [200] * (case.requests - 1) + [429], statuses
    return responses


@pytest.mark.asyncio
@pytest.mark.parametrize("case", CASES, ids=lambda c: c.id)
async def test_each_kind_of_refusal_writes_one_event_with_its_fields(
    case, journal_json, monkeypatch
):
    responses = await _refuse(case, monkeypatch)

    [event] = journal_json.refusals()
    assert set(event) == EVENT_KEYS
    assert event["level"] == "warning"
    assert event["limit_type"] == case.limit_type
    assert event["limit"] == case.limit
    assert event["window_s"] == case.window_s
    assert event["route"] == TEMPLATE
    assert event["visitor"] == visitor_fingerprint(IPV4, datetime.now(UTC).date())
    retry_after = responses[-1].headers.get("retry-after")
    if case.limit_type == "key_monthly":
        assert event["retry_after"] is None
    else:
        assert isinstance(event["retry_after"], int)
        assert event["retry_after"] > 0
    if retry_after is not None:
        assert event["retry_after"] == int(retry_after)


@pytest.mark.asyncio
@pytest.mark.parametrize("case", CASES, ids=lambda c: c.id)
async def test_no_log_line_holds_the_address_the_url_or_the_key(
    case, journal_json, monkeypatch
):
    await _refuse(case, monkeypatch)

    text = journal_json.text()
    assert journal_json.refusals()
    assert IPV4 not in text
    assert ID_IN_PATH not in text
    assert "Lilas" not in text
    assert "?q=" not in text
    assert API_KEY not in text


@pytest.mark.asyncio
async def test_an_ipv6_visitor_is_logged_as_its_64_never_as_an_address(
    journal_json, monkeypatch
):
    await _refuse(CASES[0], monkeypatch, ip=IPV6)

    [event] = journal_json.refusals()
    assert event["visitor"] == visitor_fingerprint(SAME_64, datetime.now(UTC).date())
    text = journal_json.text()
    assert "2001:db8" not in text
    assert "abcd:12" not in text


@pytest.mark.asyncio
async def test_a_429_raised_without_its_kind_is_logged_unclassified(
    journal_json, monkeypatch
):
    mini = FastAPI()
    register_exception_handlers(mini)

    @mini.get(TEMPLATE)
    async def essai(ban_id: str) -> None:
        raise ErreurApiError(429, "Trop", headers={"Retry-After": "7"})

    [response] = await _calls(mini, IPV4, 1)

    assert response.status_code == 429
    [event] = journal_json.refusals()
    assert (event["limit_type"], event["limit"], event["retry_after"]) == (
        "unclassified",
        None,
        7,
    )
    assert event["route"] == TEMPLATE


@pytest.mark.asyncio
async def test_no_event_is_written_for_an_accepted_request(journal_json):
    responses = await _calls(_app(Case("open", "", 0, None)), IPV4, 3)

    assert [r.status_code for r in responses] == [200, 200, 200]
    assert journal_json.refusals() == []


@pytest.mark.asyncio
async def test_the_middleware_refusal_names_the_route_of_the_real_application(
    journal_json, monkeypatch
):
    # The navigation ceiling refuses before routing: the template is matched
    # against the routes of the application itself.
    monkeypatch.setattr(settings, "rate_limit_per_ip", 1)
    real_app.dependency_overrides[get_db] = lambda: None
    try:
        transport = ASGITransport(app=real_app, client=(IPV4, 40000))
        async with AsyncClient(transport=transport, base_url="http://t") as client:
            await client.get("/v1/route-inconnue")
            refused = await client.get(f"/v1/adresses/recherche?q=12+{SENTENCE}")
    finally:
        real_app.dependency_overrides.clear()

    assert refused.status_code == 429
    [event] = journal_json.refusals()
    assert event["limit_type"] == "infra_ip_minute"
    assert event["route"] == "/v1/adresses/recherche"
    text = journal_json.text()
    assert IPV4 not in text
    assert "Lilas" not in text


@pytest.mark.asyncio
async def test_the_fingerprint_holds_within_a_day_and_changes_the_next(
    journal_json, monkeypatch
):
    monkeypatch.setattr(settings, "rate_limit_per_ip", 1)
    mini = _app(CASES[0])
    monkeypatch.setattr(quota_refusal, "_today", lambda: date(2026, 12, 3))
    await _calls(mini, IPV4, 3)
    monkeypatch.setattr(quota_refusal, "_today", lambda: date(2026, 12, 4))
    await _calls(mini, IPV4, 1)

    first, second, next_day = (e["visitor"] for e in journal_json.refusals())
    assert first == second
    assert next_day != first


def test_the_fingerprint_is_a_keyed_daily_pseudonym(monkeypatch):
    day = date(2026, 12, 3)
    fingerprint = visitor_fingerprint(IPV4, day)

    assert len(fingerprint) == 12
    int(fingerprint, 16)
    assert visitor_fingerprint(IPV4, day) == fingerprint
    assert visitor_fingerprint(IPV4, date(2026, 12, 4)) != fingerprint
    assert visitor_fingerprint("198.51.100.78", day) != fingerprint
    # The buckets' identity: one IPv6 /64 is one visitor, a mapped IPv4 is the IPv4.
    assert visitor_fingerprint(IPV6, day) == visitor_fingerprint(SAME_64, day)
    assert visitor_fingerprint(f"::ffff:{IPV4}", day) == fingerprint
    # Keyed by the server secret: without it, no table of addresses gives it back.
    monkeypatch.setattr(settings, "api_key_hmac_secret", "an-other-server-secret")
    assert visitor_fingerprint(IPV4, day) != fingerprint


def test_other_extras_are_still_not_rendered(journal_json):
    # The opt-in channel renders its own fields, never the `extra` of an event
    # that did not declare them (client_ip of http_request, for instance).
    logging.getLogger("app.middleware").info(
        "http_request", extra={"client_ip": IPV4, "path": "/v1/essai"}
    )

    [line] = [json.loads(x) for x in journal_json.text().splitlines()]
    assert set(line) == {"event", "level", "logger", "timestamp"}
    assert IPV4 not in journal_json.text()


def _raises_429_without_kind(call: ast.Call) -> bool:
    name = getattr(call.func, "id", None) or getattr(call.func, "attr", None)
    if name != "ErreurApiError" or not call.args:
        return False
    first = call.args[0]
    is_429 = isinstance(first, ast.Constant) and first.value == 429
    return is_429 and not any(k.arg == "quota" for k in call.keywords)


def test_every_429_raised_by_the_application_names_its_kind():
    root = Path(quota_refusal.__file__).parent
    missing = [
        f"{path.relative_to(root)}:{node.lineno}"
        for path in sorted(root.rglob("*.py"))
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
        if isinstance(node, ast.Call) and _raises_429_without_kind(node)
    ]

    assert missing == []


# --- Read-only report ----------------------------------------------------------


def _line(day: str, hour: str, kind: str, visitor: str) -> str:
    return json.dumps(
        {
            "event": QUOTA_REFUSED_EVENT,
            "limit_type": kind,
            "visitor": visitor,
            "timestamp": f"{day}T{hour}:20:11.000001Z",
        }
    )


def test_the_report_counts_by_hour_and_by_fingerprint_and_marks_the_given_ip():
    day = "2026-12-03"
    mine = visitor_fingerprint(IPV4, date.fromisoformat(day))
    lines = [
        "not json at all",
        json.dumps({"event": "http_request"}),
        *[_line(day, "02", "visitor_day", mine)] * 3,
        _line(day, "13", "infra_ip_minute", "0123456789ab"),
    ]
    out = io.StringIO()

    read = quota_refusal.report(lines, [IPV4], out)

    text = out.getvalue()
    assert read == 4
    assert f"{day}T02h  visitor_day" in text
    assert f"{day}  {mine}        3  visitor_day=3  <- IP fournie 1" in text
    assert "IP fournie 1 : 3 refus sur les jours lus" in text
    assert IPV4 not in text


@pytest.mark.asyncio
async def test_the_report_reads_the_lines_the_application_writes(
    journal_json, monkeypatch
):
    # Writer and reader agree: the lines of the production formatter, prefixed
    # as `docker logs --timestamps` would, are counted and the visitor found.
    await _refuse(CASES[2], monkeypatch)  # visitor_day
    lines = [f"2026-12-03T02:20:11Z {x}" for x in journal_json.text().splitlines()]
    out = io.StringIO()

    assert quota_refusal.report(lines, [IPV4], out) == 1
    assert "visitor_day=1  <- IP fournie 1" in out.getvalue()


def test_the_fingerprint_command_prints_the_day_and_the_pseudonym(capsys):
    quota_refusal.main(["fingerprint", IPV4, "--day", "2026-12-03"])

    out = capsys.readouterr().out
    assert out == f"2026-12-03 {visitor_fingerprint(IPV4, date(2026, 12, 3))}\n"


def test_the_report_reads_the_standard_input(capsys, monkeypatch):
    line = _line("2026-12-03", "02", "visitor_day", "0123456789ab")
    monkeypatch.setattr("sys.stdin", io.StringIO(line + "\n"))

    quota_refusal.main(["report"])

    assert "1 refus lus" in capsys.readouterr().out


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("route", "body", "window_s"),
    [
        ("/auth/register", {"email": "a@example.com", "password": "x" * 12}, 60),
        ("/auth/resend-verification", {"email": "a@example.com"}, 60),
        ("/auth/forgot-password", {"email": "a@example.com"}, 3600),
        ("/auth/quick-key", {"email": "a@example.com"}, 60),
    ],
)
async def test_the_e_mail_routes_log_their_own_limit(
    route, body, window_s, journal_json, monkeypatch
):
    # Their limit sits in the route body, before any database call: the real
    # application is played, the bucket answered refused.
    monkeypatch.setattr(settings, "registration_enabled", True)
    real_app.dependency_overrides[get_db] = lambda: None
    try:
        transport = ASGITransport(app=real_app, client=(IPV4, 40000))
        with patch("app.auth.router._check_rate", return_value=(False, 0, 30)):
            async with AsyncClient(transport=transport, base_url="http://t") as client:
                response = await client.post(route, json=body)
    finally:
        real_app.dependency_overrides.clear()

    assert response.status_code == 429
    [event] = journal_json.refusals()
    assert (event["limit_type"], event["limit"], event["window_s"]) == (
        "auth_email",
        5,
        window_s,
    )
    assert (event["retry_after"], event["route"]) == (30, route)
    text = journal_json.text()
    assert IPV4 not in text
    assert "example.com" not in text
