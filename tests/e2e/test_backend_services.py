"""US1 end to end: a backend service obtains a ``system/`` token (backend-services.html)."""

from __future__ import annotations

import base64
import json
import time
from typing import TYPE_CHECKING, Any, cast

import httpx
import pytest
from joserfc import jwt
from joserfc.jwk import KeySet, OctKey

from fracm.clients import ClientStatus
from fracm.storage import InMemorySessionProvider
from fracm.token_endpoint import JWT_BEARER
from fracm.web.forms import MAX_BODY
from tests.e2e.app import build_app
from tests.support.assertions import assertion
from tests.support.clients import AUTH, R4, backend_draft, registry_settings
from tests.support.jwks_host import JwksHost
from tests.support.keys import ec_key, public_jwks, rsa_key

if TYPE_CHECKING:
    from tests.e2e.app import TestServer

pytestmark = pytest.mark.anyio

JWKS_URL = "https://svc.example.org/jwks.json"


async def _server(host: JwksHost | None = None) -> tuple[TestServer, InMemorySessionProvider]:
    sessions = InMemorySessionProvider()
    server = await build_app(
        sessions,
        registry_settings(extra_auth_methods=("client_secret_post",)),
        jwks_transport=None if host is None else host.transport(),
    )
    await server.server.clients.create(backend_draft(client_id="svc"), actor=None)
    return server, sessions


def _http(server: TestServer) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(server.app), base_url=AUTH)


async def _token(server: TestServer, signed: str, **extra: str) -> httpx.Response:
    form = {
        "grant_type": "client_credentials",
        "scope": "system/Observation.rs",
        "client_assertion_type": JWT_BEARER,
        "client_assertion": signed,
        **extra,
    }
    async with _http(server) as http:
        return await http.post("/token", data=form)


@pytest.mark.smart("SMART-BACKEND-01")
@pytest.mark.smart("SMART-BACKEND-02")
@pytest.mark.smart("SMART-BACKEND-03")
@pytest.mark.smart("SMART-BACKEND-08")
@pytest.mark.smart("SMART-BACKEND-09")
async def test_inline_jwks_rs384_and_es384() -> None:
    server, _ = await _server()
    for key in (rsa_key("backend-rsa"), ec_key("backend-ec")):
        response = await _token(server, assertion(key, "svc"))
        assert response.status_code == 200, response.text
        assert response.headers["Cache-Control"] == "no-store"
        body = response.json()
        assert set(body) == {"access_token", "token_type", "expires_in", "scope"}
        assert body["token_type"] == "Bearer"
        assert body["expires_in"] <= 300
        assert body["scope"] == "system/Observation.rs"
        async with _http(server) as http:
            published = (await http.get("/jwks")).json()
        key_set = KeySet.import_key_set(published)
        claims = jwt.decode(body["access_token"], key_set, algorithms=["RS256"]).claims
        assert claims["sub"] == "svc"
        assert claims["aud"] == R4


@pytest.mark.smart("SMART-BACKEND-13")
async def test_jwks_uri_and_key_rotation_without_fetch_storm() -> None:
    old, new = rsa_key("rot-1"), rsa_key("rot-2")
    host = JwksHost(public_jwks(old))
    server, _ = await _server(host)
    await server.server.clients.create(
        backend_draft(client_id="remote", jwks=None, jwks_uri=JWKS_URL), actor=None
    )
    assert (await _token(server, assertion(old, "remote"))).status_code == 200
    assert host.calls == 1
    host.jwks = public_jwks(old, new)
    assert (await _token(server, assertion(new, "remote"))).status_code == 200
    assert host.calls == 2
    for stranger in ("x-1", "x-2", "x-3"):
        response = await _token(server, assertion(rsa_key(stranger), "remote"))
        assert response.status_code == 401
    assert host.calls == 2


def _unsigned(client_id: str) -> str:
    def part(data: dict[str, Any]) -> str:
        return base64.urlsafe_b64encode(json.dumps(data).encode()).rstrip(b"=").decode()

    now = int(time.time())
    claims = {"iss": client_id, "sub": client_id, "aud": f"{AUTH}/token", "exp": now + 60}
    return f"{part({'alg': 'none', 'typ': 'JWT'})}.{part({**claims, 'jti': 'n'})}."


@pytest.mark.smart("SMART-BACKEND-04")
@pytest.mark.smart("SMART-BACKEND-05")
@pytest.mark.smart("SMART-BACKEND-06")
@pytest.mark.smart("SMART-BACKEND-07")
async def test_every_assertion_rejection_is_invalid_client_and_issues_nothing() -> None:
    server, sessions = await _server()
    await server.server.clients.create(backend_draft(client_id="off"), actor=None)
    await server.server.clients.set_status("off", ClientStatus.DISABLED, actor=None)
    key = rsa_key("backend-rsa")
    now = time.time()
    replayed = assertion(key, "svc")
    assert (await _token(server, replayed)).status_code == 200
    hmac_key = OctKey.import_key(b"k" * 32)
    cases = {
        "expired": assertion(key, "svc", now=now - 600),
        # 65 s, not 61 s: int() truncation and the time between signing and checking must not
        # pull the lead back under the 60 s tolerance (that made this test flaky).
        "iat-future": assertion(key, "svc", now=now + 65, exp=int(now) + 200),
        "nbf-future": assertion(key, "svc", nbf=int(now) + 65),
        "exp-too-far": assertion(key, "svc", exp=int(now) + 310),
        "replayed": replayed,
        "wrong-aud": assertion(key, "svc", aud=f"{AUTH}/other"),
        "unknown-kid": assertion(rsa_key("stranger"), "svc"),
        "hs256": jwt.encode(
            {"alg": "HS256", "kid": "backend-rsa", "typ": "JWT"},
            {"iss": "svc", "sub": "svc", "aud": f"{AUTH}/token", "exp": int(now) + 60},
            hmac_key,
            algorithms=["HS256"],
        ),
        "none": _unsigned("svc"),
        "iss-not-sub": assertion(key, "svc", sub="other"),
        "unknown-client": assertion(key, "nobody"),
        "disabled-client": assertion(key, "off"),
    }
    before = len(sessions.store.access_tokens)
    for name, signed in cases.items():
        response = await _token(server, signed)
        assert response.status_code == 401, name
        assert response.json()["error"] == "invalid_client", name
    assert len(sessions.store.access_tokens) == before


async def test_clock_skew_up_to_sixty_seconds_is_accepted() -> None:
    server, _ = await _server()
    key = rsa_key("backend-rsa")
    now = time.time()
    early_iat = assertion(key, "svc", now=now + 59, exp=int(now) + 200)
    early_nbf = assertion(key, "svc", nbf=int(now) + 59)
    for signed in (early_iat, early_nbf):
        assert (await _token(server, signed)).status_code == 200


async def test_request_size_limit() -> None:
    server, _ = await _server()
    key = rsa_key("backend-rsa")
    signed = assertion(key, "svc")
    most = " ".join(["system/Observation.rs"] * 1000)
    accepted = await _token(server, signed, scope=most)
    assert accepted.status_code == 200
    near_limit = " ".join(["system/Observation.rs"] * 1100)  # about 26 KB form-encoded
    processed = await _token(server, assertion(key, "svc"), scope=near_limit)
    assert processed.status_code == 400
    assert processed.json()["error"] == "invalid_scope"  # 1,000-scope cap, not a size error
    too_big = await _token(server, assertion(key, "svc"), scope="x" * MAX_BODY)
    assert too_big.status_code == 400
    assert too_big.json()["error"] == "invalid_request"


@pytest.mark.smart("SMART-BACKEND-12")
async def test_backend_client_cannot_use_a_secret() -> None:
    server, _ = await _server()
    async with _http(server) as http:
        posted = await http.post(
            "/token",
            data={
                "grant_type": "client_credentials",
                "scope": "system/Observation.rs",
                "client_id": "svc",
                "client_secret": "guess",
            },
        )
        basic = await http.post(
            "/token",
            data={"grant_type": "client_credentials", "scope": "system/Observation.rs"},
            auth=("svc", "guess"),
        )
    assert posted.status_code == 401
    assert posted.json()["error"] == "invalid_client"
    assert basic.status_code == 401
    assert "Basic" in basic.headers["WWW-Authenticate"]


@pytest.mark.smart("RFC8707-01")
@pytest.mark.smart("RFC8707-02")
async def test_resource_parameter_over_http() -> None:
    server, _ = await _server()
    key = rsa_key("backend-rsa")
    ok = await _token(server, assertion(key, "svc"), resource=R4)
    assert ok.status_code == 200
    denied = await _token(server, assertion(key, "svc"), resource="https://ehr.example.org/r5")
    assert denied.status_code == 400
    assert denied.json()["error"] == "invalid_target"


async def test_disabled_backend_services_hide_the_grant() -> None:
    sessions = InMemorySessionProvider()
    server = await build_app(sessions, registry_settings(backend_services_enabled=False))
    async with _http(server) as http:
        discovery = (await http.get("/r4/.well-known/smart-configuration")).json()
    assert "client_credentials" not in cast("list[str]", discovery["grant_types_supported"])
