"""SC-012: two instances over one PostgreSQL database behave as one server."""

from __future__ import annotations

import base64
from typing import TYPE_CHECKING, Any
from urllib.parse import urlencode
from uuid import uuid4

import anyio
import httpx
import pytest
from pydantic import SecretStr

from fracm.config import KeySettings
from fracm.keys import DatabaseKeyProvider
from fracm.keys import database as key_database
from tests.e2e.app import SCOPE, build_app
from tests.e2e.browser import Browser
from tests.e2e.test_standalone_flow import PARAMS, final_query
from tests.support.app import ADMIN
from tests.support.authz import PASSWORD, VERIFIER
from tests.support.clients import AUTH, REDIRECT, public_draft

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from fastapi import FastAPI
    from joserfc.jwk import RSAKey
    from sqlalchemy.ext.asyncio import AsyncEngine

    from tests.e2e.app import TestServer

pytestmark = [pytest.mark.anyio, pytest.mark.postgres]
MASTER = {"m": SecretStr(base64.b64encode(b"m" * 32).decode())}


class Alternating(httpx.AsyncBaseTransport):
    """Sends each request to the next app in turn, like a round-robin load balancer."""

    def __init__(self, *apps: FastAPI) -> None:
        self.transports = [httpx.ASGITransport(app) for app in apps]
        self.count = 0

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        transport = self.transports[self.count % len(self.transports)]
        self.count += 1
        return await transport.handle_async_request(request)


@pytest.fixture
async def instances(
    pg_engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[tuple[TestServer, TestServer, str]]:
    from fracm.db import session_provider  # noqa: PLC0415
    from fracm.db import tables as t  # noqa: PLC0415

    real = key_database.generate_rsa_key

    def fast(bits: int) -> tuple[RSAKey, bytes]:
        del bits
        return real(2048)

    monkeypatch.setattr(key_database, "generate_rsa_key", fast)
    client_id = f"mi-{uuid4().hex[:8]}"
    servers: list[TestServer] = []
    for _ in range(2):
        sessions = session_provider(pg_engine)
        keys = DatabaseKeyProvider(
            settings=KeySettings(master_keys=MASTER, active_master_key_id="m"), sessions=sessions
        )
        servers.append(await build_app(sessions, keys=keys, register_client=False))
    await servers[0].server.clients.create(
        public_draft(client_id=client_id, scope=SCOPE), actor=None
    )
    try:
        yield servers[0], servers[1], client_id
    finally:
        async with pg_engine.begin() as connection:
            await connection.execute(t.client.delete().where(t.client.c.client_id == client_id))
            for table in (t.access_token, t.refresh_family, t.client_assertion_jti):
                await connection.execute(table.delete().where(table.c.client_id == client_id))
            await connection.execute(t.auth_session.delete())
            await connection.execute(t.signing_key.delete())


async def kids(app: FastAPI) -> set[str]:
    transport = httpx.ASGITransport(app)
    async with httpx.AsyncClient(transport=transport, base_url=AUTH) as http:
        return {k["kid"] for k in (await http.get("/jwks")).json()["keys"]}


async def flow(browser: Browser, client_id: str, **params: str) -> dict[str, str]:
    query = {**PARAMS, "client_id": client_id, **params}
    page = await browser.get("/authorize?" + urlencode(query))
    if "/authorize/login" in page.url:
        page = await browser.submit(page, {"username": "alice", "password": PASSWORD})
    if "/authorize/patient" in page.url:
        page = await browser.submit(page, {"patient_id": "p1"})
    if "/authorize/consent" in page.url:
        page = await browser.submit(page, button=("decision", "approve"))
    return final_query(page)


async def exchange(http: httpx.AsyncClient, client_id: str, **form: str) -> dict[str, Any]:
    response = await http.post("/token", data={"client_id": client_id, **form})
    return {"status": response.status_code, **response.json()}


async def test_flows_alternate_between_instances(
    instances: tuple[TestServer, TestServer, str],
) -> None:
    a, b, client_id = instances
    transport = Alternating(a.app, b.app)
    async with Browser(a.app, base_url=AUTH, stop_at=REDIRECT) as browser:
        browser.http = httpx.AsyncClient(transport=transport, base_url=AUTH)
        code = (await flow(browser, client_id, scope=PARAMS["scope"] + " offline_access"))["code"]
        tokens = await exchange(
            browser.http,
            client_id,
            grant_type="authorization_code",
            code=code,
            redirect_uri=REDIRECT,
            code_verifier=VERIFIER,
        )
        assert tokens["status"] == 200
        refreshed = await exchange(
            browser.http,
            client_id,
            grant_type="refresh_token",
            refresh_token=tokens["refresh_token"],
        )
        assert refreshed["status"] == 200
        # EHR launch created on one instance, used through the other.
        created = await browser.http.post(
            "/launches",
            json={"client_id": client_id, "user_id": "alice", "patient": "77"},
            headers=ADMIN,
        )
        launch = created.json()["launch"]
        ehr = await flow(browser, client_id, scope="launch openid", launch=launch)
        ehr_tokens = await exchange(
            browser.http,
            client_id,
            grant_type="authorization_code",
            code=ehr["code"],
            redirect_uri=REDIRECT,
            code_verifier=VERIFIER,
        )
        assert ehr_tokens["patient"] == "77"
        # Rotation on instance A is visible in instance B's /jwks.
        await a.server.keys.rotate()  # type: ignore[attr-defined]
        b.server.keys._loaded_at = None  # type: ignore[attr-defined]
        jwks_a = await kids(a.app)
        jwks_b = await kids(b.app)
        assert jwks_a == jwks_b
        assert len(jwks_a) == 3


async def test_single_use_across_instances(
    instances: tuple[TestServer, TestServer, str],
) -> None:
    a, b, client_id = instances
    async with Browser(a.app, base_url=AUTH, stop_at=REDIRECT) as browser:
        code = (await flow(browser, client_id, scope=PARAMS["scope"] + " offline_access"))["code"]
        clients = [
            httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url=AUTH)
            for app in (a.app, b.app)
        ]
        results: list[int] = []

        async def redeem(http: httpx.AsyncClient) -> None:
            response = await exchange(
                http,
                client_id,
                grant_type="authorization_code",
                code=code,
                redirect_uri=REDIRECT,
                code_verifier=VERIFIER,
            )
            results.append(response["status"])
            if response["status"] == 200:
                tokens.append(response["refresh_token"])

        tokens: list[str] = []
        async with anyio.create_task_group() as group:
            for i in range(6):
                group.start_soon(redeem, clients[i % 2])
        assert sorted(results) == [200, 400, 400, 400, 400, 400]
        # The losing attempts are code replays, so the winner's grant is revoked (FR-016).
        revoked = await exchange(
            clients[0], client_id, grant_type="refresh_token", refresh_token=tokens[0]
        )
        assert revoked["error"] == "invalid_grant"

        fresh = (await flow(browser, client_id, scope=PARAMS["scope"] + " offline_access"))["code"]
        first = await exchange(
            clients[1],
            client_id,
            grant_type="authorization_code",
            code=fresh,
            redirect_uri=REDIRECT,
            code_verifier=VERIFIER,
        )
        tokens[0] = first["refresh_token"]
        refreshes: list[int] = []

        async def refresh(http: httpx.AsyncClient) -> None:
            response = await exchange(
                http, client_id, grant_type="refresh_token", refresh_token=tokens[0]
            )
            refreshes.append(response["status"])

        async with anyio.create_task_group() as group:
            for i in range(6):
                group.start_soon(refresh, clients[i % 2])
        assert sorted(refreshes) == [200, 400, 400, 400, 400, 400]
        for http in clients:
            await http.aclose()
