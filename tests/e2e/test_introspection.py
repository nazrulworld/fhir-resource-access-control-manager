"""US2 end to end: a resource server introspects tokens from every flow (RFC 7662)."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

import httpx
import pytest
from joserfc import jws

from fracm.clients import ClientStatus
from fracm.resource_servers import ResourceServerDraft, ResourceServerStatus
from fracm.storage import InMemorySessionProvider
from fracm.token_endpoint import JWT_BEARER
from tests.e2e.app import build_app
from tests.e2e.browser import Browser
from tests.e2e.test_ehr_launch import FULL_CONTEXT, approve, create_launch, launch, sign_in
from tests.e2e.test_standalone_flow import authorize, exchange, final_query, sign_in_and_approve
from tests.support.assertions import assertion
from tests.support.clients import AUTH, R4, R5, REDIRECT, backend_draft, registry_settings
from tests.support.keys import rsa_key

if TYPE_CHECKING:
    from tests.e2e.app import TestServer

pytestmark = pytest.mark.anyio

INTROSPECT = f"{AUTH}/introspect"


async def _server() -> tuple[TestServer, str, str]:
    """Return the server and the Bearer credentials of an R4 and an R5 resource server."""
    server = await build_app(
        InMemorySessionProvider(),
        registry_settings(introspection_endpoint=INTROSPECT, extra_auth_methods=()),
    )
    registry = server.server.resource_servers
    assert registry is not None
    r4 = await registry.register(ResourceServerDraft("R4", frozenset({R4})))
    r5 = await registry.register(ResourceServerDraft("R5", frozenset({R5})))
    await server.server.clients.create(backend_draft(client_id="svc"), actor=None)
    return server, r4.credential, r5.credential


def _http(server: TestServer) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(server.app), base_url=AUTH)


async def _introspect(
    server: TestServer, token: str, credential: str | None, **extra: str
) -> httpx.Response:
    headers = {} if credential is None else {"Authorization": f"Bearer {credential}"}
    async with _http(server) as http:
        return await http.post("/introspect", data={"token": token, **extra}, headers=headers)


async def _standalone(server: TestServer, scope: str) -> dict[str, Any]:
    async with Browser(server.app, base_url=AUTH, stop_at=REDIRECT) as browser:
        page = await sign_in_and_approve(browser, await authorize(browser, scope=scope))
        response = await exchange(browser, final_query(page)["code"])
    assert response.status_code == 200, response.text
    return dict(response.json())


async def _backend(server: TestServer) -> dict[str, Any]:
    async with _http(server) as http:
        response = await http.post(
            "/token",
            data={
                "grant_type": "client_credentials",
                "scope": "system/Observation.rs",
                "client_assertion_type": JWT_BEARER,
                "client_assertion": assertion(rsa_key("backend-rsa"), "svc"),
            },
        )
    assert response.status_code == 200, response.text
    return dict(response.json())


@pytest.mark.smart("SMART-INTROSPECT-01")
@pytest.mark.smart("SMART-INTROSPECT-02")
@pytest.mark.smart("SMART-INTROSPECT-03")
@pytest.mark.smart("RFC7662-01")
@pytest.mark.smart("RFC7662-06")
async def test_standalone_token_introspects_as_issued() -> None:
    server, r4, _ = await _server()
    issued = await _standalone(server, "launch/patient patient/*.rs openid fhirUser")
    response = await _introspect(server, issued["access_token"], r4, token_type_hint="bogus")
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    assert response.headers["Pragma"] == "no-cache"
    body = response.json()
    assert body["active"] is True
    assert body["scope"] == issued["scope"]
    assert body["client_id"] == "app"
    assert body["patient"] == issued["patient"] == "p2"
    assert body["fhirUser"] == "Practitioner/alice"
    assert (body["iss"], body["aud"], body["sub"], body["token_type"]) == (
        AUTH,
        R4,
        "alice",
        "Bearer",
    )
    assert body["exp"] - body["iat"] == issued["expires_in"]


async def test_ehr_launch_context_round_trips() -> None:
    server, r4, _ = await _server()
    async with Browser(server.app, base_url=AUTH, stop_at=REDIRECT) as browser:
        value = await create_launch(browser)
        done = await approve(browser, await sign_in(browser, await launch(browser, value)))
        issued = (await exchange(browser, final_query(done)["code"])).json()
    body = (await _introspect(server, issued["access_token"], r4)).json()
    assert body["active"] is True
    for key in ("patient", "encounter", "fhirContext", "need_patient_banner", "intent", "tenant"):
        assert body[key] == FULL_CONTEXT[key] == issued[key], key
    assert body["__dark_mode"] is True


async def test_refresh_flow_tokens() -> None:
    server, r4, _ = await _server()
    issued = await _standalone(server, "launch/patient patient/*.rs offline_access")
    async with _http(server) as http:
        refreshed = (
            await http.post(
                "/token",
                data={
                    "grant_type": "refresh_token",
                    "refresh_token": issued["refresh_token"],
                    "client_id": "app",
                },
            )
        ).json()
    new_access = (await _introspect(server, refreshed["access_token"], r4)).json()
    assert new_access["active"] is True
    assert new_access["patient"] == "p2"
    rotated_away = await _introspect(server, issued["refresh_token"], r4)
    assert rotated_away.content == b'{"active":false}'
    current = (await _introspect(server, refreshed["refresh_token"], r4)).json()
    assert current["active"] is True
    assert current["client_id"] == "app"
    assert current["sub"] == "alice"
    assert "token_type" not in current


async def test_backend_token() -> None:
    server, r4, _ = await _server()
    issued = await _backend(server)
    body = (await _introspect(server, issued["access_token"], r4)).json()
    assert body["active"] is True
    assert body["sub"] == body["client_id"] == "svc"
    assert body["scope"] == "system/Observation.rs"
    assert "patient" not in body


@pytest.mark.smart("RFC7662-04")
@pytest.mark.smart("RFC7662-07")
async def test_inactive_responses_are_byte_identical() -> None:
    server, r4, r5 = await _server()
    revoked = (await _backend(server))["access_token"]
    jti = json.loads(jws.extract_compact(revoked.encode()).payload)["jti"]
    assert await server.server.tokens.revoke_access_token(jti)
    foreign = (await _backend(server))["access_token"]
    disabled = await _standalone(server, "launch/patient patient/*.rs")
    await server.server.clients.set_status("app", ClientStatus.DISABLED, actor=None)
    cases = [
        (revoked, r4),
        (foreign, r5),
        (disabled["access_token"], r4),
        ("unknown", r4),
        ("not.a.jwt", r4),
    ]
    responses = [await _introspect(server, token, credential) for token, credential in cases]
    first = responses[0]
    for response in responses:
        assert response.status_code == 200
        assert response.content == b'{"active":false}'
        assert dict(response.headers) == dict(first.headers)


@pytest.mark.smart("RFC7662-02")
@pytest.mark.smart("RFC7662-05")
async def test_only_resource_servers_may_introspect() -> None:
    server, r4, _ = await _server()
    token = (await _backend(server))["access_token"]
    registry = server.server.resource_servers
    assert registry is not None
    [rs, _] = await registry.list()
    await registry.set_status(rs.id, ResourceServerStatus.DISABLED)
    assertion_auth = {
        "client_assertion_type": JWT_BEARER,
        "client_assertion": assertion(rsa_key("backend-rsa"), "svc"),
    }
    async with _http(server) as http:
        attempts = [
            await http.post("/introspect", data={"token": token}),
            await http.post("/introspect", data={"token": token}, auth=("app", "x")),
            await http.post("/introspect", data={"token": token, **assertion_auth}),
            await http.post(
                "/introspect", data={"token": token}, headers={"Authorization": "Bearer frs_no"}
            ),
            await http.post(
                "/introspect", data={"token": token}, headers={"Authorization": f"Bearer {r4}"}
            ),
            await http.post(
                "/introspect",
                content=b'{"token": "x"}',
                headers={"Content-Type": "application/json"},
            ),
        ]
    for response in attempts:
        assert response.status_code == 401
        assert response.json() == {"error": "invalid_client"}
        assert response.headers["WWW-Authenticate"] == 'Basic realm="introspect"'
        assert response.headers["Cache-Control"] == "no-store"


async def test_request_errors_after_authentication() -> None:
    server, r4, _ = await _server()
    auth = {"Authorization": f"Bearer {r4}"}
    async with _http(server) as http:
        missing = await http.post("/introspect", data={"token_type_hint": "x"}, headers=auth)
        empty = await http.post("/introspect", data={"token": ""}, headers=auth)
        repeated = await http.post(
            "/introspect",
            content=b"token=a&token=b",
            headers={**auth, "Content-Type": "application/x-www-form-urlencoded"},
        )
        as_json = await http.post("/introspect", json={"token": "x"}, headers=auth)
        basic = await http.post(
            "/introspect",
            data={"token": "x"},
            auth=((await server.server.resource_servers.list())[0].id, r4),  # type: ignore[union-attr]
        )
    for response in (missing, empty, repeated, as_json):
        assert response.status_code == 400
        assert response.json()["error"] == "invalid_request"
        assert response.headers["Cache-Control"] == "no-store"
    assert basic.status_code == 200
    assert basic.content == b'{"active":false}'
