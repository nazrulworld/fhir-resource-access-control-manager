"""SC-009: every client type completes the code flow and two refresh cycles."""

from __future__ import annotations

import base64
from typing import TYPE_CHECKING, Any
from urllib.parse import urlencode

import pytest

from fracm.clients import ClientType
from fracm.oauth import TokenEndpointAuthMethod
from fracm.storage import InMemorySessionProvider
from tests.e2e.app import SCOPE, build_app
from tests.e2e.browser import Browser
from tests.e2e.test_standalone_flow import PARAMS, final_query
from tests.support.assertions import assertion
from tests.support.authz import PASSWORD, VERIFIER
from tests.support.clients import AUTH, REDIRECT, public_draft, registry_settings
from tests.support.jwks_host import JwksHost
from tests.support.keys import ec_key, public_jwks, rsa_key

if TYPE_CHECKING:
    import httpx

    from tests.e2e.app import TestServer

pytestmark = pytest.mark.anyio
JWKS_URL = "https://keys.example.org/jwks.json"
SECRETS: dict[str, str] = {}


async def server() -> TestServer:
    built = await build_app(
        InMemorySessionProvider(),
        settings=registry_settings(extra_auth_methods=("client_secret_post",)),
        jwks_transport=JwksHost(public_jwks(ec_key("url-key"))).transport(),
    )
    built.directory.patients["alice"] = built.directory.patients["alice"][:1]
    clients = built.server.clients
    cases: list[tuple[str, dict[str, Any]]] = [
        ("basic", {"client_type": ClientType.CONFIDENTIAL_SYMMETRIC}),
        (
            "post",
            {
                "client_type": ClientType.CONFIDENTIAL_SYMMETRIC,
                "token_endpoint_auth_method": TokenEndpointAuthMethod.CLIENT_SECRET_POST,
            },
        ),
        (
            "inline",
            {
                "client_type": ClientType.CONFIDENTIAL_ASYMMETRIC,
                "jwks": public_jwks(rsa_key("inline-key")),
            },
        ),
        ("by-url", {"client_type": ClientType.CONFIDENTIAL_ASYMMETRIC, "jwks_uri": JWKS_URL}),
    ]
    for client_id, extra in cases:
        _, issued = await clients.create(
            public_draft(client_id=client_id, scope=SCOPE, **extra), actor=None
        )
        if issued is not None:
            SECRETS[client_id] = issued.value.reveal()
    return built


def credentials(client_id: str) -> tuple[dict[str, str], dict[str, str]]:
    """Return the form fields and headers that authenticate ``client_id``."""
    if client_id == "app":
        return {"client_id": "app"}, {}
    if client_id == "basic":
        raw = f"basic:{SECRETS['basic']}".encode()
        return {}, {"authorization": "Basic " + base64.b64encode(raw).decode()}
    if client_id == "post":
        return {"client_id": "post", "client_secret": SECRETS["post"]}, {}
    key = rsa_key("inline-key") if client_id == "inline" else ec_key("url-key")
    return {
        "client_assertion_type": "urn:ietf:params:oauth:client-assertion-type:jwt-bearer",
        "client_assertion": assertion(key, client_id),
    }, {}


async def token(browser: Browser, client_id: str, **form: str) -> httpx.Response:
    fields, headers = credentials(client_id)
    return await browser.http.post("/token", data={**form, **fields}, headers=headers)


@pytest.mark.parametrize("client_id", ["app", "basic", "post", "inline", "by-url"])
async def test_code_flow_and_two_refresh_cycles(client_id: str) -> None:
    built = await server()
    async with Browser(built.app, base_url=AUTH, stop_at=REDIRECT) as browser:
        scope = "launch/patient patient/*.rs openid fhirUser offline_access"
        page = await browser.get(
            "/authorize?" + urlencode({**PARAMS, "client_id": client_id, "scope": scope})
        )
        page = await browser.submit(page, {"username": "alice", "password": PASSWORD})
        page = await browser.submit(page, button=("decision", "approve"))
        code = final_query(page)["code"]
        first = await token(
            browser,
            client_id,
            grant_type="authorization_code",
            code=code,
            redirect_uri=REDIRECT,
            code_verifier=VERIFIER,
        )
        assert first.status_code == 200, first.text
        body: dict[str, Any] = first.json()
        tokens = [body["refresh_token"]]
        for _ in range(2):
            refreshed = await token(
                browser, client_id, grant_type="refresh_token", refresh_token=tokens[-1]
            )
            assert refreshed.status_code == 200, refreshed.text
            again = refreshed.json()
            assert again["patient"] == "p1"
            assert "id_token" in again
            tokens.append(again["refresh_token"])
        replay = await token(
            browser, client_id, grant_type="refresh_token", refresh_token=tokens[0]
        )
        newest = await token(
            browser, client_id, grant_type="refresh_token", refresh_token=tokens[-1]
        )
    assert replay.json()["error"] == "invalid_grant"
    assert newest.json()["error"] == "invalid_grant"


async def test_refresh_errors_over_http() -> None:
    built = await server()
    async with Browser(built.app, base_url=AUTH, stop_at=REDIRECT) as browser:
        missing = await token(browser, "app", grant_type="refresh_token")
        unknown = await token(browser, "app", grant_type="refresh_token", refresh_token="nope")
    assert missing.json()["error"] == "invalid_request"
    assert unknown.json()["error"] == "invalid_grant"
