"""Contract tests for the feature 004 token-lifecycle repository methods (memory and PostgreSQL)."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

import pytest

from fracm.clients import ClientStatus, token_digest, validate_client
from fracm.storage.records import (
    AccessTokenRecord,
    ConsentRecord,
    RefreshFamily,
    RefreshTokenRecord,
)
from tests.support.clients import public_draft, registry_settings

if TYPE_CHECKING:
    from fracm.storage import SessionProvider

pytestmark = pytest.mark.anyio
NOW = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)
LATER = NOW + timedelta(hours=1)
AUD = "https://ehr.example.org/r4"


async def _clients(sessions: SessionProvider, *ids: str) -> None:
    async with sessions() as uow:
        for client_id in ids:
            client = validate_client(
                public_draft(client_id=client_id), registry_settings(), now=NOW
            )
            await uow.clients.add(client, None)


def _access(client_id: str, **overrides: object) -> AccessTokenRecord:
    data: dict[str, object] = {
        "jti": f"jti-{uuid4()}",
        "client_id": client_id,
        "aud": AUD,
        "scopes": "patient/*.rs",
        "issued_at": NOW,
        "expires_at": LATER,
        "user_id": "u1",
        "context": {"launch": {"patient": "p1"}, "fhirUser": None},
    }
    data.update(overrides)
    return AccessTokenRecord(**data)  # type: ignore[arg-type]


def _family(client_id: str, **overrides: object) -> RefreshFamily:
    data: dict[str, object] = {
        "id": uuid4(),
        "client_id": client_id,
        "user_id": "u1",
        "aud": AUD,
        "scopes": "patient/*.rs offline_access",
        "kind": "offline",
        "code_id": uuid4(),
        "auth_time": NOW,
        "created_at": NOW,
        "absolute_expires_at": NOW + timedelta(days=30),
    }
    data.update(overrides)
    return RefreshFamily(**data)  # type: ignore[arg-type]


async def test_access_inspect_reports_client_activity(sessions: SessionProvider) -> None:
    await _clients(sessions, "app", "gone")
    live, orphan = _access("app"), _access("gone")
    async with sessions() as uow:
        await uow.access_tokens.add(live)
        await uow.access_tokens.add(orphan)
        await uow.clients.delete("gone")
    async with sessions() as uow:
        assert await uow.access_tokens.inspect(live.jti) == (live, True)
        assert await uow.access_tokens.inspect(orphan.jti) == (orphan, False)
        assert await uow.access_tokens.inspect("missing") is None
        client = await uow.clients.get("app")
        assert client is not None
        disabled = replace(client, status=ClientStatus.DISABLED, version=client.version + 1)
        await uow.clients.update(disabled, expected_version=client.version)
    async with sessions() as uow:
        assert await uow.access_tokens.inspect(live.jti) == (live, False)


async def test_revoke_one_access_token(sessions: SessionProvider) -> None:
    await _clients(sessions, "app")
    first, second = _access("app"), _access("app")
    async with sessions() as uow:
        await uow.access_tokens.add(first)
        await uow.access_tokens.add(second)
        assert await uow.access_tokens.revoke(first.jti, NOW)
        assert not await uow.access_tokens.revoke(first.jti, LATER)
        assert not await uow.access_tokens.revoke("missing", NOW)
        stored = await uow.access_tokens.get(first.jti)
        assert stored is not None
        assert stored.revoked_at == NOW
        other = await uow.access_tokens.get(second.jti)
        assert other is not None
        assert other.revoked_at is None


async def test_standalone_listing_and_bulk_revocation(sessions: SessionProvider) -> None:
    await _clients(sessions, "app", "other")
    family_id = uuid4()
    mine = _access("app", issued_at=NOW - timedelta(minutes=1))
    backend = _access("app", user_id=None, context={})
    other_user = _access("app", user_id="u2")
    other_client = _access("other")
    expired = _access("app", expires_at=NOW)
    revoked = _access("app", revoked_at=NOW)
    in_family = _access("app", refresh_family_id=family_id)
    async with sessions() as uow:
        for record in (mine, backend, other_user, other_client, expired, revoked, in_family):
            await uow.access_tokens.add(record)
    async with sessions() as uow:
        repo = uow.access_tokens
        listed = await repo.list_standalone_active(user_id="u1", client_id=None, now=NOW)
        assert [t.jti for t in listed] == [mine.jti, other_client.jti]
        by_client = await repo.list_standalone_active(user_id=None, client_id="app", now=NOW)
        assert {t.jti for t in by_client} == {mine.jti, backend.jti, other_user.jti}
        both = await repo.list_standalone_active(user_id="u1", client_id="app", now=NOW)
        assert [t.jti for t in both] == [mine.jti]
        with pytest.raises(ValueError, match="filter"):
            await repo.revoke_standalone(user_id=None, client_id=None, now=NOW)
        assert await repo.revoke_standalone(user_id="u1", client_id="app", now=NOW) == 1
        assert await repo.revoke_standalone(user_id=None, client_id="app", now=NOW) == 2
        assert await repo.revoke_standalone(user_id="u1", client_id=None, now=NOW) == 1
        assert await repo.list_standalone_active(user_id=None, client_id=None, now=NOW) == []
        untouched = await repo.get(in_family.jti)
        assert untouched is not None
        assert untouched.revoked_at is None


async def test_refresh_inspect_returns_token_family_and_activity(sessions: SessionProvider) -> None:
    await _clients(sessions, "app")
    family = _family("app", context={"launch": {"patient": "p1"}}, session_id=uuid4(), nonce="n")
    digest = token_digest("refresh-1")
    token = RefreshTokenRecord(
        token_digest=digest, family_id=family.id, issued_at=NOW, idle_expires_at=LATER
    )
    async with sessions() as uow:
        await uow.refresh_tokens.create_family(family)
        await uow.refresh_tokens.add_token(token)
    async with sessions() as uow:
        assert await uow.refresh_tokens.inspect(digest) == (token, family, True)
        assert await uow.refresh_tokens.inspect(token_digest("nope")) is None
        await uow.clients.delete("app")
    async with sessions() as uow:
        assert await uow.refresh_tokens.inspect(digest) == (token, family, False)


async def test_family_listing_and_bulk_revocation(sessions: SessionProvider) -> None:
    await _clients(sessions, "app", "other")
    older = _family("app", created_at=NOW - timedelta(days=1))
    newer = _family("app", kind="online")
    other_user = _family("app", user_id="u2")
    other_client = _family("other")
    expired = _family("app", absolute_expires_at=NOW)
    revoked = _family("app", revoked_at=NOW)
    async with sessions() as uow:
        for family in (older, newer, other_user, other_client, expired, revoked):
            await uow.refresh_tokens.create_family(family)
    async with sessions() as uow:
        repo = uow.refresh_tokens
        listed = await repo.list_active_families(user_id="u1", client_id="app", now=NOW)
        assert [f.id for f in listed] == [older.id, newer.id]
        everyone = await repo.list_active_families(user_id=None, client_id=None, now=NOW)
        assert {f.id for f in everyone} == {older.id, newer.id, other_user.id, other_client.id}
        with pytest.raises(ValueError, match="filter"):
            await repo.revoke_families(user_id=None, client_id=None, now=NOW)
        revoked_ids: set[UUID] = set(
            await repo.revoke_families(user_id="u1", client_id="app", now=NOW)
        )
        assert revoked_ids == {older.id, newer.id}
        assert set(await repo.revoke_families(user_id=None, client_id="app", now=NOW)) == {
            other_user.id
        }
        assert await repo.revoke_families(user_id="u1", client_id=None, now=NOW) == [
            other_client.id
        ]
        stale = await repo.get_family(expired.id)
        assert stale is not None
        assert stale.revoked_at is None


async def test_delete_consent_for_client(sessions: SessionProvider) -> None:
    await _clients(sessions, "app", "other")

    def consent(user_id: str, client_id: str) -> ConsentRecord:
        return ConsentRecord(user_id, client_id, "patient/*.rs", NOW, LATER)

    async with sessions() as uow:
        for user_id, client_id in (("u1", "app"), ("u2", "app"), ("u1", "other")):
            await uow.consents.put(consent(user_id, client_id))
        assert await uow.consents.delete_for_client("app") == 2
        assert await uow.consents.delete_for_client("app") == 0
        assert await uow.consents.get("u1", "other") is not None
