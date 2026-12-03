"""The introspection response (RFC 7662 §2.2; token-introspection.html; data-model.md §5)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from uuid import uuid4

import pytest
from joserfc import jws

from fracm.authz.events import AuthorizationEventType
from fracm.clients import ClientStatus
from fracm.context import FhirContextItem, LaunchContext
from fracm.introspection import INACTIVE, INACTIVE_BODY, IntrospectionResult, IntrospectionService
from fracm.resource_servers import ResourceServer, ResourceServerStatus
from fracm.scopes import parse_scopes
from fracm.storage import InMemorySessionProvider
from fracm.tokens import GrantContext, IssuedTokens, RedeemedCode, TokenInspector, TokenService
from tests.support.authz import KEYS, Recorder
from tests.support.clients import (
    AUTH,
    R4,
    R5,
    FakeClock,
    backend_draft,
    make_service,
    public_draft,
    registry_settings,
)

pytestmark = pytest.mark.anyio


def _jti(token: str) -> str:
    payload = jws.extract_compact(token.encode()).payload
    return str(json.loads(payload)["jti"])


def _caller(*urls: str) -> ResourceServer:
    clock = FakeClock()
    return ResourceServer(
        id="rs_test",
        name="FHIR",
        fhir_base_urls=frozenset(urls or (R4,)),
        status=ResourceServerStatus.ACTIVE,
        created_at=clock.now(),
        updated_at=clock.now(),
        version=1,
    )


@dataclass
class World:
    service: IntrospectionService
    tokens: TokenService
    recorder: Recorder
    clock: FakeClock
    sessions: InMemorySessionProvider

    async def user_tokens(self, scopes: str, **context: object) -> IssuedTokens:
        app = await make_service(registry_settings(), sessions=self.sessions).get("app")
        launch = LaunchContext.model_validate(context)
        code = RedeemedCode(
            code_id=uuid4(),
            client_id="app",
            user_id="alice",
            session_id=uuid4(),
            aud=R4,
            scopes=parse_scopes(scopes),
            context=GrantContext(launch, fhir_user="Practitioner/alice"),
            auth_time=self.clock.now(),
        )
        return await self.tokens.issue_for_code(code, client=app)

    async def introspect(self, token: str, *urls: str) -> IntrospectionResult:
        return await self.service.introspect(token, hint=None, caller=_caller(*urls))


async def _world(*, listen: bool = True) -> World:
    clock = FakeClock()
    sessions = InMemorySessionProvider()
    settings = registry_settings()
    clients = make_service(settings, sessions=sessions, clock=clock)
    await clients.create(
        public_draft(
            client_id="app", scope="launch/patient patient/*.rs openid fhirUser offline_access"
        ),
        actor=None,
    )
    await clients.create(backend_draft(client_id="svc"), actor=None)
    tokens = TokenService(settings=settings, keys=KEYS, sessions=sessions, clock=clock)
    inspector = TokenInspector(settings=settings, keys=KEYS, sessions=sessions, clock=clock)
    recorder = Recorder()
    service = IntrospectionService(
        settings=settings, inspector=inspector, events=[recorder] if listen else (), clock=clock
    )
    return World(service, tokens, recorder, clock, sessions)


@pytest.mark.smart("SMART-INTROSPECT-01")
@pytest.mark.smart("SMART-INTROSPECT-02")
@pytest.mark.smart("SMART-INTROSPECT-03")
@pytest.mark.smart("RFC7662-03")
async def test_user_facing_access_token() -> None:
    w = await _world()
    issued = await w.user_tokens(
        "launch/patient patient/*.rs openid fhirUser",
        patient="p1",
        encounter="e1",
        fhirContext=[{"reference": "DiagnosticReport/5"}],
        need_patient_banner=True,
    )
    result = await w.introspect(issued.access_token)
    assert result.active
    now = int(w.clock.now().timestamp())
    assert dict(result.claims) == {
        "active": True,
        "scope": issued.scope,
        "client_id": "app",
        "exp": now + 3600,
        "iat": now,
        "iss": AUTH,
        "aud": R4,
        "sub": "alice",
        "token_type": "Bearer",
        "patient": "p1",
        "encounter": "e1",
        "fhirContext": [FhirContextItem(reference="DiagnosticReport/5").to_json()],
        "need_patient_banner": True,
        "fhirUser": "Practitioner/alice",
    }
    assert next(iter(json.loads(result.to_body()))) == "active"
    [event] = w.recorder.events
    assert event.type is AuthorizationEventType.TOKEN_INTROSPECTED
    assert event.client_id == "app"
    assert dict(event.details) == {"resource_server_id": "rs_test", "active": True}


async def test_fhir_user_only_when_granted() -> None:
    w = await _world()
    issued = await w.user_tokens("launch/patient patient/*.rs", patient="p1")
    result = await w.introspect(issued.access_token)
    assert result.active
    assert "fhirUser" not in result.claims
    assert result.claims["patient"] == "p1"


async def test_backend_token_has_no_user_context() -> None:
    w = await _world()
    svc = await make_service(registry_settings(), sessions=w.sessions).get("svc")
    issued = await w.tokens.issue_for_client(
        svc, aud=R4, scopes=parse_scopes("system/Observation.rs")
    )
    result = await w.introspect(issued.access_token)
    assert set(result.claims) == {
        "active",
        "scope",
        "client_id",
        "exp",
        "iat",
        "iss",
        "aud",
        "sub",
        "token_type",
    }
    assert result.claims["sub"] == "svc"


async def test_refresh_token_describes_the_grant() -> None:
    w = await _world()
    issued = await w.user_tokens("patient/*.rs offline_access", patient="p1")
    assert issued.refresh_token is not None
    result = await w.introspect(issued.refresh_token)
    family = next(iter(w.sessions.store.refresh_families.values()))
    token = next(iter(w.sessions.store.refresh_tokens.values()))
    expected_exp = min(token.idle_expires_at, family.absolute_expires_at)
    assert dict(result.claims) == {
        "active": True,
        "scope": family.scopes,
        "client_id": "app",
        "exp": int(expected_exp.timestamp()),
        "iat": int(w.clock.now().timestamp()),
        "iss": AUTH,
        "aud": R4,
        "sub": "alice",
    }


@pytest.mark.smart("SMART-INTROSPECT-04")
@pytest.mark.smart("RFC7662-04")
@pytest.mark.smart("RFC7662-07")
async def test_every_inactive_reason_gives_identical_bytes() -> None:
    w = await _world()
    expired = await w.user_tokens("patient/*.rs")
    revoked = await w.user_tokens("patient/*.rs")
    foreign = await w.user_tokens("patient/*.rs")
    disabled = await w.user_tokens("patient/*.rs offline_access")
    await w.tokens.revoke_access_token(_jti(revoked.access_token))
    results = [
        await w.introspect(revoked.access_token),
        await w.introspect(foreign.access_token, R5),
        await w.introspect("unknown-token"),
        await w.introspect("a.b.c"),
    ]
    assert disabled.refresh_token is not None
    results.append(await w.introspect(disabled.refresh_token, R5))
    clients = make_service(registry_settings(), sessions=w.sessions)
    await clients.set_status("app", ClientStatus.DISABLED, actor=None)
    results.append(await w.introspect(disabled.access_token))
    results.append(await w.introspect(disabled.refresh_token))
    await clients.set_status("app", ClientStatus.ACTIVE, actor=None)
    w.clock.advance(hours=2)
    results.append(await w.introspect(expired.access_token))
    for result in results:
        assert result == INACTIVE
        assert result.to_body() == INACTIVE_BODY == b'{"active":false}'
        assert result.claims == {}
    inactive_events = [e for e in w.recorder.events if not e.details["active"]]
    assert len(inactive_events) == len(results)
    assert all(e.client_id == "" for e in inactive_events)


async def test_no_listeners_no_events() -> None:
    w = await _world(listen=False)
    issued = await w.user_tokens("patient/*.rs")
    assert (await w.introspect(issued.access_token)).active
    assert w.recorder.events == []
