"""End to end: standalone launch through the default UI and /token (US1, SC-001)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest
from joserfc import jwt
from joserfc.jwk import KeySet

from tests.e2e.app import build_app
from tests.e2e.browser import Browser, Page
from tests.support.authz import CHALLENGE, PASSWORD, VERIFIER
from tests.support.clients import AUTH, R4, REDIRECT

if TYPE_CHECKING:
    from fracm.storage import SessionProvider
    from tests.e2e.app import TestServer

pytestmark = pytest.mark.anyio
PARAMS = {
    "response_type": "code",
    "client_id": "app",
    "redirect_uri": REDIRECT,
    "state": "st-1",
    "aud": R4,
    "scope": "launch/patient patient/*.rs openid fhirUser",
    "code_challenge": CHALLENGE,
    "code_challenge_method": "S256",
    "nonce": "nonce-1",
}


@pytest.fixture
async def server(sessions: SessionProvider) -> TestServer:
    return await build_app(sessions)


def final_query(page: Page) -> dict[str, str]:
    assert page.url.startswith(REDIRECT), page.url
    return {k: v[0] for k, v in parse_qs(urlsplit(page.url).query).items()}


async def authorize(browser: Browser, *, post: bool = False, **overrides: str) -> Page:
    params = {**PARAMS, **overrides}
    if post:
        return await browser.post("/authorize", params)
    return await browser.get("/authorize?" + urlencode(params))


async def sign_in_and_approve(browser: Browser, page: Page) -> Page:
    assert "/authorize/login" in page.url
    page = await browser.submit(page, {"username": "alice", "password": PASSWORD})
    assert "/authorize/patient" in page.url
    page = await browser.submit(page, {"patient_id": "p2"})
    assert "/authorize/consent" in page.url
    return await browser.submit(page, button=("decision", "approve"))


async def exchange(browser: Browser, code: str, **overrides: str) -> Any:
    form = {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": REDIRECT,
        "code_verifier": VERIFIER,
        "client_id": "app",
        **overrides,
    }
    return await browser.http.post("/token", data=form)


@pytest.mark.smart("SMART-LAUNCH-06")
@pytest.mark.smart("SMART-LAUNCH-07")
@pytest.mark.smart("SMART-LAUNCH-15")
@pytest.mark.smart("RFC9207-01")
@pytest.mark.parametrize("post", [False, True], ids=["get", "post"])
async def test_full_standalone_flow(server: TestServer, post: bool) -> None:
    async with Browser(server.app, base_url=AUTH, stop_at=REDIRECT) as browser:
        login = await authorize(browser, post=post)
        assert login.response.status_code == 200
        assert login.response.headers["x-frame-options"] == "DENY"
        assert "default-src 'none'" in login.response.headers["content-security-policy"]
        assert login.response.headers["cache-control"] == "no-store"
        done = await sign_in_and_approve(browser, login)
        assert done.response.status_code == 303
        params = final_query(done)
        assert params["state"] == "st-1"
        assert params["iss"] == AUTH
        response = await exchange(browser, params["code"])
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["pragma"] == "no-cache"
    body = response.json()
    assert body["token_type"] == "Bearer"
    assert body["expires_in"] == 3600
    assert body["patient"] == "p2"
    assert set(body["scope"].split()) == {"launch/patient", "patient/*.rs", "openid", "fhirUser"}
    keys = KeySet.import_key_set(
        cast("Any", {"keys": list(await server.server.keys.public_keys())})
    )
    access = jwt.decode(body["access_token"], keys, algorithms=["RS256"])
    assert access.header["typ"] == "at+jwt"
    assert access.claims["aud"] == R4
    identity = jwt.decode(body["id_token"], keys, algorithms=["RS256"])
    assert identity.claims["nonce"] == "nonce-1"
    assert identity.claims["fhirUser"] == "Practitioner/alice"


async def test_bad_redirect_uri_shows_error_page_without_location(server: TestServer) -> None:
    async with Browser(server.app, base_url=AUTH, stop_at=REDIRECT) as browser:
        page = await authorize(browser, redirect_uri="https://evil.example.org/cb")
    assert page.response.status_code == 400
    assert "location" not in page.response.headers
    assert "Something went wrong" in page.html
    assert "<script" not in page.html


@pytest.mark.smart("SMART-LAUNCH-03")
async def test_redirectable_error_carries_iss(server: TestServer) -> None:
    async with Browser(server.app, base_url=AUTH, stop_at=REDIRECT) as browser:
        page = await authorize(browser, code_challenge_method="plain")
    params = final_query(page)
    assert params == {
        "error": "invalid_request",
        "error_description": "code_challenge_method must be S256",
        "state": "st-1",
        "iss": AUTH,
    }
    assert page.response.status_code == 302


async def test_csrf_is_enforced(server: TestServer) -> None:
    async with Browser(server.app, base_url=AUTH, stop_at=REDIRECT) as browser:
        login = await authorize(browser)
        forged = await browser.submit(
            login, {"username": "alice", "password": PASSWORD, "csrf": "forged"}
        )
    assert forged.response.status_code == 403


async def test_login_failure_rerenders_with_alert(server: TestServer) -> None:
    async with Browser(server.app, base_url=AUTH, stop_at=REDIRECT) as browser:
        login = await authorize(browser)
        failed = await browser.submit(login, {"username": "alice", "password": "nope"})
    assert failed.response.status_code == 400
    assert 'role="alert"' in failed.html
    assert 'aria-invalid="true"' in failed.html


async def test_code_replay_is_rejected(server: TestServer) -> None:
    async with Browser(server.app, base_url=AUTH, stop_at=REDIRECT) as browser:
        params = final_query(await sign_in_and_approve(browser, await authorize(browser)))
        first = await exchange(browser, params["code"])
        second = await exchange(browser, params["code"])
    assert first.status_code == 200
    assert second.status_code == 400
    assert second.json()["error"] == "invalid_grant"


@pytest.mark.parametrize(
    ("data", "headers", "status", "error"),
    [
        (
            {"grant_type": "authorization_code"},
            {"content-type": "application/json"},
            400,
            "invalid_request",
        ),
        ({"grant_type": "password", "client_id": "app"}, None, 400, "unsupported_grant_type"),
        ({"client_id": "app"}, None, 400, "invalid_request"),
        ({"grant_type": "authorization_code", "client_id": "app"}, None, 400, "invalid_request"),
        ({"grant_type": "authorization_code", "client_id": "nobody"}, None, 401, "invalid_client"),
    ],
)
async def test_token_endpoint_errors(
    server: TestServer,
    data: dict[str, str],
    headers: dict[str, str] | None,
    status: int,
    error: str,
) -> None:
    async with Browser(server.app, base_url=AUTH, stop_at=REDIRECT) as browser:
        if headers:
            response = await browser.http.post("/token", content=b"{}", headers=headers)
        else:
            response = await browser.http.post("/token", data=data)
    assert response.status_code == status
    assert response.json()["error"] == error
    assert response.headers["cache-control"] == "no-store"


async def test_token_endpoint_rejects_repeats_large_bodies_and_bad_utf8(server: TestServer) -> None:
    form = {"content-type": "application/x-www-form-urlencoded"}
    async with Browser(server.app, base_url=AUTH, stop_at=REDIRECT) as browser:
        repeated = await browser.http.post("/token", content=b"a=1&a=2", headers=form)
        large = await browser.http.post("/token", content=b"a=" + b"x" * 40000, headers=form)
        binary = await browser.http.post("/token", content=b"a=\xff", headers=form)
        basic = await browser.http.post(
            "/token",
            data={"grant_type": "authorization_code"},
            headers={"authorization": "Basic !!!"},
        )
    for response in (repeated, large):
        assert response.json()["error"] == "invalid_request"
    assert binary.status_code == 400
    assert basic.status_code == 401
    assert basic.headers["www-authenticate"].startswith("Basic")


async def test_oversized_authorize_post_is_413(server: TestServer) -> None:
    async with Browser(server.app, base_url=AUTH, stop_at=REDIRECT) as browser:
        page = await browser.post("/authorize", {**PARAMS, "scope": "x" * 40000})
    assert page.response.status_code == 413
    assert "location" not in page.response.headers


async def test_static_files_and_logout(server: TestServer) -> None:
    async with Browser(server.app, base_url=AUTH, stop_at=REDIRECT) as browser:
        css = await browser.http.get("/authorize/static/fracm.css")
        theme = await browser.http.get("/authorize/static/theme.css")
        missing = await browser.http.get("/authorize/static/nope.css")
        await sign_in_and_approve(browser, await authorize(browser))
        assert any(c.startswith("__Host-fracm_session") for c in browser.http.cookies)
        logout = await browser.http.post("/authorize/logout")
        again = await authorize(browser, state="st-2")
    assert css.headers["content-type"].startswith("text/css")
    assert "--fracm-color-primary" in css.text
    assert theme.text.startswith(":root")
    assert missing.status_code == 404
    assert logout.status_code == 200
    assert "/authorize/login" in again.url


async def test_ui_before_startup_is_503(sessions: SessionProvider) -> None:
    server = await build_app(sessions)
    server.server.ui.runtime = None
    async with Browser(server.app, base_url=AUTH, stop_at=REDIRECT) as browser:
        page = await authorize(browser, redirect_uri="https://evil.example.org/cb")
        css = await browser.http.get("/authorize/static/fracm.css")
    assert page.response.status_code == 503
    assert css.status_code == 404
