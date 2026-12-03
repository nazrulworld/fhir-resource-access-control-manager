# Authlib ships no type information.
# pyright: reportUnknownMemberType=false, reportUnknownVariableType=false, reportUnknownArgumentType=false, reportGeneralTypeIssues=false, reportAttributeAccessIssue=false
"""SC-001: an independent OAuth client library completes the flow against fracm."""

from __future__ import annotations

import warnings
from typing import TYPE_CHECKING, Any

import httpx
import pytest

with warnings.catch_warnings():
    # Authlib deprecates its own submodules and installs an "always" filter when
    # authlib.deprecate is imported; import it first so the "ignore" below takes precedence.
    import authlib.deprecate  # type: ignore[import-untyped]  # noqa: F401

    warnings.simplefilter("ignore")
    from authlib.integrations.httpx_client import (  # type: ignore[import-untyped]
        AsyncOAuth2Client,
    )
    from authlib.jose import JsonWebKey, JsonWebToken  # type: ignore[import-untyped]

from fracm.storage import InMemorySessionProvider
from tests.e2e.app import build_app
from tests.e2e.browser import Browser
from tests.support.authz import PASSWORD
from tests.support.clients import AUTH, R4, REDIRECT

if TYPE_CHECKING:
    from tests.e2e.app import TestServer

pytestmark = pytest.mark.anyio


@pytest.fixture
async def server() -> TestServer:
    return await build_app(InMemorySessionProvider())


@pytest.mark.smart("OIDC-03")
@pytest.mark.smart("OIDC-04")
@pytest.mark.smart("OIDC-05")
async def test_authlib_client_obtains_and_validates_tokens(server: TestServer) -> None:
    verifier = "authlib-" + "x" * 50
    transport = httpx.ASGITransport(server.app)
    async with AsyncOAuth2Client(
        client_id="app",
        redirect_uri=REDIRECT,
        scope="launch/patient patient/*.rs openid fhirUser",
        code_challenge_method="S256",
        token_endpoint_auth_method="none",
        transport=transport,
        base_url=AUTH,
    ) as client:
        url, state = client.create_authorization_url(
            f"{AUTH}/authorize", code_verifier=verifier, aud=R4, nonce="authlib-nonce"
        )
        async with Browser(server.app, base_url=AUTH, stop_at=REDIRECT) as browser:
            page = await browser.get(url)
            page = await browser.submit(page, {"username": "alice", "password": PASSWORD})
            page = await browser.submit(page, {"patient_id": "p1"})
            page = await browser.submit(page, button=("decision", "approve"))
            jwks: dict[str, Any] = (await browser.http.get("/jwks")).json()
        token = await client.fetch_token(
            f"{AUTH}/token", authorization_response=page.url, code_verifier=verifier, state=state
        )
    assert token["patient"] == "p1"
    assert token["token_type"] == "Bearer"
    claims = JsonWebToken(["RS256"]).decode(
        token["id_token"],
        JsonWebKey.import_key_set(jwks),
        claims_options={
            "iss": {"essential": True, "value": AUTH},
            "aud": {"essential": True, "value": "app"},
            "nonce": {"essential": True, "value": "authlib-nonce"},
        },
    )
    claims.validate()
    assert claims["fhirUser"] == "Practitioner/alice"
