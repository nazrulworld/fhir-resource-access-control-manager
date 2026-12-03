"""SC-008 / SC-010: no credential leaks into logs, events, reprs or rows; keys are encrypted."""

from __future__ import annotations

import base64
import logging
from typing import TYPE_CHECKING
from urllib.parse import parse_qs, urlencode, urlsplit
from uuid import uuid4

import pytest
from pydantic import SecretStr
from sqlalchemy import select

from fracm.clients import ClientType
from fracm.config import KeySettings
from fracm.keys import DatabaseKeyProvider, KeyProviderError, unwrap_private_key
from fracm.keys import database as key_database
from fracm.oauth import TokenEndpointAuthMethod
from fracm.storage import InMemorySessionProvider
from tests.e2e.app import SCOPE, build_app
from tests.e2e.browser import Browser
from tests.e2e.test_standalone_flow import PARAMS
from tests.support.app import ADMIN
from tests.support.authz import PASSWORD, VERIFIER
from tests.support.clients import AUTH, REDIRECT, public_draft, registry_settings

if TYPE_CHECKING:
    from joserfc.jwk import RSAKey
    from sqlalchemy.ext.asyncio import AsyncEngine

    from fracm.storage import SessionProvider
    from tests.e2e.app import TestServer

pytestmark = pytest.mark.anyio
MASTER = {"m": SecretStr(base64.b64encode(b"m" * 32).decode())}


@pytest.fixture(autouse=True)
def fast_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    real = key_database.generate_rsa_key

    def fast(bits: int) -> tuple[RSAKey, bytes]:
        del bits
        return real(2048)

    monkeypatch.setattr(key_database, "generate_rsa_key", fast)


def keys_for(sessions: SessionProvider) -> DatabaseKeyProvider:
    return DatabaseKeyProvider(
        settings=KeySettings(master_keys=MASTER, active_master_key_id="m"), sessions=sessions
    )


async def exercise(server: TestServer, client_id: str) -> list[str]:
    """Run an EHR launch with a confidential client, a code exchange and two refreshes."""
    secrets: list[str] = []
    _, issued = await server.server.clients.create(
        public_draft(
            client_id=client_id,
            scope=SCOPE,
            client_type=ClientType.CONFIDENTIAL_SYMMETRIC,
            token_endpoint_auth_method=TokenEndpointAuthMethod.CLIENT_SECRET_POST,
        ),
        actor=None,
    )
    assert issued is not None
    client_secret = issued.value.reveal()
    secrets.append(client_secret)
    async with Browser(server.app, base_url=AUTH, stop_at=REDIRECT) as browser:
        created = await browser.http.post(
            "/launches",
            json={"client_id": client_id, "user_id": "alice", "patient": "p1"},
            headers=ADMIN,
        )
        launch = created.json()["launch"]
        query = {
            **PARAMS,
            "client_id": client_id,
            "scope": "launch launch/patient patient/*.rs openid fhirUser offline_access",
            "launch": launch,
        }
        page = await browser.get("/authorize?" + urlencode(query))
        secrets += [v for form in page.forms for v in form.fields.get("csrf", [])]
        page = await browser.submit(page, {"username": "alice", "password": PASSWORD})
        secrets += [v for form in page.forms for v in form.fields.get("csrf", [])]
        page = await browser.submit(page, button=("decision", "approve"))
        code = parse_qs(urlsplit(page.url).query)["code"][0]
        secrets += [launch, code, *browser.http.cookies.values()]
        form = {"client_id": client_id, "client_secret": client_secret}
        body = (
            await browser.http.post(
                "/token",
                data={
                    **form,
                    "grant_type": "authorization_code",
                    "code": code,
                    "redirect_uri": REDIRECT,
                    "code_verifier": VERIFIER,
                },
            )
        ).json()
        secrets += [body["access_token"], body["refresh_token"]]
        refresh = body["refresh_token"]
        for _ in range(2):
            body = (
                await browser.http.post(
                    "/token",
                    data={**form, "grant_type": "refresh_token", "refresh_token": refresh},
                )
            ).json()
            refresh = body["refresh_token"]
            secrets += [body["access_token"], refresh]
    return secrets


def server_logs(caplog: pytest.LogCaptureFixture) -> str:
    """Log lines written by the server (the test client's own httpx request logs excluded)."""
    return "\n".join(r.getMessage() for r in caplog.records if not r.name.startswith("httpx"))


def assert_absent(secrets: list[str], *haystacks: str) -> None:
    assert len(secrets) >= 10
    for secret in secrets:
        assert len(secret) >= 32, secret
        for haystack in haystacks:
            assert secret not in haystack
    for haystack in haystacks:
        assert PASSWORD not in haystack


async def test_memory_backend(caplog: pytest.LogCaptureFixture) -> None:
    sessions = InMemorySessionProvider()
    server = await build_app(
        sessions,
        settings=registry_settings(extra_auth_methods=("client_secret_post",)),
        keys=keys_for(sessions),
    )
    with caplog.at_level(logging.DEBUG):
        secrets = await exercise(server, "secretive")
    store = sessions.store
    assert_absent(secrets, server_logs(caplog), repr(server.recorder.events), repr(vars(store)))
    for key in store.signing_keys.values():
        der = unwrap_private_key(
            key.encrypted_private_key,
            key.nonce,
            master_key=b"m" * 32,
            kid=key.kid,
            master_key_id="m",
        )
        assert der[:64] not in key.encrypted_private_key
        assert b"PRIVATE KEY" not in key.encrypted_private_key
        assert "d" not in key.public_jwk


@pytest.mark.postgres
async def test_postgres_rows(pg_engine: AsyncEngine, caplog: pytest.LogCaptureFixture) -> None:
    from fracm.db import session_provider  # noqa: PLC0415
    from fracm.db import tables as t  # noqa: PLC0415

    sessions = session_provider(pg_engine)
    server = await build_app(
        sessions,
        settings=registry_settings(extra_auth_methods=("client_secret_post",)),
        keys=keys_for(sessions),
        register_client=False,
    )
    client_id = f"sec-{uuid4().hex[:8]}"
    try:
        with caplog.at_level(logging.DEBUG):
            secrets = await exercise(server, client_id)
        async with pg_engine.connect() as connection:
            rows = [
                repr((await connection.execute(select(table))).all())
                for table in t.metadata.sorted_tables
            ]
        assert_absent(secrets, server_logs(caplog), repr(server.recorder.events), *rows)
    finally:
        async with pg_engine.begin() as connection:
            await connection.execute(t.client.delete().where(t.client.c.client_id == client_id))
            for table in (t.access_token, t.refresh_family, t.client_assertion_jti):
                await connection.execute(table.delete().where(table.c.client_id == client_id))
            await connection.execute(t.auth_session.delete())
            await connection.execute(t.signing_key.delete())


async def test_wrong_master_key_fails_before_serving() -> None:
    sessions = InMemorySessionProvider()
    await keys_for(sessions).ensure_current()
    wrong = DatabaseKeyProvider(
        settings=KeySettings(
            master_keys={"m": SecretStr(base64.b64encode(b"x" * 32).decode())},
            active_master_key_id="m",
        ),
        sessions=sessions,
    )
    from fracm.server import smart_server  # noqa: PLC0415
    from tests.support.authz import FakeAuthenticator, FakeDirectory  # noqa: PLC0415
    from tests.support.clients import FakeClock  # noqa: PLC0415

    server = smart_server(
        settings=registry_settings(),
        sessions=sessions,
        keys=wrong,
        authenticator=FakeAuthenticator(FakeClock()),
        directory=FakeDirectory(),
    )
    with pytest.raises(KeyProviderError):
        await server.startup()
