from __future__ import annotations

from dataclasses import replace
from urllib.parse import parse_qs, urlsplit

import pytest

from fracm.authz import Interact, PatientSummary, Redirect, TokenEndpointError
from fracm.oauth import GrantType
from fracm.token_endpoint import GrantHandler
from tests.support.authz import PASSWORD, VERIFIER, Harness, authorize_params, make_harness
from tests.support.clients import REDIRECT

pytestmark = pytest.mark.anyio


async def code_for(h: Harness) -> str:
    step = await h.step(await h.authz.start(authorize_params(), request=h.jar.request()))
    if isinstance(step, Redirect):
        return parse_qs(urlsplit(step.url).query)["code"][0]
    assert isinstance(step, Interact)
    consent = await h.authz.submit_login(
        step.tx, {"username": "alice", "password": PASSWORD}, request=h.jar.request()
    )
    h.jar.apply(consent)
    assert isinstance(consent, Interact)
    done = await h.authz.submit_consent(consent.tx, approve=True, request=h.jar.request())
    assert isinstance(done, Redirect)
    return parse_qs(urlsplit(done.url).query)["code"][0]


@pytest.fixture
async def h() -> Harness:
    harness = await make_harness()
    harness.directory.patients["alice"] = [PatientSummary("p1", "Ann")]
    return harness


async def test_redirect_uri_may_be_omitted_with_one_registered(h: Harness) -> None:
    grants = GrantHandler(authz=h.authz, tokens=h.tokens)
    client = await h.clients.get("app")
    form = {
        "grant_type": "authorization_code",
        "code": await code_for(h),
        "code_verifier": VERIFIER,
    }
    issued = await grants.handle(form, client)
    assert issued.to_response()["patient"] == "p1"
    several = replace(client, redirect_uris=(REDIRECT, REDIRECT + "2"))
    with pytest.raises(TokenEndpointError, match="redirect_uri is required"):
        await grants.handle({**form, "code": await code_for(h)}, several)


async def test_client_without_code_grant_is_unauthorized(h: Harness) -> None:
    grants = GrantHandler(authz=h.authz, tokens=h.tokens)
    client = replace(await h.clients.get("app"), grant_types=frozenset({GrantType.REFRESH_TOKEN}))
    with pytest.raises(TokenEndpointError) as info:
        await grants.handle({"grant_type": "authorization_code"}, client)
    assert info.value.error == "unauthorized_client"
    backend = replace(client, grant_types=frozenset({GrantType.CLIENT_CREDENTIALS}))
    with pytest.raises(TokenEndpointError) as refresh:
        await grants.handle({"grant_type": "refresh_token", "refresh_token": "x"}, backend)
    assert refresh.value.error == "unauthorized_client"
