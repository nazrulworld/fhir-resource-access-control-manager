"""Administrative grant listing and bulk revocation (FR-018a, FR-018b; data-model.md §6)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from typing import TYPE_CHECKING
from uuid import uuid4

import pytest

from fracm.authz.events import AuthorizationEventType
from fracm.context import LaunchContext
from fracm.revocation import (
    GrantAdministration,
    GrantFilter,
    GrantNotFound,
    GrantView,
    InvalidGrantFilter,
)
from fracm.scopes import parse_scopes
from fracm.storage import InMemorySessionProvider
from fracm.storage.records import ConsentRecord
from fracm.tokens import GrantContext, IssuedTokens, RedeemedCode, TokenService
from tests.support.authz import KEYS, Recorder
from tests.support.clients import (
    R4,
    FakeClock,
    backend_draft,
    make_service,
    public_draft,
    registry_settings,
)

if TYPE_CHECKING:
    from fracm.clients import Client

pytestmark = pytest.mark.anyio


@dataclass
class World:
    admin: GrantAdministration
    tokens: TokenService
    sessions: InMemorySessionProvider
    recorder: Recorder
    clock: FakeClock
    app: Client
    other: Client
    svc: Client

    async def issue(
        self, client: Client, user: str = "alice", scopes: str = "patient/*.rs offline_access"
    ) -> IssuedTokens:
        code = RedeemedCode(
            code_id=uuid4(),
            client_id=client.client_id,
            user_id=user,
            session_id=uuid4(),
            aud=R4,
            scopes=parse_scopes(scopes),
            context=GrantContext(LaunchContext()),
            auth_time=self.clock.now(),
        )
        return await self.tokens.issue_for_code(code, client=client)

    async def consent(self, user: str, client: Client) -> None:
        now = self.clock.now()
        async with self.sessions() as uow:
            await uow.consents.put(
                ConsentRecord(user, client.client_id, "patient/*.rs", now, now + timedelta(days=1))
            )

    def consents(self) -> set[tuple[str, str]]:
        return set(self.sessions.store.consents)

    def live_tokens(self) -> int:
        return sum(1 for r in self.sessions.store.access_tokens.values() if r.revoked_at is None)


async def _world() -> World:
    clock = FakeClock()
    sessions = InMemorySessionProvider()
    settings = registry_settings()
    clients = make_service(settings, sessions=sessions, clock=clock)
    scope = "launch/patient patient/*.rs offline_access online_access"
    app, _ = await clients.create(public_draft(client_id="app", scope=scope), actor=None)
    other, _ = await clients.create(public_draft(client_id="other", scope=scope), actor=None)
    svc, _ = await clients.create(backend_draft(client_id="svc"), actor=None)
    tokens = TokenService(settings=settings, keys=KEYS, sessions=sessions, clock=clock)
    recorder = Recorder()
    admin = GrantAdministration(sessions=sessions, events=[recorder], clock=clock)
    return World(admin, tokens, sessions, recorder, clock, app, other, svc)


@pytest.mark.parametrize(
    "kwargs",
    [
        {},
        {"grant_id": "f.x", "user_id": "u"},
        {"grant_id": "f.x", "client_id": "c"},
        {"user_id": ""},
        {"client_id": ""},
        {"grant_id": ""},
    ],
)
def test_filter_rejects_other_combinations(kwargs: dict[str, str]) -> None:
    with pytest.raises(InvalidGrantFilter):
        GrantFilter(**kwargs)


def test_filter_accepts_the_allowed_combinations() -> None:
    for kwargs in (
        {"grant_id": "f.x"},
        {"user_id": "u"},
        {"user_id": "u", "client_id": "c"},
        {"client_id": "c"},
    ):
        GrantFilter(**kwargs)


async def test_list_grants_shows_every_kind_without_token_values() -> None:
    w = await _world()
    offline = await w.issue(w.app)
    w.clock.advance(minutes=1)
    plain = await w.issue(w.other, scopes="patient/*.rs")
    backend = await w.tokens.issue_for_client(
        w.svc, aud=R4, scopes=parse_scopes("system/Observation.rs")
    )
    grants = await w.admin.list_grants(user_id="alice")
    assert [g.kind for g in grants] == ["offline", "access"]
    family = next(iter(w.sessions.store.refresh_families.values()))
    assert grants[0] == GrantView(
        id=f"f.{family.id}",
        kind="offline",
        client_id="app",
        user_id="alice",
        aud=R4,
        scopes=family.scopes,
        created_at=family.created_at,
        expires_at=family.absolute_expires_at,
    )
    assert grants[1].id.startswith("t.")
    assert grants[1].client_id == "other"
    text = repr(grants)
    for issued in (offline, plain):
        assert issued.access_token not in text
        assert issued.refresh_token is None or issued.refresh_token not in text
    assert [g.client_id for g in await w.admin.list_grants(user_id="alice", client_id="app")] == [
        "app"
    ]
    assert await w.admin.list_grants(user_id="nobody") == []
    del backend


async def test_backend_grants_are_listed_and_revoked_by_client() -> None:
    w = await _world()
    await w.tokens.issue_for_client(w.svc, aud=R4, scopes=parse_scopes("system/Observation.rs"))
    assert await w.admin.revoke(GrantFilter(client_id="svc"), actor="admin-1") == 1
    assert w.live_tokens() == 0


async def test_revoke_everything_of_a_user() -> None:
    w = await _world()
    await w.issue(w.app)
    await w.issue(w.other)
    await w.issue(w.app, scopes="patient/*.rs")
    await w.issue(w.app, user="bob")
    for client in (w.app, w.other):
        await w.consent("alice", client)
    await w.consent("bob", w.app)
    count = await w.admin.revoke(GrantFilter(user_id="alice"), actor="admin-1")
    assert count == 3
    assert w.consents() == {("bob", "app")}
    assert w.live_tokens() == 1
    [event] = w.recorder.events
    assert event.type is AuthorizationEventType.GRANTS_REVOKED
    assert event.user_id == "alice"
    assert event.client_id == ""
    assert dict(event.details) == {
        "by": "admin",
        "actor": "admin-1",
        "user_id": "alice",
        "count": 3,
    }
    assert await w.admin.revoke(GrantFilter(user_id="alice"), actor=None) == 0


async def test_revoke_by_client_and_by_user_and_client() -> None:
    w = await _world()
    await w.issue(w.app)
    await w.issue(w.app, user="bob")
    await w.issue(w.other)
    for user in ("alice", "bob"):
        await w.consent(user, w.app)
    await w.consent("alice", w.other)
    assert await w.admin.revoke(GrantFilter(user_id="alice", client_id="other"), actor=None) == 1
    assert w.consents() == {("alice", "app"), ("bob", "app")}
    assert await w.admin.revoke(GrantFilter(client_id="app"), actor=None) == 2
    assert w.consents() == set()
    assert w.live_tokens() == 0
    details = [dict(e.details) for e in w.recorder.events]
    assert details[0] == {
        "by": "admin",
        "actor": None,
        "user_id": "alice",
        "client_id": "other",
        "count": 1,
    }
    assert w.recorder.events[1].client_id == "app"


async def test_revoke_single_grants() -> None:
    w = await _world()
    await w.issue(w.app)
    await w.issue(w.app, scopes="patient/*.rs")
    await w.consent("alice", w.app)
    grants = {g.kind: g for g in await w.admin.list_grants(user_id="alice")}
    assert await w.admin.revoke(GrantFilter(grant_id=grants["offline"].id), actor=None) == 1
    assert w.consents() == set()
    assert await w.admin.revoke(GrantFilter(grant_id=grants["offline"].id), actor=None) == 0
    assert await w.admin.revoke(GrantFilter(grant_id=grants["access"].id), actor=None) == 1
    assert w.live_tokens() == 0
    assert w.recorder.events[0].client_id == "app"
    assert w.recorder.events[0].user_id == "alice"


async def test_single_backend_token_grant() -> None:
    w = await _world()
    await w.tokens.issue_for_client(w.svc, aud=R4, scopes=parse_scopes("system/Observation.rs"))
    jti = next(iter(w.sessions.store.access_tokens))
    assert await w.admin.revoke(GrantFilter(grant_id=f"t.{jti}"), actor=None) == 1


@pytest.mark.parametrize("grant_id", ["x.1", "f.not-a-uuid", f"f.{uuid4()}", "t.missing", "t."])
async def test_unknown_or_malformed_grant_ids(grant_id: str) -> None:
    w = await _world()
    with pytest.raises(GrantNotFound):
        await w.admin.revoke(GrantFilter(grant_id=grant_id), actor=None)


async def test_access_token_of_a_family_is_not_a_grant() -> None:
    w = await _world()
    await w.issue(w.app)
    family_token = next(iter(w.sessions.store.access_tokens))
    with pytest.raises(GrantNotFound):
        await w.admin.revoke(GrantFilter(grant_id=f"t.{family_token}"), actor=None)
