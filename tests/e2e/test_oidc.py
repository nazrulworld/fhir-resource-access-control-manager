"""End to end: OpenID Connect behaviour and signing-key rotation (spec US3, SC-007)."""

from __future__ import annotations

import base64
import json
from typing import TYPE_CHECKING, Any, cast
from urllib.parse import urlencode

import pytest
from joserfc import jwt
from joserfc.jwk import KeySet, RSAKey
from pydantic import SecretStr

from fracm.config import KeySettings
from fracm.keys import DatabaseKeyProvider
from fracm.keys import database as key_database
from fracm.storage import InMemorySessionProvider
from tests.e2e.app import build_app
from tests.e2e.browser import Browser, Page
from tests.e2e.test_standalone_flow import PARAMS, exchange, final_query
from tests.support.authz import PASSWORD
from tests.support.clients import AUTH, REDIRECT

if TYPE_CHECKING:
    from tests.e2e.app import TestServer

pytestmark = pytest.mark.anyio


@pytest.fixture
async def server() -> TestServer:
    built = await build_app(InMemorySessionProvider())
    built.directory.patients["alice"] = built.directory.patients["alice"][:1]
    return built


async def go(browser: Browser, **overrides: str) -> Page:
    return await browser.get("/authorize?" + urlencode({**PARAMS, **overrides}))


async def sign_in(browser: Browser, page: Page, user: str = "alice") -> Page:
    assert "/authorize/login" in page.url, page.url
    return await browser.submit(page, {"username": user, "password": PASSWORD}, form=-1)


async def finish(browser: Browser, page: Page) -> dict[str, str]:
    if "/authorize/consent" in page.url:
        page = await browser.submit(page, button=("decision", "approve"))
    return final_query(page)


async def tokens(browser: Browser, page: Page) -> dict[str, Any]:
    params = await finish(browser, page)
    response = await exchange(browser, params["code"])
    assert response.status_code == 200, response.text
    return cast("dict[str, Any]", response.json())


def kid_of(token: str) -> str:
    header = token.split(".", maxsplit=1)[0]
    decoded = json.loads(base64.urlsafe_b64decode(header + "=" * (-len(header) % 4)))
    return str(decoded["kid"])


async def verify(browser: Browser, token: str) -> dict[str, Any]:
    jwks = (await browser.http.get("/jwks")).json()
    key_set = KeySet.import_key_set(jwks)
    return dict(jwt.decode(token, key_set, algorithms=["RS256"]).claims)


@pytest.mark.smart("OIDC-03")
@pytest.mark.smart("OIDC-05")
@pytest.mark.parametrize(
    ("scope", "id_token", "fhir_user"),
    [
        ("launch/patient patient/*.rs openid fhirUser", True, True),
        ("launch/patient patient/*.rs openid", True, False),
        ("launch/patient patient/*.rs", False, False),
    ],
)
async def test_identity_claims(
    server: TestServer, scope: str, id_token: bool, fhir_user: bool
) -> None:
    async with Browser(server.app, base_url=AUTH, stop_at=REDIRECT) as browser:
        body = await tokens(browser, await sign_in(browser, await go(browser, scope=scope)))
        assert ("id_token" in body) is id_token
        if id_token:
            claims = await verify(browser, body["id_token"])
            assert claims["nonce"] == "nonce-1"
            assert claims["aud"] == "app"
            assert claims["sub"] == "alice"
            assert isinstance(claims["auth_time"], int)
            assert ("fhirUser" in claims) is fhir_user


@pytest.mark.smart("OIDC-01")
@pytest.mark.smart("OIDC-02")
async def test_prompt_none(server: TestServer) -> None:
    async with Browser(server.app, base_url=AUTH, stop_at=REDIRECT) as browser:
        first = await go(browser, prompt="none")
        assert final_query(first)["error"] == "login_required"
        assert first.response.status_code == 302
        await tokens(browser, await sign_in(browser, await go(browser)))
        silent = await go(browser, prompt="none")
        assert "code" in final_query(silent)
        wider = await go(browser, prompt="none", scope="launch/patient patient/*.rs offline_access")
        assert final_query(wider)["error"] == "consent_required"
        mixed = await go(browser, prompt="none select_account")
        assert final_query(mixed)["error"] == "account_selection_required"


async def test_prompt_login_max_age_and_login_hint(server: TestServer) -> None:
    async with Browser(server.app, base_url=AUTH, stop_at=REDIRECT) as browser:
        hinted = await go(browser, login_hint="alice")
        assert 'value="alice"' in hinted.html
        first = await verify(
            browser, (await tokens(browser, await sign_in(browser, hinted)))["id_token"]
        )
        assert "/authorize/login" in (await go(browser, prompt="login")).url
        assert "/authorize/login" in (await go(browser, max_age="0")).url
        kept = await tokens(browser, await go(browser, max_age="3600"))
        assert (await verify(browser, kept["id_token"]))["auth_time"] == first["auth_time"]


async def test_select_account(server: TestServer) -> None:
    server.authenticator.add("bob")
    server.directory.patients["bob"] = server.directory.patients["alice"]
    async with Browser(server.app, base_url=AUTH, stop_at=REDIRECT) as browser:
        await tokens(browser, await sign_in(browser, await go(browser)))
        page = await go(browser, prompt="select_account")
        assert "Continue as Alice" in page.html
        assert "Use another account" in page.html
        kept = await tokens(browser, await browser.submit(page, form=0))
        assert (await verify(browser, kept["id_token"]))["sub"] == "alice"
        page = await go(browser, prompt="select_account")
        switched = await tokens(browser, await sign_in(browser, page, "bob"))
        assert (await verify(browser, switched["id_token"]))["sub"] == "bob"


@pytest.mark.smart("OIDC-06")
async def test_rotation_keeps_old_tokens_verifiable(monkeypatch: pytest.MonkeyPatch) -> None:
    real = key_database.generate_rsa_key

    def fast(bits: int) -> tuple[RSAKey, bytes]:
        del bits
        return real(2048)

    monkeypatch.setattr(key_database, "generate_rsa_key", fast)
    sessions = InMemorySessionProvider()
    keys = DatabaseKeyProvider(
        settings=KeySettings(
            master_keys={"m": SecretStr(base64.b64encode(b"m" * 32).decode())},
            active_master_key_id="m",
        ),
        sessions=sessions,
    )
    server = await build_app(sessions, keys=keys)
    server.directory.patients["alice"] = server.directory.patients["alice"][:1]
    async with Browser(server.app, base_url=AUTH, stop_at=REDIRECT) as browser:
        old = await tokens(browser, await sign_in(browser, await go(browser)))
        old_kid = kid_of(old["access_token"])
        published = {k["kid"] for k in (await browser.http.get("/jwks")).json()["keys"]}
        assert len(published) == 2  # active + pre-published next
        await keys.rotate()
        new = await tokens(browser, await go(browser, state="after"))
        new_kid = kid_of(new["access_token"])
        assert new_kid != old_kid
        assert new_kid in published  # the pre-published key became active
        assert (await verify(browser, old["access_token"]))["sub"] == "alice"
        assert (await verify(browser, new["access_token"]))["sub"] == "alice"
