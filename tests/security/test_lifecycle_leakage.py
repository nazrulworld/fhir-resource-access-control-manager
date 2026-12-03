"""SC-008 for feature 004: no token, assertion or credential leaks from the lifecycle endpoints.

Backend issuance, introspection, client and administrative revocation, and resource-server
registration and rotation all run with DEBUG logging and a recording event listener. Token,
assertion and credential values must not appear in logs, events, reprs or stored rows; ``jti``
values and credential digests must not appear in logs or events.
"""

from __future__ import annotations

import base64
import json
import logging
from typing import TYPE_CHECKING
from uuid import uuid4

import httpx
import pytest
from joserfc import jws
from sqlalchemy import select

from fracm.clients import token_digest
from fracm.resource_servers import ResourceServerDraft
from fracm.revocation import GrantFilter
from fracm.storage import InMemorySessionProvider
from fracm.token_endpoint import JWT_BEARER
from tests.e2e.app import build_app
from tests.e2e.browser import Browser
from tests.e2e.test_standalone_flow import authorize, exchange, final_query, sign_in_and_approve
from tests.security.test_authz_secrets import keys_for, server_logs
from tests.support.assertions import assertion
from tests.support.clients import AUTH, R4, REDIRECT, backend_draft, registry_settings
from tests.support.keys import rsa_key

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncEngine

    from fracm.storage import SessionProvider
    from tests.e2e.app import TestServer

pytestmark = pytest.mark.anyio

SETTINGS = registry_settings(
    introspection_endpoint=f"{AUTH}/introspect", revocation_endpoint=f"{AUTH}/revoke"
)


def _jti(token: str) -> str:
    return str(json.loads(jws.extract_compact(token.encode()).payload)["jti"])


async def _exercise(server: TestServer, backend_id: str) -> tuple[list[str], list[str]]:
    """Run every feature 004 flow; return the secret values and the identifiers to hide."""
    assert server.server.resource_servers is not None
    registry = server.server.resource_servers
    first = await registry.register(ResourceServerDraft("FHIR", frozenset({R4})))
    rotated = await registry.rotate_credential(first.resource_server.id)
    rs_id = rotated.resource_server.id
    await server.server.clients.create(backend_draft(client_id=backend_id), actor=None)
    signed = assertion(rsa_key("backend-rsa"), backend_id)
    async with Browser(server.app, base_url=AUTH, stop_at=REDIRECT) as browser:
        page = await authorize(browser, scope="launch/patient patient/*.rs offline_access")
        page = await sign_in_and_approve(browser, page)
        user = (await exchange(browser, final_query(page)["code"])).json()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(server.app), base_url=AUTH) as http:
        backend = (
            await http.post(
                "/token",
                data={
                    "grant_type": "client_credentials",
                    "scope": "system/Observation.rs",
                    "client_assertion_type": JWT_BEARER,
                    "client_assertion": signed,
                },
            )
        ).json()
        for token in (user["access_token"], user["refresh_token"], backend["access_token"]):
            await http.post(
                "/introspect",
                data={"token": token},
                headers={"Authorization": f"Bearer {first.credential}"},
            )
            basic = base64.b64encode(f"{rs_id}:{rotated.credential}".encode()).decode()
            await http.post(
                "/introspect", data={"token": token}, headers={"Authorization": f"Basic {basic}"}
            )
        await http.post("/revoke", data={"token": user["access_token"], "client_id": "app"})
        await http.post("/revoke", data={"token": user["refresh_token"], "client_id": "app"})
        await http.post(
            "/introspect",
            data={"token": user["access_token"]},
            headers={"Authorization": "Bearer frs_wrong-credential-for-logs"},
        )
    assert server.server.grants is not None
    await server.server.grants.revoke(GrantFilter(client_id=backend_id), actor="ops")
    secrets = [
        first.credential,
        rotated.credential,
        signed,
        user["access_token"],
        user["refresh_token"],
        backend["access_token"],
    ]
    hidden = [
        _jti(user["access_token"]),
        _jti(backend["access_token"]),
        token_digest(first.credential).hex(),
        token_digest(rotated.credential).hex(),
        token_digest(user["refresh_token"]).hex(),
    ]
    return secrets, hidden


def _assert_absent(values: list[str], *haystacks: str) -> None:
    for value in values:
        assert len(value) >= 20, value
        for haystack in haystacks:
            assert value not in haystack


async def _server(sessions: SessionProvider) -> TestServer:
    return await build_app(sessions, settings=SETTINGS, keys=keys_for(sessions))


async def test_memory_backend(caplog: pytest.LogCaptureFixture) -> None:
    sessions = InMemorySessionProvider()
    server = await _server(sessions)
    with caplog.at_level(logging.DEBUG):
        secrets, hidden = await _exercise(server, "svc")
    logs, events = server_logs(caplog), repr(server.recorder.events)
    kinds = {e.type.value for e in server.recorder.events}
    assert {"token-introspected", "token-revoked", "grants-revoked", "token-issued"} <= kinds
    _assert_absent(secrets, logs, events, repr(vars(sessions.store)))
    _assert_absent(hidden, logs, events)


@pytest.mark.postgres
async def test_postgres_rows(pg_engine: AsyncEngine, caplog: pytest.LogCaptureFixture) -> None:
    from fracm.db import session_provider  # noqa: PLC0415
    from fracm.db import tables as t  # noqa: PLC0415

    sessions = session_provider(pg_engine)
    server = await _server(sessions)
    backend_id = f"leak-{uuid4().hex[:8]}"
    try:
        with caplog.at_level(logging.DEBUG):
            secrets, hidden = await _exercise(server, backend_id)
        async with pg_engine.connect() as connection:
            rows = [
                repr((await connection.execute(select(table))).all())
                for table in t.metadata.sorted_tables
            ]
        logs, events = server_logs(caplog), repr(server.recorder.events)
        _assert_absent(secrets, logs, events, *rows)
        _assert_absent(hidden, logs, events)
    finally:
        async with pg_engine.begin() as connection:
            for owner in ("app", backend_id):
                for table in (t.access_token, t.refresh_family, t.client_assertion_jti):
                    await connection.execute(table.delete().where(table.c.client_id == owner))
                await connection.execute(t.client.delete().where(t.client.c.client_id == owner))
            await connection.execute(t.resource_server.delete())
            await connection.execute(t.auth_session.delete())
            await connection.execute(t.signing_key.delete())
