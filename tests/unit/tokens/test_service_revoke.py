"""Single-token and grant revocation in ``TokenService`` (RFC 7009 §2.1; FR-014, FR-015)."""

from __future__ import annotations

from datetime import timedelta
from uuid import uuid4

import pytest

from fracm.storage import InMemorySessionProvider
from fracm.storage.records import AccessTokenRecord, RefreshFamily
from tests.unit.tokens.test_service import NOW, R4, service

pytestmark = pytest.mark.anyio


def _token(jti: str, family: RefreshFamily | None = None) -> AccessTokenRecord:
    return AccessTokenRecord(
        jti,
        "app",
        R4,
        "patient/*.rs",
        NOW,
        NOW + timedelta(hours=1),
        user_id="u1",
        refresh_family_id=None if family is None else family.id,
    )


async def _seed(sessions: InMemorySessionProvider) -> tuple[RefreshFamily, RefreshFamily]:
    mine = RefreshFamily(
        uuid4(), "app", "u1", R4, "patient/*.rs", "offline", uuid4(), NOW, NOW, NOW
    )
    other = RefreshFamily(
        uuid4(), "app", "u1", R4, "patient/*.rs", "offline", uuid4(), NOW, NOW, NOW
    )
    async with sessions() as uow:
        for family in (mine, other):
            await uow.refresh_tokens.create_family(family)
        await uow.access_tokens.add(_token("a1", mine))
        await uow.access_tokens.add(_token("a2", mine))
        await uow.access_tokens.add(_token("b1", other))
        await uow.access_tokens.add(_token("solo"))
    return mine, other


@pytest.mark.smart("RFC7009-06")
async def test_revoke_access_token_revokes_only_that_token() -> None:
    sessions = InMemorySessionProvider()
    await _seed(sessions)
    tokens = service(sessions)
    assert await tokens.revoke_access_token("a1")
    assert not await tokens.revoke_access_token("a1")
    assert not await tokens.revoke_access_token("unknown")
    revoked = {j for j, t in sessions.store.access_tokens.items() if t.revoked_at is not None}
    assert revoked == {"a1"}


@pytest.mark.smart("RFC7009-03")
async def test_revoke_grant_ends_family_and_its_access_tokens() -> None:
    sessions = InMemorySessionProvider()
    mine, other = await _seed(sessions)
    tokens = service(sessions)
    assert await tokens.revoke_grant(mine.id)
    assert not await tokens.revoke_grant(mine.id)
    assert not await tokens.revoke_grant(uuid4())
    store = sessions.store
    assert store.refresh_families[mine.id].revoked_at == NOW
    assert store.refresh_families[other.id].revoked_at is None
    revoked = {j for j, t in store.access_tokens.items() if t.revoked_at is not None}
    assert revoked == {"a1", "a2"}
