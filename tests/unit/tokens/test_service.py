from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any, cast
from uuid import uuid4

import pytest
from joserfc import jwt
from joserfc.jwk import KeySet

from fracm.clients import validate_client
from fracm.config import ConfigurationError
from fracm.context import LaunchContext
from fracm.keys import StaticKeyProvider
from fracm.scopes import ScopeSyntax, parse_scopes
from fracm.storage import InMemorySessionProvider
from fracm.storage.records import AuthorizationCodeRecord, RefreshFamily
from fracm.tokens import GrantContext, IssuedTokens, RedeemedCode, TokenService
from tests.support.clients import public_draft, registry_settings
from tests.support.keys import rsa_key

pytestmark = pytest.mark.anyio
NOW = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)
R4 = "https://fhir.example.org/r4"
KEYS = StaticKeyProvider(dict(rsa_key().as_dict(private=True)))


class Clock:
    def now(self) -> datetime:
        return NOW


def service(sessions: InMemorySessionProvider) -> TokenService:
    return TokenService(settings=registry_settings(), keys=KEYS, sessions=sessions, clock=Clock())


def grant(scopes: str, **overrides: Any) -> RedeemedCode:
    data: dict[str, Any] = {
        "code_id": uuid4(),
        "client_id": "app",
        "user_id": "u1",
        "session_id": uuid4(),
        "aud": R4,
        "scopes": parse_scopes(scopes),
        "context": GrantContext(LaunchContext(patient="123"), fhir_user="Practitioner/9"),
        "auth_time": NOW - timedelta(minutes=5),
        "nonce": "n-1",
    }
    data.update(overrides)
    return RedeemedCode(**data)


def client() -> Any:
    return validate_client(public_draft(client_id="app"), registry_settings(), now=NOW)


async def claims(token: str) -> dict[str, Any]:
    key_set = KeySet.import_key_set(cast("Any", {"keys": list(await KEYS.public_keys())}))
    return dict(jwt.decode(token, key_set, algorithms=["RS256"]).claims)


async def test_issue_with_openid_and_fhir_user() -> None:
    sessions = InMemorySessionProvider()
    redeemed = grant("openid fhirUser launch/patient patient/Observation.rs")
    issued = await service(sessions).issue_for_code(redeemed, client=client())
    assert issued.scope == "openid fhirUser launch/patient patient/Observation.rs"
    access = await claims(issued.access_token)
    assert access["fhirUser"] == "Practitioner/9"
    assert access["patient"] == "123"
    assert issued.id_token is not None
    identity = await claims(issued.id_token)
    assert identity["nonce"] == "n-1"
    assert identity["fhirUser"] == "Practitioner/9"
    record = sessions.store.access_tokens[access["jti"]]
    assert record.code_id == redeemed.code_id
    assert record.context == redeemed.context.to_json()
    body = issued.to_response()
    assert body["patient"] == "123"
    assert body["token_type"] == "Bearer"
    assert body["expires_in"] == 3600
    assert "refresh_token" not in body


async def test_issue_without_identity_scopes_and_v1_rendering() -> None:
    sessions = InMemorySessionProvider()
    redeemed = grant("patient/Observation.read", requested_syntax=ScopeSyntax.V1)
    issued = await service(sessions).issue_for_code(redeemed, client=client())
    assert issued.scope == "patient/Observation.read"
    assert issued.id_token is None
    assert "id_token" not in issued.to_response()
    assert "fhirUser" not in await claims(issued.access_token)


async def test_revoke_for_code_revokes_tokens_and_families() -> None:
    sessions = InMemorySessionProvider()
    tokens = service(sessions)
    redeemed = grant("patient/*.rs offline_access")
    issued = await tokens.issue_for_code(redeemed, client=client())
    family = RefreshFamily(
        uuid4(), "app", "u1", R4, "patient/*.rs", "offline", redeemed.code_id, NOW, NOW, NOW
    )
    async with sessions() as uow:
        await uow.refresh_tokens.create_family(family)
        from fracm.storage.records import AccessTokenRecord  # noqa: PLC0415

        await uow.access_tokens.add(
            AccessTokenRecord("fam-jti", "app", R4, "s", NOW, NOW, refresh_family_id=family.id)
        )
    assert await tokens.revoke_for_code(redeemed.code_id) == 2
    jti = (await claims(issued.access_token))["jti"]
    assert sessions.store.access_tokens[jti].revoked_at == NOW
    assert sessions.store.refresh_families[family.id].revoked_at == NOW
    assert await tokens.revoke_for_code(redeemed.code_id) == 0


def test_issuer_is_required() -> None:
    settings = registry_settings(
        capabilities=frozenset({"launch-standalone", "client-public"}),
        backend_services_enabled=False,
        issuer=None,
    )
    with pytest.raises(ConfigurationError, match="issuer"):
        TokenService(settings=settings, keys=KEYS, sessions=InMemorySessionProvider())


def test_redeemed_code_from_record_and_grant_context() -> None:
    context = GrantContext(LaunchContext(patient="1"), fhir_user="Patient/1")
    record = AuthorizationCodeRecord(
        id=uuid4(),
        code_digest=b"d",
        client_id="app",
        redirect_uri="https://app.example.org/cb",
        code_challenge="c" * 43,
        aud=R4,
        scopes="openid patient/*.rs",
        context=context.to_json(),
        user_id="u1",
        session_id=uuid4(),
        auth_time=NOW,
        created_at=NOW,
        expires_at=NOW,
        requested_syntax="v1",
        nonce="n",
    )
    redeemed = RedeemedCode.from_record(record)
    assert redeemed.context == context
    assert redeemed.requested_syntax is ScopeSyntax.V1
    assert redeemed.scopes == parse_scopes("openid patient/*.rs")
    from dataclasses import replace  # noqa: PLC0415

    assert RedeemedCode.from_record(replace(record, requested_syntax=None)).requested_syntax is None
    assert GrantContext.from_json({}) == GrantContext()
    assert GrantContext.from_json({"fhirUser": 3}).fhir_user is None


def test_issued_tokens_hides_secrets() -> None:
    issued = IssuedTokens("secret-at", 60, "s", LaunchContext(), "secret-rt", "secret-id")
    assert "secret" not in repr(issued)
    assert issued.to_response()["refresh_token"] == "secret-rt"
    assert issued.to_response()["id_token"] == "secret-id"
