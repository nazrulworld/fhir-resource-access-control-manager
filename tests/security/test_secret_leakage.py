"""SC-008: credentials appear only in the single response that issues them."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

import httpx
import pytest
from sqlalchemy import select, text

from fracm.clients import InMemorySessionProvider
from fracm.db import session_provider
from fracm.db.tables import client, initial_access_token, registration_access_token
from tests.support.app import ADMIN, AppHarness, build_app
from tests.support.clients import REDIRECT

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncEngine

pytestmark = pytest.mark.anyio
META = {"redirect_uris": [REDIRECT], "scope": "launch/patient patient/*.rs"}


async def exercise(app: AppHarness) -> tuple[list[str], list[str]]:
    """Run every credential-issuing flow. Return (issued secrets, client ids)."""
    secrets: list[str] = []
    ids: list[str] = []
    async with app.client() as http:
        created = await http.post(
            "/admin/clients", json={**META, "client_type": "confidential-symmetric"}, headers=ADMIN
        )
        body = created.json()
        secrets.append(body["client_secret"])
        ids.append(body["client_id"])
        rotate_path = f"/admin/clients/{body['client_id']}/rotate-secret"
        rotated = await http.post(rotate_path, headers=ADMIN)
        secrets.append(rotated.json()["client_secret"])
        issued = await http.post(
            "/admin/initial-access-tokens", json={"expires_in": 600, "max_uses": 2}, headers=ADMIN
        )
        token = issued.json()["token"]
        secrets.append(token)
        registered = await http.post(
            "/register",
            json={**META, "token_endpoint_auth_method": "client_secret_basic"},
            headers={"Authorization": f"Bearer {token}"},
        )
        dyn = registered.json()
        secrets.extend([dyn["client_secret"], dyn["registration_access_token"]])
        ids.append(dyn["client_id"])
        path = httpx.URL(dyn["registration_client_uri"]).path
        auth = {"Authorization": f"Bearer {dyn['registration_access_token']}"}
        await http.get(path, headers=auth)
        await http.put(path, json={**META, "client_id": dyn["client_id"]}, headers=auth)
        listed = await http.get("/admin/initial-access-tokens", headers=ADMIN)
        assert token not in listed.text
        for cid in ids:
            view = (await http.get(f"/admin/clients/{cid}", headers=ADMIN)).text
            assert all(s not in view for s in secrets)
    assert await app.clients.verify_secret(ids[0], secrets[1])
    return secrets, ids


def assert_absent(secrets: list[str], *haystacks: str) -> None:
    for secret in secrets:
        assert len(secret) >= 43
        for haystack in haystacks:
            assert secret not in haystack


async def test_memory_backend(caplog: pytest.LogCaptureFixture) -> None:
    sessions = InMemorySessionProvider()
    app = build_app(sessions)
    with caplog.at_level(logging.DEBUG):
        secrets, ids = await exercise(app)
    store = sessions.store
    clients = [await app.clients.get(cid) for cid in ids]
    assert_absent(
        secrets,
        caplog.text,
        repr(app.listener.events),
        repr(clients),
        repr(store.clients),
        repr(store.secrets),
        repr(store.initial_access_tokens),
        repr(store.registration_tokens),
    )


@pytest.mark.postgres
async def test_postgres_rows(pg_engine: AsyncEngine, caplog: pytest.LogCaptureFixture) -> None:
    app = build_app(session_provider(pg_engine))
    with caplog.at_level(logging.DEBUG):
        secrets, ids = await exercise(app)
    try:
        async with pg_engine.connect() as connection:
            rows = [
                repr((await connection.execute(select(table))).all())
                for table in (client, registration_access_token, initial_access_token)
            ]
        assert_absent(secrets, caplog.text, repr(app.listener.events), *rows)
    finally:
        async with pg_engine.begin() as connection:
            await connection.execute(text("DELETE FROM fracm_initial_access_token"))
            await connection.execute(client.delete().where(client.c.client_id.in_(ids)))
