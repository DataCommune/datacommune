"""Review R-17 (2026-11-10): the API reference page and the public schema.

``/docs`` loaded ``cdn.jsdelivr.net/npm/@scalar/api-reference`` without a
version nor an integrity, and ``/openapi.json`` listed the 22 administration
routes. The page now loads one pinned file under its Subresource Integrity,
and the administration and validation routes stay out of the public schema
(they keep their own authentication; only their description leaves).
"""

import re

import pytest
from httpx import ASGITransport, AsyncClient

from app import main

pytestmark = pytest.mark.unit


async def _get(path: str):
    async with AsyncClient(
        transport=ASGITransport(app=main.app), base_url="http://test"
    ) as client:
        return await client.get(path)


async def test_the_reference_page_loads_one_pinned_script_under_its_integrity():
    page = (await _get("/docs")).text

    scripts = re.findall(r"<script src=\"([^\"]+)\"([^>]*)>", page)
    assert scripts == [
        (
            main.SCALAR_JS_URL,
            f' integrity="{main.SCALAR_JS_INTEGRITY}" crossorigin="anonymous"',
        )
    ]
    assert re.search(r"@scalar/api-reference@\d+\.\d+\.\d+/", main.SCALAR_JS_URL)
    assert re.fullmatch(r"sha384-[A-Za-z0-9+/]{64}", main.SCALAR_JS_INTEGRITY)


def test_no_administration_route_is_described_in_the_public_schema():
    main.app.openapi_schema = None
    chemins = main.app.openapi()["paths"]

    assert not [c for c in chemins if c.startswith(("/v1/admin", "/v1/validation"))]
    # The public routes are still described.
    assert any(c.startswith("/v1/dpe/") for c in chemins)


def test_the_administration_routes_are_still_mounted():
    chemins = {getattr(route, "path", "") for route in main.app.routes}

    assert any(c.startswith("/v1/admin/") for c in chemins)
