"""The default UI pages (spec US4 scenarios 1-7, SC-004)."""

from __future__ import annotations

from typing import TYPE_CHECKING
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest

from tests.e2e.test_standalone_flow import PARAMS, exchange
from tests.support.authz import PASSWORD
from tests.ui.pages import all_pages, browser, ui_server

if TYPE_CHECKING:
    from pathlib import Path

    from tests.e2e.browser import Browser, Page

pytestmark = pytest.mark.anyio


async def to_consent(
    b: Browser, scope: str = PARAMS["scope"] + " offline_access", **params: str
) -> Page:
    page = await b.get("/authorize?" + urlencode({**PARAMS, "scope": scope, **params}))
    if "/authorize/login" in page.url:
        page = await b.submit(page, {"username": "alice", "password": PASSWORD})
    if "/authorize/patient" in page.url:
        page = await b.submit(page, {"patient_id": "p1"})
    return page


async def test_every_page_is_secure_and_script_free() -> None:
    server = await ui_server()
    async with browser(server) as b:
        pages = await all_pages(server, b)
    for name, page in pages.items():
        headers = page.response.headers
        assert "default-src 'none'" in headers["content-security-policy"], name
        assert headers["x-frame-options"] == "DENY", name
        assert headers["cache-control"] == "no-store", name
        assert "<script" not in page.html.lower(), name
        assert "<html lang=" in page.html, name


async def test_consent_page_content() -> None:
    server = await ui_server()
    async with browser(server) as b:
        consent = await to_consent(b)
    html = consent.html
    assert "Demo app" in html
    assert "Read and search all of the patient&#39;s health records" in html
    assert "Know which patient is selected" in html
    assert "Patient record: p1" in html
    assert "can keep access when you are not using it" in html
    csp = consent.response.headers["content-security-policy"]
    assert "form-action 'self' https://app.example.org" in csp


async def test_unticking_narrows_the_grant_and_deny() -> None:
    server = await ui_server()
    async with browser(server) as b:
        consent = await to_consent(b)
        done = await b.submit(
            consent, {"scopes": ["launch/patient", "openid"]}, button=("decision", "approve")
        )
        code = parse_qs(urlsplit(done.url).query)["code"][0]
        body = (await exchange(b, code)).json()
        assert set(body["scope"].split()) == {"launch/patient", "openid"}
        again = await to_consent(b, PARAMS["scope"], prompt="consent")
        denied = await b.submit(again, button=("decision", "deny"))
    params = parse_qs(urlsplit(denied.url).query)
    assert params["error"] == ["access_denied"]
    assert params["state"] == ["st-1"]


async def test_remembered_consent_is_one_round_trip() -> None:
    server = await ui_server()
    async with browser(server) as b:
        await b.submit(await to_consent(b), button=("decision", "approve"))
        server.directory.patients["alice"] = server.directory.patients["alice"][:1]
        b.hops.clear()
        done = await b.get(
            "/authorize?" + urlencode({**PARAMS, "scope": PARAMS["scope"] + " offline_access"})
        )
    assert "code=" in done.url
    assert len(b.hops) == 1  # SC-004: a single redirect back to the app


async def test_pre_authorized_client_skips_consent() -> None:
    from dataclasses import replace  # noqa: PLC0415

    server = await ui_server()
    clients = server.server.clients
    client = await clients.get("app")
    async with clients.sessions() as uow:
        await uow.clients.update(
            replace(client, pre_authorized=True, version=client.version + 1),
            expected_version=client.version,
        )
    async with browser(server) as b:
        page = await b.get("/authorize?" + urlencode(PARAMS))
        page = await b.submit(page, {"username": "alice", "password": PASSWORD})
        done = await b.submit(page, {"patient_id": "p1"})
    assert "code=" in done.url


async def test_empty_grant_notice_and_empty_token_scope() -> None:
    server = await ui_server()
    async with browser(server) as b:
        consent = await to_consent(b, scope="user/*.rs")
        assert "has not requested access to any health data" in consent.html
        done = await b.submit(consent, button=("decision", "approve"))
        body = (await exchange(b, parse_qs(urlsplit(done.url).query)["code"][0])).json()
    assert body["scope"] == ""


async def test_template_override_directory(tmp_path: Path) -> None:
    (tmp_path / "login.html").write_text(
        '{% extends "base.html" %}{% block content %}<p>Custom sign-in for '
        "{{ view.client.client_id }}</p>{% endblock %}",
        encoding="utf-8",
    )
    server = await ui_server(template_dirs=(str(tmp_path),))
    async with browser(server) as b:
        page = await b.get("/authorize?" + urlencode(PARAMS))
    assert "Custom sign-in for app" in page.html


async def test_missing_csrf_is_403() -> None:
    server = await ui_server()
    async with browser(server) as b:
        consent = await to_consent(b)
        forged = await b.submit(consent, {"csrf": ""}, button=("decision", "approve"))
    assert forged.response.status_code == 403
