"""End to end: EHR launch (spec US2 scenarios 1-7)."""

from __future__ import annotations

from datetime import timedelta
from typing import TYPE_CHECKING
from urllib.parse import urlencode

import pytest

from fracm.context import LaunchContext
from tests.e2e.app import build_app
from tests.e2e.browser import Browser, Page
from tests.e2e.test_standalone_flow import PARAMS, exchange, final_query
from tests.support.app import ADMIN
from tests.support.authz import PASSWORD
from tests.support.clients import AUTH, REDIRECT, public_draft

if TYPE_CHECKING:
    from fracm.storage import SessionProvider
    from tests.e2e.app import TestServer

pytestmark = pytest.mark.anyio
FULL_CONTEXT = {
    "patient": "123",
    "encounter": "456",
    "fhirContext": [
        {"reference": "Appointment/789"},
        {"canonical": "https://x.org/Questionnaire/q|1", "type": "Questionnaire"},
    ],
    "need_patient_banner": False,
    "smart_style_url": "https://ehr.example.org/style.json",
    "intent": "reconcile-medications",
    "tenant": "org-1",
    "extensions": {"__dark_mode": True},
}


@pytest.fixture
async def server(sessions: SessionProvider) -> TestServer:
    return await build_app(sessions)


async def create_launch(browser: Browser, **body: object) -> str:
    payload = {"client_id": "app", "user_id": "alice", **FULL_CONTEXT, **body}
    response = await browser.http.post("/launches", json=payload, headers=ADMIN)
    assert response.status_code == 201, response.text
    return str(response.json()["launch"])


async def launch(browser: Browser, value: str, scope: str = "launch openid fhirUser") -> Page:
    params = {**PARAMS, "scope": scope, "launch": value}
    return await browser.get("/authorize?" + urlencode(params))


async def sign_in(browser: Browser, page: Page, user: str = "alice") -> Page:
    assert "/authorize/login" in page.url
    return await browser.submit(page, {"username": user, "password": PASSWORD})


async def approve(browser: Browser, page: Page) -> Page:
    assert "/authorize/consent" in page.url
    return await browser.submit(page, button=("decision", "approve"))


@pytest.mark.smart("SMART-LAUNCH-09")
@pytest.mark.smart("SMART-LAUNCH-10")
async def test_context_round_trips_without_patient_scopes(server: TestServer) -> None:
    async with Browser(server.app, base_url=AUTH, stop_at=REDIRECT) as browser:
        value = await create_launch(browser)
        done = await approve(browser, await sign_in(browser, await launch(browser, value)))
        response = await exchange(browser, final_query(done)["code"])
    body = response.json()
    assert response.status_code == 200
    for key in ("patient", "encounter", "need_patient_banner", "smart_style_url", "intent"):
        assert body[key] == FULL_CONTEXT[key]
    assert body["tenant"] == "org-1"
    assert body["fhirContext"] == FULL_CONTEXT["fhirContext"]
    assert body["__dark_mode"] is True


async def test_existing_session_skips_sign_in_but_never_the_session(server: TestServer) -> None:
    async with Browser(server.app, base_url=AUTH, stop_at=REDIRECT) as browser:
        first = await create_launch(browser)
        await approve(browser, await sign_in(browser, await launch(browser, first)))
        second = await create_launch(browser, patient="999")
        done = await launch(browser, second)
        params = final_query(done)
        response = await exchange(browser, params["code"])
    assert response.json()["patient"] == "999"
    # A fresh browser holding only the launch value must still sign in.
    async with Browser(server.app, base_url=AUTH, stop_at=REDIRECT) as stranger:
        third = await create_launch(stranger)
        assert "/authorize/login" in (await launch(stranger, third)).url


@pytest.mark.parametrize("problem", ["reuse", "expired", "other-client", "other-user"])
async def test_unusable_launches(server: TestServer, problem: str) -> None:
    await server.server.clients.create(public_draft(client_id="other"), actor=None)
    server.authenticator.add("mallory")
    async with Browser(server.app, base_url=AUTH, stop_at=REDIRECT) as browser:
        if problem == "other-client":
            value = await create_launch(browser, client_id="other")
        elif problem == "expired":
            issued = await server.server.authz.launches.create(
                "app", LaunchContext(patient="1"), user_id="alice", ttl=timedelta(seconds=-1)
            )
            value = issued.value
        else:
            value = await create_launch(browser)
        if problem == "reuse":
            await approve(browser, await sign_in(browser, await launch(browser, value)))
            done = await launch(browser, value)
        else:
            user = "mallory" if problem == "other-user" else "alice"
            done = await sign_in(browser, await launch(browser, value), user)
    expected = "access_denied" if problem == "other-user" else "invalid_request"
    assert final_query(done)["error"] == expected
