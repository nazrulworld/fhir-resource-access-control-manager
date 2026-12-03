"""US4: what discovery advertises is exactly what ``smart_server`` serves (FR-020, FR-021)."""

from __future__ import annotations

from typing import cast
from urllib.parse import urlsplit

import httpx
import pytest

from fracm.storage import InMemorySessionProvider
from tests.e2e.app import build_app
from tests.support.clients import AUTH, registry_settings

pytestmark = pytest.mark.anyio

LIFECYCLE = ("introspection_endpoint", "revocation_endpoint")


@pytest.mark.parametrize("configured", [True, False], ids=["configured", "absent"])
async def test_advertised_endpoints_are_served(configured: bool) -> None:
    urls = {name: f"{AUTH}/{name.split('_')[0]}" for name in LIFECYCLE} if configured else {}
    server = await build_app(InMemorySessionProvider(), registry_settings(**urls))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(server.app), base_url=AUTH) as http:
        discovery: dict[str, object] = (
            await http.get("/r4/.well-known/smart-configuration")
        ).json()
        assert "client_credentials" in cast("list[str]", discovery["grant_types_supported"])
        for name in ("token_endpoint", *LIFECYCLE):
            if name not in discovery:
                assert not configured
                assert name in LIFECYCLE
                path = f"/{name.split('_')[0]}"
                assert (await http.post(path, data={"token": "x"})).status_code == 404
                continue
            path = urlsplit(str(discovery[name])).path
            response = await http.post(path, data={"token": "x"})
            assert response.status_code in {400, 401}, (name, response.status_code)
    assert all((name in discovery) is configured for name in LIFECYCLE)
