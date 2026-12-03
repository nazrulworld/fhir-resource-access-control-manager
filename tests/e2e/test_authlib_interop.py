# Authlib ships no type information.
# pyright: reportUnknownMemberType=false, reportUnknownVariableType=false, reportUnknownArgumentType=false, reportGeneralTypeIssues=false, reportAttributeAccessIssue=false
"""SC-001: an independent OAuth client library completes the flow against fracm."""

from __future__ import annotations

import time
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


@pytest.mark.smart("SMART-BACKEND-01")
@pytest.mark.smart("SMART-BACKEND-03")
async def test_backend_service_client_credentials() -> None:
    """SC-001: Authlib's private_key_jwt client gets a backend token and uses it."""
    from authlib.oauth2.rfc7523 import PrivateKeyJWT  # type: ignore[import-untyped]  # noqa: PLC0415

    from fracm.resource_servers import ResourceServerDraft  # noqa: PLC0415
    from tests.support.clients import backend_draft, registry_settings  # noqa: PLC0415
    from tests.support.keys import rsa_key  # noqa: PLC0415

    server = await build_app(
        InMemorySessionProvider(), registry_settings(introspection_endpoint=f"{AUTH}/introspect")
    )
    assert server.server.resource_servers is not None
    fhir = await server.server.resource_servers.register(
        ResourceServerDraft("FHIR", frozenset({R4}))
    )
    await server.server.clients.create(backend_draft(client_id="svc"), actor=None)
    private = rsa_key("backend-rsa").as_dict(private=True)
    transport = httpx.ASGITransport(server.app)
    async with AsyncOAuth2Client(
        client_id="svc",
        client_secret=private,
        # The IG caps assertion lifetime at five minutes; Authlib defaults to one hour.
        token_endpoint_auth_method=PrivateKeyJWT(
            f"{AUTH}/token",
            alg="RS384",
            headers={"kid": "backend-rsa"},
            claims={"exp": int(time.time()) + 240},
        ),
        scope="system/Observation.rs",
        transport=transport,
        base_url=AUTH,
    ) as client:
        token = await client.fetch_token(f"{AUTH}/token", grant_type="client_credentials")
        jwks: dict[str, Any] = (await client.get(f"{AUTH}/jwks")).json()
    async with httpx.AsyncClient(transport=transport, base_url=AUTH) as resource_server:
        introspected = (
            await resource_server.post(
                "/introspect",
                data={"token": token["access_token"]},
                headers={"Authorization": f"Bearer {fhir.credential}"},
            )
        ).json()
    assert introspected["active"] is True
    assert introspected["client_id"] == "svc"
    assert introspected["scope"] == "system/Observation.rs"
    assert token["token_type"] == "Bearer"
    assert token["scope"] == "system/Observation.rs"
    assert "refresh_token" not in token
    claims = JsonWebToken(["RS256"]).decode(
        token["access_token"],
        JsonWebKey.import_key_set(jwks),
        claims_options={"iss": {"essential": True, "value": AUTH}},
    )
    claims.validate()
    assert claims["client_id"] == "svc"
    assert claims["aud"] == R4
