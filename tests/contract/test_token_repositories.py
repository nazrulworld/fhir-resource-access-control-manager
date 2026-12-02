"""Contract tests for initial access token and registration token repositories."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING
from uuid import uuid4

import anyio
import pytest

from fracm.clients import InitialAccessToken, SessionProvider, token_digest, validate_client
from tests.support.clients import public_draft, registry_settings

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncEngine

pytestmark = pytest.mark.anyio
NOW = datetime(2026, 12, 2, 12, 0, tzinfo=UTC)


def token(**overrides: object) -> InitialAccessToken:
    data: dict[str, object] = {
        "id": uuid4(),
        "token_digest": token_digest(str(uuid4())),
        "profile": "default",
        "max_uses": 1,
        "uses": 0,
        "expires_at": NOW + timedelta(hours=1),
        "created_at": NOW,
    }
    data.update(overrides)
    return InitialAccessToken(**data)  # type: ignore[arg-type]


async def test_initial_access_token_lifecycle(sessions: SessionProvider) -> None:
    first = token(description="ops", created_by="admin")
    second = token(created_at=NOW + timedelta(minutes=1), max_uses=2)
    async with sessions() as uow:
        await uow.initial_access_tokens.add(first)
        await uow.initial_access_tokens.add(second)
    async with sessions() as uow:
        found = await uow.initial_access_tokens.find_active(first.token_digest, NOW)
        assert found == first
        assert await uow.initial_access_tokens.find_active(b"x" * 32, NOW) is None
        assert (
            await uow.initial_access_tokens.find_active(
                first.token_digest, NOW + timedelta(hours=2)
            )
            is None
        )
        assert [t.id for t in await uow.initial_access_tokens.list()] == [second.id, first.id]
        assert await uow.initial_access_tokens.consume(first.id, NOW)
        assert not await uow.initial_access_tokens.consume(first.id, NOW)
        assert await uow.initial_access_tokens.find_active(first.token_digest, NOW) is None
        assert await uow.initial_access_tokens.consume(second.id, NOW)
        assert await uow.initial_access_tokens.revoke(second.id, NOW)
        assert not await uow.initial_access_tokens.consume(second.id, NOW)
        assert not await uow.initial_access_tokens.revoke(uuid4(), NOW)
        assert not await uow.initial_access_tokens.consume(uuid4(), NOW)
        listed = {t.id: t for t in await uow.initial_access_tokens.list()}
        assert listed[second.id].revoked_at == NOW
        assert listed[first.id].uses == 1


async def test_registration_tokens_and_cascade(sessions: SessionProvider) -> None:
    client = validate_client(public_draft(client_id="dyn"), registry_settings(), now=NOW)
    async with sessions() as uow:
        await uow.clients.add(client, None)
        await uow.registration_tokens.set("dyn", token_digest("one"), NOW)
        assert await uow.registration_tokens.find_client(token_digest("one")) == "dyn"
        await uow.registration_tokens.set("dyn", token_digest("two"), NOW)
        assert await uow.registration_tokens.find_client(token_digest("one")) is None
        assert await uow.registration_tokens.find_client(token_digest("two")) == "dyn"
        await uow.registration_tokens.delete("dyn")
        assert await uow.registration_tokens.find_client(token_digest("two")) is None
        await uow.registration_tokens.set("dyn", token_digest("three"), NOW)
        await uow.clients.delete("dyn")
        assert await uow.registration_tokens.find_client(token_digest("three")) is None


@pytest.mark.postgres
async def test_concurrent_consume_is_atomic_on_postgres(pg_engine: AsyncEngine) -> None:
    from fracm.db import session_provider  # noqa: PLC0415

    sessions = session_provider(pg_engine)
    single = token()
    async with sessions() as uow:
        await uow.initial_access_tokens.add(single)
    results: list[bool] = []

    async def consume() -> None:
        async with sessions() as uow:
            results.append(await uow.initial_access_tokens.consume(single.id, NOW))

    try:
        async with anyio.create_task_group() as group:
            for _ in range(5):
                group.start_soon(consume)
        assert sorted(results) == [False, False, False, False, True]
    finally:
        async with pg_engine.begin() as connection:
            from fracm.db.tables import initial_access_token  # noqa: PLC0415

            await connection.execute(
                initial_access_token.delete().where(initial_access_token.c.id == single.id)
            )


async def test_memory_concurrent_consume_is_atomic() -> None:
    from fracm.clients import InMemorySessionProvider  # noqa: PLC0415

    sessions = InMemorySessionProvider()
    single = replace(token(), max_uses=2)
    async with sessions() as uow:
        await uow.initial_access_tokens.add(single)
    results: list[bool] = []

    async def consume() -> None:
        async with sessions() as uow:
            results.append(await uow.initial_access_tokens.consume(single.id, NOW))

    async with anyio.create_task_group() as group:
        for _ in range(4):
            group.start_soon(consume)
    assert sorted(results) == [False, False, True, True]
