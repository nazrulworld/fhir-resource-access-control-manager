"""US3 end to end: clients revoke tokens at the revocation endpoint (RFC 7009)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import httpx
import pytest

from fracm.clients import ClientType
from fracm.oauth import TokenEndpointAuthMethod
from fracm.resource_servers import ResourceServerDraft
from fracm.storage import InMemorySessionProvider
from fracm.token_endpoint import JWT_BEARER
from tests.e2e.app import build_app
from tests.e2e.browser import Browser
from tests.e2e.test_standalone_flow import authorize, exchange, final_query, sign_in_and_approve
from tests.support.assertions import assertion
from tests.support.clients import AUTH, R4, REDIRECT, backend_draft, public_draft, registry_settings
from tests.support.keys import rsa_key

if TYPE_CHECKING:
    from tests.e2e.app import TestServer

pytestmark = pytest.mark.anyio

SCOPE = "launch/patient patient/*.rs offline_access"


async def _server() -> tuple[TestServer, str, str]:
    server = await build_app(
        InMemorySessionProvider(),
        registry_settings(
            introspection_endpoint=f"{AUTH}/introspect",
            revocation_endpoint=f"{AUTH}/revoke",
            extra_auth_methods=("client_secret_post",),
        ),
    )
    registry = server.server.resource_servers
    assert registry is not None
    fhir = await registry.register(ResourceServerDraft("FHIR", frozenset({R4})))
    _, issued = await server.server.clients.create(
        public_draft(
            client_id="conf",
            client_type=ClientType.CONFIDENTIAL_SYMMETRIC,
            token_endpoint_auth_method=TokenEndpointAuthMethod.CLIENT_SECRET_BASIC,
            scope=SCOPE,
        ),
        actor=None,
    )
    assert issued is not None
    await server.server.clients.create(backend_draft(client_id="svc"), actor=None)
    await server.server.clients.create(public_draft(client_id="other", scope=SCOPE), actor=None)
    return server, fhir.credential, issued.value.reveal()


def _http(server: TestServer) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(server.app), base_url=AUTH)


async def _login(server: TestServer, client_id: str = "app", **auth: Any) -> dict[str, Any]:
    async with Browser(server.app, base_url=AUTH, stop_at=REDIRECT) as browser:
        page = await authorize(browser, scope=SCOPE, client_id=client_id)
        page = await sign_in_and_approve(browser, page)
        code = final_query(page)["code"]
        if auth:
            form = {
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": REDIRECT,
                "code_verifier": "v" * 43,
            }
            response = await browser.http.post("/token", data=form, **auth)
        else:
            response = await exchange(browser, code, client_id=client_id)
    assert response.status_code == 200, response.text
    return dict(response.json())


async def _active(server: TestServer, credential: str, token: str) -> bool:
    async with _http(server) as http:
        response = await http.post(
            "/introspect", data={"token": token}, headers={"Authorization": f"Bearer {credential}"}
        )
    return bool(response.json()["active"])


async def _revoke(server: TestServer, token: str, **kwargs: Any) -> httpx.Response:
    data = {"token": token, **kwargs.pop("data", {"client_id": "app"})}
    async with _http(server) as http:
        return await http.post("/revoke", data=data, **kwargs)


@pytest.mark.smart("RFC7009-01")
@pytest.mark.smart("RFC7009-03")
async def test_refresh_revocation_ends_the_grant() -> None:
    server, rs, _ = await _server()
    issued = await _login(server)
    response = await _revoke(server, issued["refresh_token"], data={"client_id": "app"})
    assert response.status_code == 200
    assert response.content == b""
    assert response.headers["Cache-Control"] == "no-store"
    assert not await _active(server, rs, issued["access_token"])
    async with _http(server) as http:
        refreshed = await http.post(
            "/token",
            data={
                "grant_type": "refresh_token",
                "refresh_token": issued["refresh_token"],
                "client_id": "app",
            },
        )
    assert refreshed.status_code == 400
    assert refreshed.json()["error"] == "invalid_grant"


@pytest.mark.smart("RFC7009-06")
async def test_access_revocation_leaves_the_refresh_token_working() -> None:
    server, rs, _ = await _server()
    issued = await _login(server)
    response = await _revoke(
        server,
        issued["access_token"],
        data={"client_id": "app", "token_type_hint": "refresh_token"},
    )
    assert response.status_code == 200
    assert not await _active(server, rs, issued["access_token"])
    assert await _active(server, rs, issued["refresh_token"])


async def test_confidential_and_backend_clients_authenticate() -> None:
    server, rs, secret = await _server()
    issued = await _login(server, "conf", auth=("conf", secret))
    by_basic = await _revoke(server, issued["access_token"], data={}, auth=("conf", secret))
    assert by_basic.status_code == 200
    assert not await _active(server, rs, issued["access_token"])
    key = rsa_key("backend-rsa")
    async with _http(server) as http:
        token = (
            await http.post(
                "/token",
                data={
                    "grant_type": "client_credentials",
                    "scope": "system/Observation.rs",
                    "client_assertion_type": JWT_BEARER,
                    "client_assertion": assertion(key, "svc"),
                },
            )
        ).json()["access_token"]
    signed = {"client_assertion_type": JWT_BEARER, "client_assertion": assertion(key, "svc")}
    assert (await _revoke(server, token, data=signed)).status_code == 200
    assert not await _active(server, rs, token)


async def test_failed_authentication_is_401() -> None:
    server, _, secret = await _server()
    issued = await _login(server, "conf", auth=("conf", secret))
    wrong_basic = await _revoke(server, issued["access_token"], data={}, auth=("conf", "nope"))
    assert wrong_basic.status_code == 401
    assert wrong_basic.json()["error"] == "invalid_client"
    assert "Basic" in wrong_basic.headers["WWW-Authenticate"]
    unknown = await _revoke(server, issued["access_token"], data={"client_id": "nobody"})
    assert unknown.status_code == 401
    assert "WWW-Authenticate" not in unknown.headers
    missing_secret = await _revoke(server, issued["access_token"], data={"client_id": "conf"})
    assert missing_secret.status_code == 401


async def test_request_errors() -> None:
    server, _, _ = await _server()
    async with _http(server) as http:
        missing = await http.post("/revoke", data={"client_id": "app"})
        as_json = await http.post("/revoke", json={"token": "x", "client_id": "app"})
        repeated = await http.post(
            "/revoke",
            content=b"token=a&token=b&client_id=app",
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
    for response in (missing, as_json, repeated):
        assert response.status_code == 400
        assert response.json()["error"] == "invalid_request"


@pytest.mark.smart("RFC7009-02")
@pytest.mark.smart("RFC7009-05")
async def test_responses_never_reveal_whether_a_token_exists() -> None:
    server, rs, _ = await _server()
    mine = await _login(server)
    foreign = await _login(server, "other")
    responses = [
        await _revoke(server, mine["access_token"]),
        await _revoke(server, mine["access_token"]),
        await _revoke(server, "unknown-token"),
        await _revoke(server, "a.b.c"),
        await _revoke(server, foreign["access_token"]),
        await _revoke(server, foreign["refresh_token"]),
    ]
    for response in responses:
        assert response.status_code == 200
        assert response.content == b""
        assert dict(response.headers) == dict(responses[0].headers)
    assert not await _active(server, rs, mine["access_token"])
    assert await _active(server, rs, foreign["access_token"])
    assert await _active(server, rs, foreign["refresh_token"])
