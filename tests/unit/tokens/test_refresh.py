"""Refresh tokens: issuance, rotation, replay, scope, lifetimes and binding (FR-018a-e)."""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING
from urllib.parse import parse_qs, urlsplit

import pytest
from joserfc import jwt

from fracm.authz import Interact, PatientSummary, Redirect
from fracm.tokens import IssuedTokens, RefreshError
from tests.support.authz import (
    KEYS,
    PASSWORD,
    VERIFIER,
    Harness,
    authorize_params,
    authz_settings,
    make_harness,
)
from tests.support.clients import REDIRECT, public_draft

if TYPE_CHECKING:
    from fracm.clients import Client

pytestmark = pytest.mark.anyio
CAPS = frozenset(
    {
        "launch-standalone",
        "launch-ehr",
        "client-public",
        "sso-openid-connect",
        "permission-offline",
        "permission-online",
        "permission-patient",
    }
)


async def issue(h: Harness, scope: str) -> IssuedTokens:
    step: object = await h.step(
        await h.authz.start(authorize_params(scope=scope), request=h.jar.request())
    )
    if isinstance(step, Interact) and step.page == "login":
        step = await h.authz.submit_login(
            step.tx, {"username": "alice", "password": PASSWORD}, request=h.jar.request()
        )
        h.jar.apply(step)
    if isinstance(step, Interact) and step.page == "consent":
        step = await h.authz.submit_consent(step.tx, approve=True, request=h.jar.request())
    assert isinstance(step, Redirect)
    code = parse_qs(urlsplit(step.url).query)["code"][0]
    client = await h.clients.get("app")
    redeemed = await h.authz.redeem_code(
        code, client=client, redirect_uri=REDIRECT, code_verifier=VERIFIER
    )
    return await h.tokens.issue_for_code(redeemed, client=client)


async def jti(token: str) -> str:
    return str(jwt.decode(token, (await KEYS.signing_key()).key).claims["jti"])


@pytest.fixture
async def h() -> Harness:
    harness = await make_harness(
        settings=authz_settings(capabilities=CAPS, backend_services_enabled=False)
    )
    harness.directory.patients["alice"] = [PatientSummary("p1", "Ann")]
    return harness


async def app(h: Harness) -> Client:
    return await h.clients.get("app")


async def test_issued_only_for_refresh_scopes_and_enabled_capabilities(h: Harness) -> None:
    assert (await issue(h, "launch/patient patient/*.rs")).refresh_token is None
    offline = await issue(h, "launch/patient patient/*.rs offline_access")
    assert offline.refresh_token is not None
    disabled = await make_harness(
        settings=authz_settings(
            capabilities=CAPS - {"permission-offline"}, backend_services_enabled=False
        )
    )
    disabled.directory.patients["alice"] = [PatientSummary("p1", "Ann")]
    tokens = await issue(disabled, "launch/patient patient/*.rs offline_access")
    assert tokens.refresh_token is None
    assert "offline_access" not in tokens.scope


@pytest.mark.smart("SMART-LAUNCH-12")
@pytest.mark.smart("SMART-LAUNCH-13")
async def test_rotation_replay_revokes_family(h: Harness) -> None:
    first = await issue(h, "launch/patient patient/*.rs openid fhirUser offline_access")
    assert first.refresh_token is not None
    second = await h.tokens.refresh(first.refresh_token, client=await app(h))
    assert second.refresh_token not in {None, first.refresh_token}
    assert second.context.patient == "p1"
    assert second.id_token is not None
    assert second.scope == first.scope
    assert second.refresh_token is not None
    third = await h.tokens.refresh(second.refresh_token, client=await app(h))
    with pytest.raises(RefreshError, match="already used"):
        await h.tokens.refresh(first.refresh_token, client=await app(h))
    assert third.refresh_token is not None
    with pytest.raises(RefreshError, match="grant has ended"):
        await h.tokens.refresh(third.refresh_token, client=await app(h))
    async with h.storage() as uow:
        record = await uow.access_tokens.get(await jti(third.access_token))
    assert record is not None
    assert record.revoked_at is not None


async def test_subset_and_broader_scope(h: Harness) -> None:
    tokens = await issue(h, "launch/patient patient/*.rs offline_access")
    assert tokens.refresh_token is not None
    narrowed = await h.tokens.refresh(
        tokens.refresh_token, client=await app(h), scope="patient/Observation.rs"
    )
    assert narrowed.scope == "patient/Observation.rs"
    assert narrowed.refresh_token is not None
    with pytest.raises(RefreshError) as info:
        await h.tokens.refresh(narrowed.refresh_token, client=await app(h), scope="user/*.rs")
    assert info.value.error == "invalid_scope"
    # A failed scope check does not rotate away the grant: the token was used, so it is gone.
    with pytest.raises(RefreshError):
        await h.tokens.refresh(narrowed.refresh_token, client=await app(h), scope="bad scope!")


async def test_offline_lifetimes(h: Harness) -> None:
    tokens = await issue(h, "launch/patient patient/*.rs offline_access")
    assert tokens.refresh_token is not None
    h.clock.advance(days=29)
    renewed = await h.tokens.refresh(tokens.refresh_token, client=await app(h))
    assert renewed.refresh_token is not None
    h.clock.advance(days=31)
    with pytest.raises(RefreshError, match="invalid or expired"):
        await h.tokens.refresh(renewed.refresh_token, client=await app(h))
    absolute = await issue(h, "launch/patient patient/*.rs offline_access")
    token = absolute.refresh_token
    for _ in range(3):  # day 75: still within the 90-day absolute lifetime
        assert token is not None
        h.clock.advance(days=25)
        token = (await h.tokens.refresh(token, client=await app(h))).refresh_token
    assert token is not None
    h.clock.advance(days=16)  # day 91: idle time remains, but the grant has ended
    with pytest.raises(RefreshError):
        await h.tokens.refresh(token, client=await app(h))


async def test_online_ends_with_the_session(h: Harness) -> None:
    tokens = await issue(h, "launch/patient patient/*.rs online_access")
    assert tokens.refresh_token is not None
    renewed = await h.tokens.refresh(tokens.refresh_token, client=await app(h))
    assert renewed.refresh_token is not None
    await h.authz.logout(request=h.jar.request())
    with pytest.raises(RefreshError):
        await h.tokens.refresh(renewed.refresh_token, client=await app(h))
    # Session expiry without logout also ends the grant.
    expiring = await issue(h, "launch/patient patient/*.rs online_access")
    assert expiring.refresh_token is not None
    h.clock.advance(minutes=31)
    with pytest.raises(RefreshError):
        await h.tokens.refresh(expiring.refresh_token, client=await app(h))


async def test_online_family_with_vanished_session(h: Harness) -> None:
    tokens = await issue(h, "launch/patient patient/*.rs online_access")
    assert tokens.refresh_token is not None
    store = h.storage.store  # type: ignore[attr-defined]
    family = next(iter(store.refresh_families.values()))
    store.refresh_families[family.id] = replace(family, session_id=None)
    with pytest.raises(RefreshError, match="session"):
        await h.tokens.refresh(tokens.refresh_token, client=await app(h))


async def test_client_binding(h: Harness) -> None:
    await h.clients.create(public_draft(client_id="thief"), actor=None)
    tokens = await issue(h, "launch/patient patient/*.rs offline_access")
    assert tokens.refresh_token is not None
    with pytest.raises(RefreshError, match="another client"):
        await h.tokens.refresh(tokens.refresh_token, client=await h.clients.get("thief"))


async def test_unknown_token(h: Harness) -> None:
    with pytest.raises(RefreshError) as info:
        await h.tokens.refresh("nope", client=await app(h))
    assert info.value.error == "invalid_grant"
