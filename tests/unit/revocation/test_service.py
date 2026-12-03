"""Client-initiated revocation (RFC 7009 §2; FR-013 to FR-017; research R10)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from uuid import uuid4

import pytest
from joserfc import jws, jwt

from fracm.authz.events import AuthorizationEventType
from fracm.clients import Client, token_digest
from fracm.context import LaunchContext
from fracm.revocation import RevocationService
from fracm.scopes import parse_scopes
from fracm.storage import InMemorySessionProvider
from fracm.tokens import GrantContext, IssuedTokens, RedeemedCode, TokenInspector, TokenService
from tests.support.authz import KEYS, Recorder
from tests.support.clients import AUTH, R4, FakeClock, make_service, public_draft, registry_settings
from tests.support.keys import rsa_key

pytestmark = pytest.mark.anyio


def _jti(token: str) -> str:
    return str(json.loads(jws.extract_compact(token.encode()).payload)["jti"])


@dataclass
class World:
    service: RevocationService
    tokens: TokenService
    sessions: InMemorySessionProvider
    recorder: Recorder
    clock: FakeClock
    app: Client
    other: Client

    async def issue(
        self, client: Client, scopes: str = "patient/*.rs offline_access"
    ) -> IssuedTokens:
        code = RedeemedCode(
            code_id=uuid4(),
            client_id=client.client_id,
            user_id="alice",
            session_id=uuid4(),
            aud=R4,
            scopes=parse_scopes(scopes),
            context=GrantContext(LaunchContext(patient="p1")),
            auth_time=self.clock.now(),
        )
        return await self.tokens.issue_for_code(code, client=client)

    def revoked_jtis(self) -> set[str]:
        return {j for j, r in self.sessions.store.access_tokens.items() if r.revoked_at}

    def revoked_families(self) -> int:
        return sum(1 for f in self.sessions.store.refresh_families.values() if f.revoked_at)


async def _world() -> World:
    clock = FakeClock()
    sessions = InMemorySessionProvider()
    settings = registry_settings()
    clients = make_service(settings, sessions=sessions, clock=clock)
    scope = "launch/patient patient/*.rs openid fhirUser offline_access"
    app, _ = await clients.create(public_draft(client_id="app", scope=scope), actor=None)
    other, _ = await clients.create(public_draft(client_id="other", scope=scope), actor=None)
    tokens = TokenService(settings=settings, keys=KEYS, sessions=sessions, clock=clock)
    inspector = TokenInspector(settings=settings, keys=KEYS, sessions=sessions, clock=clock)
    recorder = Recorder()
    service = RevocationService(inspector=inspector, tokens=tokens, events=[recorder], clock=clock)
    return World(service, tokens, sessions, recorder, clock, app, other)


@pytest.mark.smart("RFC7009-03")
async def test_refresh_token_revokes_the_whole_grant() -> None:
    w = await _world()
    first = await w.issue(w.app)
    unrelated = await w.issue(w.app)
    assert first.refresh_token is not None
    await w.service.revoke(first.refresh_token, hint="refresh_token", client=w.app)
    assert w.revoked_families() == 1
    assert w.revoked_jtis() == {_jti(first.access_token)}
    assert _jti(unrelated.access_token) not in w.revoked_jtis()
    [event] = w.recorder.events
    assert event.type is AuthorizationEventType.TOKEN_REVOKED
    assert event.client_id == "app"
    assert dict(event.details) == {"kind": "refresh", "by": "client"}


async def test_rotated_refresh_token_of_the_same_client_still_ends_the_grant() -> None:
    w = await _world()
    issued = await w.issue(w.app)
    assert issued.refresh_token is not None
    async with w.sessions() as uow:
        await uow.refresh_tokens.rotate_atomic(token_digest(issued.refresh_token), w.clock.now())
    await w.service.revoke(issued.refresh_token, hint=None, client=w.app)
    assert w.revoked_families() == 1


@pytest.mark.smart("RFC7009-06")
async def test_access_token_revokes_only_itself() -> None:
    w = await _world()
    issued = await w.issue(w.app)
    await w.service.revoke(issued.access_token, hint="access_token", client=w.app)
    assert w.revoked_jtis() == {_jti(issued.access_token)}
    assert w.revoked_families() == 0
    [event] = w.recorder.events
    assert dict(event.details) == {"kind": "access", "by": "client"}


@pytest.mark.smart("RFC7009-02")
@pytest.mark.smart("RFC7009-05")
async def test_foreign_unknown_and_repeated_revocations_change_nothing() -> None:
    w = await _world()
    mine = await w.issue(w.app)
    theirs = await w.issue(w.other)
    assert theirs.refresh_token is not None
    assert mine.id_token is None
    with_id = await w.issue(w.app, "openid fhirUser patient/*.rs")
    assert with_id.id_token is not None
    header = {"alg": "RS256", "kid": "rsa-1", "typ": "JWT"}
    forged = jwt.encode(header, {"iss": AUTH, "jti": "x"}, rsa_key())
    for token in (
        theirs.access_token,
        theirs.refresh_token,
        with_id.id_token,
        forged,
        "unknown",
        "an-authorization-code-value",
    ):
        await w.service.revoke(token, hint=None, client=w.app)
    assert w.revoked_jtis() == set()
    assert w.revoked_families() == 0
    await w.service.revoke(mine.access_token, hint=None, client=w.app)
    await w.service.revoke(mine.access_token, hint=None, client=w.app)
    assert len(w.recorder.events) == 1


@pytest.mark.smart("RFC7009-04")
async def test_wrong_hint_still_finds_the_token() -> None:
    w = await _world()
    issued = await w.issue(w.app)
    assert issued.refresh_token is not None
    await w.service.revoke(issued.refresh_token, hint="access_token", client=w.app)
    await w.service.revoke(issued.access_token, hint="refresh_token", client=w.app)
    assert w.revoked_families() == 1
    assert w.revoked_jtis() == {_jti(issued.access_token)}


async def test_expired_tokens_are_revoked_silently() -> None:
    w = await _world()
    issued = await w.issue(w.app)
    w.clock.advance(days=400)
    await w.service.revoke(issued.access_token, hint=None, client=w.app)
    assert w.revoked_jtis() == {_jti(issued.access_token)}
