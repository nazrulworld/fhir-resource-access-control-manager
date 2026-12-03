"""Backend-service access tokens (backend-services.html#response; FR-005, FR-006)."""

from __future__ import annotations

from datetime import timedelta

import pytest

from fracm.authz.events import AuthorizationEventType
from fracm.config import TokenSettings
from fracm.scopes import parse_scopes
from fracm.storage import InMemorySessionProvider
from fracm.token_endpoint import ClientCredentialsGrant
from fracm.tokens import TokenService
from tests.support.authz import KEYS, Recorder
from tests.support.clients import (
    AUTH,
    R4,
    FakeClock,
    backend_draft,
    make_service,
    registry_settings,
)
from tests.unit.tokens.test_service import claims

pytestmark = pytest.mark.anyio


@pytest.mark.smart("SMART-BACKEND-08")
@pytest.mark.smart("SMART-BACKEND-09")
async def test_issue_for_client_claims_record_and_response() -> None:
    sessions = InMemorySessionProvider()
    clock = FakeClock()
    settings = registry_settings()
    client, _ = await make_service(settings, sessions=sessions).create(
        backend_draft(client_id="svc"), actor=None
    )
    tokens = TokenService(settings=settings, keys=KEYS, sessions=sessions, clock=clock)
    issued = await tokens.issue_for_client(
        client, aud=R4, scopes=parse_scopes("system/Observation.rs")
    )
    access = await claims(issued.access_token)
    assert access["sub"] == "svc"
    assert access["client_id"] == "svc"
    assert access["aud"] == R4
    assert access["iss"] == AUTH
    assert access["scope"] == "system/Observation.rs"
    assert access["exp"] - access["iat"] == 300
    for absent in ("auth_time", "patient", "encounter", "fhirUser"):
        assert absent not in access
    record = sessions.store.access_tokens[access["jti"]]
    assert record.user_id is None
    assert record.context == {}
    assert record.code_id is None
    assert record.refresh_family_id is None
    assert record.issued_at == clock.now()
    assert record.expires_at == clock.now() + timedelta(seconds=300)
    body = issued.to_response()
    assert body == {
        "access_token": issued.access_token,
        "token_type": "Bearer",
        "expires_in": 300,
        "scope": "system/Observation.rs",
    }


async def test_lifetime_is_configurable_lower() -> None:
    settings = registry_settings(tokens=TokenSettings(backend_access_token_lifetime=120))
    sessions = InMemorySessionProvider()
    client, _ = await make_service(settings, sessions=sessions).create(
        backend_draft(client_id="svc"), actor=None
    )
    tokens = TokenService(settings=settings, keys=KEYS, sessions=sessions)
    issued = await tokens.issue_for_client(client, aud=R4, scopes=parse_scopes("system/Patient.rs"))
    assert issued.expires_in == 120
    access = await claims(issued.access_token)
    assert access["exp"] - access["iat"] == 120


async def test_grant_emits_token_issued_event() -> None:
    sessions = InMemorySessionProvider()
    settings = registry_settings()
    client, _ = await make_service(settings, sessions=sessions).create(
        backend_draft(client_id="svc"), actor=None
    )
    recorder = Recorder()
    grant = ClientCredentialsGrant(
        settings=settings,
        tokens=TokenService(settings=settings, keys=KEYS, sessions=sessions),
        events=[recorder],
    )
    issued = await grant.handle(
        {"grant_type": "client_credentials", "scope": "system/Observation.rs"}, client
    )
    [event] = recorder.events
    assert event.type is AuthorizationEventType.TOKEN_ISSUED
    assert event.client_id == "svc"
    assert event.user_id is None
    assert dict(event.details) == {"grant_type": "client_credentials", "aud": R4}
    assert issued.access_token not in repr(event)
