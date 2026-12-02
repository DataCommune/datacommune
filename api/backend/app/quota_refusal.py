"""One structured ``quota_refused`` event per 429 of the API, without any IP.

Every refusal of a rate limit or quota writes one warning carrying the kind of
limit, the limit, its window, the delay announced to the client, the route
template (never the URL: a query can carry a search sentence) and a visitor
fingerprint. No accepted request is logged here.

The fingerprint is an HMAC of the visitor key (the address, or its /64 in IPv6,
as the buckets count it) under a key derived for each UTC day from the API key
secret, truncated to 12 hexadecimal characters. It counts the refusals of one
visitor within a day; it changes at midnight UTC, so a visitor cannot be
followed from one day to the next, and the logs alone give back no address.
It is a pseudonym, not an anonymisation: whoever holds the server secret can
recompute the fingerprint of a given address, which is how an operator finds
his own (``python -m app.quota_refusal fingerprint``).

Read-only report of the events, run inside the API container (docs/EXPLOITATION.md):
``docker logs <api> 2>&1 | python -m app.quota_refusal report [--ip <address>]``.
"""

import argparse
import hashlib
import hmac
import json
import logging
import sys
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import TextIO

from starlette.requests import Request
from starlette.routing import Match

from app.config import settings
from app.logging_config import STRUCTURED_FIELDS
from app.middleware import (
    UNMATCHED_ROUTE,
    _get_client_ip,
    cle_visiteur,
    route_template,
    template_of_route,
)

logger = logging.getLogger(__name__)

QUOTA_REFUSED_EVENT = "quota_refused"

# Kinds of limit, one per bucket family.
INFRA_IP_MINUTE = "infra_ip_minute"  # navigation ceiling of the middleware, per IP
VISITOR_MINUTE = "visitor_minute"  # public site key or no key, per visitor
VISITOR_DAY = "visitor_day"
KEY_MINUTE = "key_minute"  # per-plan rate of a personal or CLI key
KEY_MONTHLY = "key_monthly"
AUTH = "auth"  # bucket shared by the authentication routes (C45)
AUTH_EMAIL = "auth_email"  # stricter per-route limits of the e-mail routes (AB-01)
ADMIN_MINUTE = "admin_minute"
ADMIN_RESEND_COOLDOWN = "admin_resend_cooldown"
MAP_VISITOR = "map_visitor"  # per-visitor buckets of the map routes
MAP_UPSTREAM = "map_upstream"  # budget of the whole site towards the IGN
SIGNALEMENT_VISITOR = "signalement_visitor"  # error reports, per visitor
SIGNALEMENT_SITE_DAY = "signalement_site_day"  # error reports, whole site
# A 429 raised without its kind: logged all the same, a gap to classify.
UNCLASSIFIED = "unclassified"

VISITOR_FINGERPRINT_HEX = 12
# Domain separation: the API key secret signs nothing else with this label.
_DAY_KEY_LABEL = b"datacommune quota_refused visitor v1 "


@dataclass(frozen=True)
class QuotaRefusal:
    """What a 429 refused: kind, limit, window and the delay told to the client."""

    limit_type: str
    limit: int | None
    window_s: int | None
    retry_after: int | None


def unclassified_refusal(headers: Mapping[str, str] | None) -> QuotaRefusal:
    """Refusal of a 429 raised without its kind; Retry-After read if numeric."""
    raw = (headers or {}).get("Retry-After", "")
    return QuotaRefusal(UNCLASSIFIED, None, None, int(raw) if raw.isdigit() else None)


def _base_secret() -> bytes:
    # Required in production (config.py fail-fast); same fallback as hash_api_key.
    return (settings.api_key_hmac_secret or settings.jwt_secret_key).encode()


def visitor_fingerprint(client_ip: str, day: date) -> str:
    """Daily pseudonym of a visitor: stable within the UTC day, new the next."""
    day_key = hmac.new(
        _base_secret(), _DAY_KEY_LABEL + day.isoformat().encode(), hashlib.sha256
    ).digest()
    digest = hmac.new(day_key, cle_visiteur(client_ip).encode(), hashlib.sha256)
    return digest.hexdigest()[:VISITOR_FINGERPRINT_HEX]


def _today() -> date:
    return datetime.now(UTC).date()


def _route(request: Request) -> str:
    """Route template; matched here when a middleware refuses before routing."""
    template = route_template(request)
    if template != UNMATCHED_ROUTE:
        return template
    router = getattr(request.scope.get("app"), "router", None)
    partial = None
    for route in getattr(router, "routes", ()):
        match, _ = route.matches(request.scope)
        if match is Match.FULL:
            return template_of_route(route)
        if match is Match.PARTIAL and partial is None:
            partial = route
    return template_of_route(partial) if partial is not None else UNMATCHED_ROUTE


def log_quota_refusal(request: Request, refusal: QuotaRefusal) -> None:
    """Write the one ``quota_refused`` event of a 429."""
    fields = {
        "limit_type": refusal.limit_type,
        "limit": refusal.limit,
        "window_s": refusal.window_s,
        "retry_after": refusal.retry_after,
        "route": _route(request),
        "visitor": visitor_fingerprint(_get_client_ip(request), _today()),
    }
    logger.warning(QUOTA_REFUSED_EVENT, extra={STRUCTURED_FIELDS: fields})


# ---------------------------------------------------------------------------
# Read-only command (operator side)
# ---------------------------------------------------------------------------


def _refusals(lines: Iterable[str]) -> list[dict]:
    """The quota_refused events among JSON log lines; anything else is skipped."""
    events = []
    for line in lines:
        start = line.find("{")
        if start < 0:
            continue
        try:
            event = json.loads(line[start:])
        except ValueError:
            continue
        if isinstance(event, dict) and event.get("event") == QUOTA_REFUSED_EVENT:
            events.append(event)
    return events


def report(lines: Iterable[str], ips: list[str], out: TextIO, top: int = 20) -> int:
    """Count the refusals by UTC hour and kind, and by day and fingerprint.

    The fingerprints of *ips* are computed for each day read and marked; no
    address is ever printed.
    """
    events = _refusals(lines)
    if not events:
        out.write("Aucun événement quota_refused lu (journal JSON attendu).\n")
        return 0
    by_hour: Counter[tuple[str, str]] = Counter()
    by_visitor: dict[tuple[str, str], Counter[str]] = {}
    for event in events:
        stamp, kind = str(event.get("timestamp", "")), str(event.get("limit_type"))
        by_hour[(stamp[:13], kind)] += 1
        key = (stamp[:10], str(event.get("visitor")))
        by_visitor.setdefault(key, Counter())[kind] += 1
    # Fingerprint of each given address on each day read, never the address.
    labels = {}
    for day in {day for day, _ in by_visitor}:
        for n, ip in enumerate(ips, start=1):
            try:
                labels[(day, visitor_fingerprint(ip, date.fromisoformat(day)))] = n
            except ValueError:  # a timestamp that is not a day
                continue

    out.write(f"{len(events)} refus lus\n\nPar heure (UTC) et par type\n")
    for (hour, kind), count in sorted(by_hour.items()):
        out.write(f"  {hour}h  {kind:<22} {count:>7}\n")
    out.write(f"\nPar jour (UTC) et par empreinte, les {top} premières\n")
    ranked = sorted(by_visitor.items(), key=lambda item: -item[1].total())
    for (day, visitor), kinds in ranked[:top]:
        detail = ", ".join(f"{k}={v}" for k, v in sorted(kinds.items()))
        given = labels.get((day, visitor))
        mark = f"  <- IP fournie {given}" if given is not None else ""
        out.write(f"  {day}  {visitor}  {kinds.total():>7}  {detail}{mark}\n")
    for n in range(1, len(ips) + 1):
        total = sum(
            kinds.total() for key, kinds in by_visitor.items() if labels.get(key) == n
        )
        out.write(f"\nIP fournie {n} : {total} refus sur les jours lus\n")
    return len(events)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m app.quota_refusal",
        description="Lecture seule des refus 429 (événement quota_refused).",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    rep = commands.add_parser("report", help="compter les refus lus sur l'entrée")
    rep.add_argument("--ip", action="append", default=[], help="marquer cette IP")
    rep.add_argument("--top", type=int, default=20)
    fp = commands.add_parser("fingerprint", help="empreinte d'une IP pour un jour")
    fp.add_argument("ip")
    fp.add_argument("--day", type=date.fromisoformat, default=None)
    args = parser.parse_args(argv)
    if args.command == "fingerprint":
        day = args.day or _today()
        sys.stdout.write(f"{day.isoformat()} {visitor_fingerprint(args.ip, day)}\n")
        return 0
    report(sys.stdin, args.ip, sys.stdout, args.top)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
