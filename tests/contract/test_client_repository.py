"""Repository contract suite: the in-memory and PostgreSQL backends must behave the same."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from fracm.clients import (
    Client,
    ClientConflictError,
    ClientStatus,
    ClientType,
    DuplicateClientError,
    SecretState,
    SessionProvider,
    validate_client,
)
from tests.support.clients import public_draft, registry_settings
from tests.support.keys import public_jwks, rsa_key

pytestmark = pytest.mark.anyio
T0 = datetime(2026, 12, 2, 12, 0, tzinfo=UTC)
SETTINGS = registry_settings()


def make_client(n: int, **draft_overrides: object) -> Client:
    return validate_client(
        public_draft(client_id=f"client-{n:03d}", **draft_overrides),
        SETTINGS,
        now=T0 + timedelta(seconds=n),
    )


async def test_add_get_and_round_trip(sessions: SessionProvider) -> None:
    client = make_client(
        1,
        metadata={"client_name#de": "Demo", "contacts": ["a@example.org"], "x": {"y": [1, 2]}},
        allowed_audiences=("https://ehr.example.org/r4",),
        launch_uri="https://app.example.org/launch",
    )
    async with sessions() as uow:
        await uow.clients.add(client, None)
    async with sessions() as uow:
        loaded = await uow.clients.get(client.client_id)
        assert await uow.clients.get("missing") is None
    assert loaded == client
    assert loaded is not None
    assert loaded.created_at == client.created_at


async def test_asymmetric_round_trip(sessions: SessionProvider) -> None:
    client = validate_client(
        public_draft(
            client_id="asym",
            client_type=ClientType.CONFIDENTIAL_ASYMMETRIC,
            grant_types=("client_credentials",),
            redirect_uris=(),
            scope="system/*.rs",
            jwks=public_jwks(rsa_key()),
        ),
        SETTINGS,
        now=T0,
    )
    async with sessions() as uow:
        await uow.clients.add(client, None)
    async with sessions() as uow:
        assert await uow.clients.get("asym") == client


async def test_duplicate(sessions: SessionProvider) -> None:
    async with sessions() as uow:
        await uow.clients.add(make_client(1), None)
    with pytest.raises(DuplicateClientError):
        async with sessions() as uow:
            await uow.clients.add(make_client(1), None)


async def test_failed_unit_of_work_rolls_back(sessions: SessionProvider) -> None:
    with pytest.raises(RuntimeError):  # noqa: PT012 - the raise must happen inside the unit of work
        async with sessions() as uow:
            await uow.clients.add(make_client(1), None)
            raise RuntimeError
    async with sessions() as uow:
        assert await uow.clients.get("client-001") is None


async def test_list_page_order_filters_and_keyset(sessions: SessionProvider) -> None:
    async with sessions() as uow:
        for n in (3, 1, 2):
            await uow.clients.add(make_client(n), None)
        disabled = replace(make_client(4), status=ClientStatus.DISABLED)
        await uow.clients.add(disabled, None)
    async with sessions() as uow:
        first = await uow.clients.list_page(status=None, client_type=None, limit=2, after=None)
        assert [c.client_id for c in first] == ["client-001", "client-002"]
        last = first[-1]
        rest = await uow.clients.list_page(
            status=None, client_type=None, limit=10, after=(last.created_at, last.client_id)
        )
        assert [c.client_id for c in rest] == ["client-003", "client-004"]
        active = await uow.clients.list_page(
            status=ClientStatus.ACTIVE, client_type=ClientType.PUBLIC, limit=10, after=None
        )
        assert len(active) == 3
        none = await uow.clients.list_page(
            status=None, client_type=ClientType.CONFIDENTIAL_SYMMETRIC, limit=10, after=None
        )
        assert none == []


async def test_update_with_version(sessions: SessionProvider) -> None:
    client = make_client(1)
    async with sessions() as uow:
        await uow.clients.add(client, None)
    changed = replace(client, client_name="Renamed", version=2)
    async with sessions() as uow:
        await uow.clients.update(changed, expected_version=1)
    with pytest.raises(ClientConflictError):
        async with sessions() as uow:
            await uow.clients.update(replace(changed, version=3), expected_version=1)
    with pytest.raises(ClientConflictError):
        async with sessions() as uow:
            await uow.clients.update(make_client(9), expected_version=1)
    async with sessions() as uow:
        stored = await uow.clients.get(client.client_id)
    assert stored is not None
    assert stored.client_name == "Renamed"
    assert stored.version == 2


async def test_secret_state_and_delete(sessions: SessionProvider) -> None:
    client = make_client(1)
    state = SecretState("$argon2id$v=19$m=1,t=1,p=1$x$y", expires_at=T0)
    async with sessions() as uow:
        await uow.clients.add(client, state)
        assert await uow.clients.get_secret_state(client.client_id) == state
        rotated = SecretState("new", previous_verifier="old", previous_valid_until=T0)
        await uow.clients.set_secret_state(client.client_id, rotated)
        assert await uow.clients.get_secret_state(client.client_id) == rotated
        await uow.clients.set_secret_state(client.client_id, None)
        assert await uow.clients.get_secret_state(client.client_id) is None
    async with sessions() as uow:
        assert await uow.clients.delete(client.client_id)
        assert not await uow.clients.delete(client.client_id)
        assert await uow.clients.get(client.client_id) is None
