"""UI router edge cases: expired transactions, CSRF, oversized bodies and re-rendered pages."""

from __future__ import annotations

from typing import TYPE_CHECKING
from urllib.parse import urlencode

import pytest

from fracm.authz import PatientSummary
from fracm.storage import InMemorySessionProvider
from tests.e2e.app import build_app
from tests.e2e.browser import Browser, Page
from tests.e2e.test_standalone_flow import PARAMS
from tests.support.authz import PASSWORD
from tests.support.clients import AUTH, REDIRECT

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from tests.e2e.app import TestServer

pytestmark = pytest.mark.anyio
BIG = b"x" * (32 * 1024 + 1)


@pytest.fixture
async def server() -> TestServer:
    return await build_app(InMemorySessionProvider())


async def _chunks() -> AsyncIterator[bytes]:
    yield b"csrf=x&"
    yield BIG


async def to_picker(browser: Browser) -> Page:
    page = await browser.get("/authorize?" + urlencode(PARAMS))
    return await browser.submit(page, {"username": "alice", "password": PASSWORD})


@pytest.mark.parametrize("step", ["login", "patient", "consent"])
async def test_unknown_transaction_pages(server: TestServer, step: str) -> None:
    async with Browser(server.app, base_url=AUTH, stop_at=REDIRECT) as browser:
        page = await browser.get(f"/authorize/{step}?tx=nope")
    assert page.response.status_code == 400
    assert "Something went wrong" in page.html


@pytest.mark.parametrize("step", ["login", "patient", "consent"])
async def test_oversized_and_forged_posts(server: TestServer, step: str) -> None:
    async with Browser(server.app, base_url=AUTH, stop_at=REDIRECT) as browser:
        declared = await browser.http.post(
            f"/authorize/{step}?tx=x",
            content=BIG,
            headers={"content-type": "application/x-www-form-urlencoded"},
        )
        streamed = await browser.http.post(
            f"/authorize/{step}?tx=x",
            content=_chunks(),
            headers={"content-type": "application/x-www-form-urlencoded"},
        )
        forged = await browser.post(f"/authorize/{step}?tx=x", {"csrf": "forged"})
    assert declared.status_code == 413
    assert streamed.status_code == 413
    assert forged.response.status_code == 403


async def test_patient_picker_search_and_rerender(server: TestServer) -> None:
    async with Browser(server.app, base_url=AUTH, stop_at=REDIRECT) as browser:
        picker = await to_picker(browser)
        assert "Ann Smith" in picker.html
        searched = await browser.submit(picker, {"q": "bob"}, form=0)
        assert "Ann Smith" not in searched.html
        assert "Bob" in searched.html
        none = await browser.submit(picker, {"q": "zzz"}, form=0)
        assert "No patients match" in none.html
        retry = await browser.submit(picker, {"patient_id": "someone-else"})
    assert retry.response.status_code == 200
    assert 'role="alert"' in retry.html


async def test_patient_with_birth_date_and_consent_without_data(server: TestServer) -> None:
    from datetime import date  # noqa: PLC0415

    server.directory.patients["alice"] = [
        PatientSummary("p1", "Ann", birth_date=date(1980, 1, 2)),
        PatientSummary("p2", "Bob"),
    ]
    async with Browser(server.app, base_url=AUTH, stop_at=REDIRECT) as browser:
        picker = await to_picker(browser)
        assert "1980-01-02" in picker.html
        page = await browser.get(
            "/authorize?" + urlencode({**PARAMS, "scope": "user/*.rs", "state": "s-empty"})
        )
        assert "has not requested access to any health data" in page.html
        done = await browser.submit(page, button=("decision", "approve"))
    assert "code=" in done.url
