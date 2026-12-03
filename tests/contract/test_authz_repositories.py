"""Contract tests for the feature 003 repositories (memory and PostgreSQL)."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

import anyio
import pytest

from fracm.clients import token_digest, validate_client
from fracm.storage import InMemorySessionProvider
from fracm.storage.records import (
    AccessTokenRecord,
    AuthorizationCodeRecord,
    AuthSession,
    ConsentRecord,
    LaunchRecord,
    RefreshFamily,
    RefreshTokenRecord,
    StoredSigningKey,
    TransactionRecord,
)
from tests.support.clients import public_draft, registry_settings

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Awaitable, Callable

    from fracm.storage import SessionProvider
    from tests.support.postgres import EnginePool, PostgresServer

pytestmark = pytest.mark.anyio
NOW = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)
LATER = NOW + timedelta(hours=1)


def _digest() -> bytes:
    return token_digest(str(uuid4()))


async def _client(sessions: SessionProvider, client_id: str = "app") -> str:
    client = validate_client(public_draft(client_id=client_id), registry_settings(), now=NOW)
    async with sessions() as uow:
        await uow.clients.add(client, None)
    return client_id


def _key(kid: str, status: str = "active", minute: int = 0) -> StoredSigningKey:
    return StoredSigningKey(
        kid=kid,
        alg="RS256",
        status=status,  # type: ignore[arg-type]
        public_jwk={"kty": "RSA", "kid": kid},
        encrypted_private_key=b"ct",
        nonce=b"n" * 12,
        master_key_id="m1",
        created_at=NOW + timedelta(minutes=minute),
    )


def _code(client_id: str, **overrides: object) -> AuthorizationCodeRecord:
    data: dict[str, object] = {
        "id": uuid4(),
        "code_digest": _digest(),
        "client_id": client_id,
        "redirect_uri": "https://app.example.org/callback",
        "code_challenge": "c" * 43,
        "aud": "https://fhir.example.org/r4",
        "scopes": "launch/patient patient/*.rs",
        "context": {"patient": "123"},
        "user_id": "u1",
        "session_id": uuid4(),
        "auth_time": NOW,
        "created_at": NOW,
        "expires_at": NOW + timedelta(seconds=60),
        "requested_syntax": "v2",
        "nonce": "n-1",
    }
    data.update(overrides)
    return AuthorizationCodeRecord(**data)  # type: ignore[arg-type]


def _launch(client_id: str, **overrides: object) -> LaunchRecord:
    data: dict[str, object] = {
        "id": uuid4(),
        "launch_digest": _digest(),
        "client_id": client_id,
        "context": {"patient": "123"},
        "created_at": NOW,
        "expires_at": NOW + timedelta(minutes=5),
        "user_id": "u1",
    }
    data.update(overrides)
    return LaunchRecord(**data)  # type: ignore[arg-type]


def _family(client_id: str, code_id: UUID, **overrides: object) -> RefreshFamily:
    data: dict[str, object] = {
        "id": uuid4(),
        "client_id": client_id,
        "user_id": "u1",
        "aud": "https://fhir.example.org/r4",
        "scopes": "offline_access patient/*.rs",
        "kind": "offline",
        "code_id": code_id,
        "auth_time": NOW,
        "created_at": NOW,
        "absolute_expires_at": NOW + timedelta(days=90),
        "context": {"patient": "123"},
        "requested_syntax": "v2",
    }
    data.update(overrides)
    return RefreshFamily(**data)  # type: ignore[arg-type]


def _refresh(family_id: UUID, **overrides: object) -> RefreshTokenRecord:
    data: dict[str, object] = {
        "token_digest": _digest(),
        "family_id": family_id,
        "issued_at": NOW,
        "idle_expires_at": NOW + timedelta(days=30),
    }
    data.update(overrides)
    return RefreshTokenRecord(**data)  # type: ignore[arg-type]


def _access(client_id: str, **overrides: object) -> AccessTokenRecord:
    data: dict[str, object] = {
        "jti": str(uuid4()),
        "client_id": client_id,
        "aud": "https://fhir.example.org/r4",
        "scopes": "patient/*.rs",
        "issued_at": NOW,
        "expires_at": LATER,
        "user_id": "u1",
        "context": {"patient": "123"},
    }
    data.update(overrides)
    return AccessTokenRecord(**data)  # type: ignore[arg-type]


async def test_signing_keys(sessions: SessionProvider) -> None:
    async with sessions() as uow:
        await uow.signing_keys.lock_rotation()
        await uow.signing_keys.add(_key("b", "next", minute=1))
        await uow.signing_keys.add(_key("a", "active"))
    async with sessions() as uow:
        keys = await uow.signing_keys.list()
        assert [k.kid for k in keys] == ["a", "b"]
        assert keys[0] == _key("a", "active")
        await uow.signing_keys.update(replace(keys[0], status="retiring", demoted_at=NOW))
        await uow.signing_keys.update(replace(keys[1], status="active", activated_at=NOW))
    async with sessions() as uow:
        assert [(k.kid, k.status) for k in await uow.signing_keys.list()] == [
            ("a", "retiring"),
            ("b", "active"),
        ]


async def test_auth_sessions(sessions: SessionProvider) -> None:
    session = AuthSession(
        id=uuid4(),
        session_digest=_digest(),
        user_id="u1",
        auth_time=NOW,
        amr=("pwd", "otp"),
        created_at=NOW,
        last_seen=NOW,
        idle_expires_at=NOW + timedelta(minutes=30),
        expires_at=NOW + timedelta(hours=12),
    )
    async with sessions() as uow:
        await uow.auth_sessions.add(session)
    async with sessions() as uow:
        assert await uow.auth_sessions.find_active(session.session_digest, NOW) == session
        assert await uow.auth_sessions.find_active(_digest(), NOW) is None
        assert await uow.auth_sessions.get(session.id) == session
        assert await uow.auth_sessions.get(uuid4()) is None
        idle = NOW + timedelta(minutes=31)
        assert await uow.auth_sessions.find_active(session.session_digest, idle) is None
        await uow.auth_sessions.touch(session.id, NOW + timedelta(minutes=20), LATER)
        await uow.auth_sessions.touch(uuid4(), NOW, LATER)
        found = await uow.auth_sessions.find_active(session.session_digest, idle)
        assert found is not None
        assert found.last_seen == NOW + timedelta(minutes=20)
        assert await uow.auth_sessions.end(session.id, NOW)
        assert not await uow.auth_sessions.end(session.id, NOW)
        assert not await uow.auth_sessions.end(uuid4(), NOW)
        assert await uow.auth_sessions.find_active(session.session_digest, NOW) is None


async def test_transactions(sessions: SessionProvider) -> None:
    client_id = await _client(sessions)
    tx = TransactionRecord(
        id=uuid4(),
        browser_digest=_digest(),
        client_id=client_id,
        request={"state": "s", "scope": "openid"},
        status="pending",
        created_at=NOW,
        expires_at=NOW + timedelta(minutes=10),
    )
    stale = replace(tx, id=uuid4(), expires_at=NOW - timedelta(seconds=1))
    async with sessions() as uow:
        await uow.transactions.add(tx)
        await uow.transactions.add(stale)
    async with sessions() as uow:
        assert await uow.transactions.get(tx.id) == tx
        updated = replace(
            tx,
            status="context-ready",
            granted_scopes="openid",
            context={"patient": "1"},
            user_id="u1",
            session_id=uuid4(),
        )
        await uow.transactions.update(updated)
        assert await uow.transactions.get(tx.id) == updated
        assert await uow.transactions.purge_expired(NOW) == 1
        assert await uow.transactions.get(stale.id) is None
        await uow.transactions.delete(tx.id)
        assert await uow.transactions.get(tx.id) is None


async def test_launch_single_use(sessions: SessionProvider) -> None:
    client_id = await _client(sessions)
    launch = _launch(client_id)
    expired = _launch(client_id, expires_at=NOW)
    async with sessions() as uow:
        await uow.launches.add(launch)
        await uow.launches.add(expired)
    async with sessions() as uow:
        first = await uow.launches.consume_atomic(launch.launch_digest, NOW)
        assert first.status == "ok"
        assert first.record == replace(launch, used_at=NOW)
        again = await uow.launches.consume_atomic(launch.launch_digest, NOW)
        assert again.status == "replay"
        assert (await uow.launches.consume_atomic(expired.launch_digest, NOW)).status == (
            "not-found"
        )
        assert (await uow.launches.consume_atomic(_digest(), NOW)).status == "not-found"


async def test_code_redeem_and_replay(sessions: SessionProvider) -> None:
    client_id = await _client(sessions)
    code = _code(client_id)
    async with sessions() as uow:
        await uow.codes.add(code)
    async with sessions() as uow:
        redeemed = await uow.codes.redeem_atomic(code.code_digest, NOW)
        assert redeemed.status == "ok"
        assert redeemed.record == replace(code, used_at=NOW)
        replay = await uow.codes.redeem_atomic(code.code_digest, NOW)
        assert replay.status == "replay"
        assert replay.record is not None
        assert replay.record.id == code.id
        late = _code(client_id)
        await uow.codes.add(late)
        expired = await uow.codes.redeem_atomic(late.code_digest, NOW + timedelta(seconds=61))
        assert expired.status == "not-found"


async def test_access_tokens_and_refresh_families(sessions: SessionProvider) -> None:
    client_id = await _client(sessions)
    code_id = uuid4()
    session_id = uuid4()
    offline = _family(client_id, code_id)
    online = _family(client_id, uuid4(), kind="online", session_id=session_id, nonce="n")
    by_code = _access(client_id, code_id=code_id)
    by_family = _access(client_id, refresh_family_id=offline.id)
    current = _refresh(offline.id)
    async with sessions() as uow:
        await uow.refresh_tokens.create_family(offline)
        await uow.refresh_tokens.create_family(online)
        await uow.refresh_tokens.add_token(current)
        await uow.access_tokens.add(by_code)
        await uow.access_tokens.add(by_family)
    async with sessions() as uow:
        assert await uow.refresh_tokens.get_family(offline.id) == offline
        assert await uow.refresh_tokens.get_family(uuid4()) is None
        assert await uow.access_tokens.get(by_code.jti) == by_code
        assert await uow.access_tokens.get("missing") is None

        rotated = await uow.refresh_tokens.rotate_atomic(current.token_digest, NOW)
        assert rotated.status == "ok"
        assert rotated.record == replace(current, rotated_at=NOW)
        replay = await uow.refresh_tokens.rotate_atomic(current.token_digest, NOW)
        assert replay.status == "replay"
        assert replay.record is not None
        assert replay.record.family_id == offline.id
        stale = _refresh(offline.id, idle_expires_at=NOW)
        await uow.refresh_tokens.add_token(stale)
        assert (await uow.refresh_tokens.rotate_atomic(stale.token_digest, NOW)).status == (
            "not-found"
        )

        assert await uow.access_tokens.revoke_by_code(code_id, NOW) == 1
        assert await uow.access_tokens.revoke_by_code(code_id, NOW) == 0
        assert await uow.refresh_tokens.revoke_by_code(code_id, NOW) == [offline.id]
        assert await uow.refresh_tokens.revoke_by_code(code_id, NOW) == []
        assert not await uow.refresh_tokens.revoke_family(offline.id, NOW)
        assert await uow.access_tokens.revoke_by_family(offline.id, NOW) == 1
        family = await uow.refresh_tokens.get_family(offline.id)
        assert family is not None
        assert family.revoked_at == NOW
        assert await uow.refresh_tokens.revoke_by_session(uuid4(), NOW) == []
        assert await uow.refresh_tokens.revoke_by_session(session_id, NOW) == [online.id]
        assert not await uow.refresh_tokens.revoke_family(uuid4(), NOW)
        token = await uow.access_tokens.get(by_family.jti)
        assert token is not None
        assert token.revoked_at == NOW


async def test_offline_family_survives_session_end(sessions: SessionProvider) -> None:
    client_id = await _client(sessions)
    session_id = uuid4()
    offline = _family(client_id, uuid4(), session_id=session_id)
    async with sessions() as uow:
        await uow.refresh_tokens.create_family(offline)
        assert await uow.refresh_tokens.revoke_by_session(session_id, NOW) == []
        assert await uow.refresh_tokens.revoke_family(offline.id, NOW)


async def test_assertion_jti(sessions: SessionProvider) -> None:
    async with sessions() as uow:
        assert await uow.assertion_jtis.record("app", "j1", LATER, NOW)
        assert not await uow.assertion_jtis.record("app", "j1", LATER, NOW)
        assert await uow.assertion_jtis.record("other", "j1", LATER, NOW)
        assert await uow.assertion_jtis.record("app", "j2", NOW, NOW - timedelta(seconds=1))
    async with sessions() as uow:
        # An expired entry no longer blocks the jti.
        assert await uow.assertion_jtis.record("app", "j2", LATER, NOW)
        assert await uow.assertion_jtis.purge_expired(LATER) == 3
        assert await uow.assertion_jtis.purge_expired(LATER) == 0


async def test_consents_and_client_cascade(sessions: SessionProvider) -> None:
    client_id = await _client(sessions)
    other = await _client(sessions, "other")
    consent = ConsentRecord("u1", client_id, "patient/*.rs", NOW, LATER)
    async with sessions() as uow:
        await uow.consents.put(consent)
        await uow.consents.put(ConsentRecord("u1", other, "openid", NOW, LATER))
        await uow.consents.put(ConsentRecord("u2", other, "openid", NOW, LATER))
    async with sessions() as uow:
        assert await uow.consents.get("u1", client_id) == consent
        assert await uow.consents.get("u1", "missing") is None
        wider = replace(consent, scopes="patient/*.rs openid", granted_at=LATER)
        await uow.consents.put(wider)
        assert await uow.consents.get("u1", client_id) == wider
        assert await uow.consents.delete("u1", other) == 1
        assert await uow.consents.delete("u1", None) == 1
        assert await uow.consents.delete("u1", None) == 0
        launch = _launch(other)
        code = _code(other)
        await uow.launches.add(launch)
        await uow.codes.add(code)
        assert await uow.clients.delete(other)
        assert await uow.consents.get("u2", other) is None
        assert (await uow.launches.consume_atomic(launch.launch_digest, NOW)).status == (
            "not-found"
        )
        assert (await uow.codes.redeem_atomic(code.code_digest, NOW)).status == "not-found"


# --- concurrency: each single-use operation succeeds exactly once (SC-012) -------------------


@pytest.fixture(params=["memory", pytest.param("postgres", marks=pytest.mark.postgres)])
async def committing(
    request: pytest.FixtureRequest, postgres_server: PostgresServer, engine_pool: EnginePool
) -> AsyncIterator[tuple[SessionProvider, str]]:
    """Yield a committing provider and a unique client id; clean up PostgreSQL afterwards."""
    client_id = f"race-{uuid4()}"
    if request.param == "memory":
        sessions: SessionProvider = InMemorySessionProvider()
        await _client(sessions, client_id)
        yield sessions, client_id
        return
    from fracm.db import session_provider  # noqa: PLC0415
    from fracm.db import tables as t  # noqa: PLC0415

    engine = await engine_pool.get(postgres_server.url())
    sessions = session_provider(engine)
    await _client(sessions, client_id)
    try:
        yield sessions, client_id
    finally:
        async with engine.begin() as connection:
            await connection.execute(t.client.delete().where(t.client.c.client_id == client_id))
            for table in (t.access_token, t.refresh_family, t.client_assertion_jti):
                await connection.execute(table.delete().where(table.c.client_id == client_id))


async def _race(attempt: Callable[[], Awaitable[bool]]) -> list[bool]:
    results: list[bool] = []

    async def one() -> None:
        results.append(await attempt())

    async with anyio.create_task_group() as group:
        for _ in range(5):
            group.start_soon(one)
    return sorted(results)


ONCE = [False, False, False, False, True]


async def test_concurrent_launch_consume(committing: tuple[SessionProvider, str]) -> None:
    sessions, client_id = committing
    launch = _launch(client_id)
    async with sessions() as uow:
        await uow.launches.add(launch)

    async def attempt() -> bool:
        async with sessions() as uow:
            result = await uow.launches.consume_atomic(launch.launch_digest, NOW)
        return result.status == "ok"

    assert await _race(attempt) == ONCE


async def test_concurrent_code_redeem(committing: tuple[SessionProvider, str]) -> None:
    sessions, client_id = committing
    code = _code(client_id)
    async with sessions() as uow:
        await uow.codes.add(code)

    async def attempt() -> bool:
        async with sessions() as uow:
            result = await uow.codes.redeem_atomic(code.code_digest, NOW)
        return result.status == "ok"

    assert await _race(attempt) == ONCE


async def test_concurrent_refresh_rotate(committing: tuple[SessionProvider, str]) -> None:
    sessions, client_id = committing
    family = _family(client_id, uuid4())
    token = _refresh(family.id)
    async with sessions() as uow:
        await uow.refresh_tokens.create_family(family)
        await uow.refresh_tokens.add_token(token)

    async def attempt() -> bool:
        async with sessions() as uow:
            result = await uow.refresh_tokens.rotate_atomic(token.token_digest, NOW)
        return result.status == "ok"

    assert await _race(attempt) == ONCE


async def test_concurrent_jti_record(committing: tuple[SessionProvider, str]) -> None:
    sessions, client_id = committing

    async def attempt() -> bool:
        async with sessions() as uow:
            return await uow.assertion_jtis.record(client_id, "jti-1", LATER, NOW)

    assert await _race(attempt) == ONCE
