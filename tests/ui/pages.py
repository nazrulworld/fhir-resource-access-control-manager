"""Helpers to reach every UI page of a test server."""

from __future__ import annotations

from typing import TYPE_CHECKING
from urllib.parse import urlencode

from fracm.config import UiSettings
from fracm.storage import InMemorySessionProvider
from tests.e2e.app import build_app
from tests.e2e.browser import Browser, Page
from tests.e2e.test_standalone_flow import PARAMS
from tests.support.authz import PASSWORD
from tests.support.clients import AUTH, REDIRECT, registry_settings

if TYPE_CHECKING:
    from tests.e2e.app import TestServer


async def ui_server(**ui: object) -> TestServer:
    settings = registry_settings(
        extra_auth_methods=("client_secret_post",),
        ui=UiSettings.model_validate({"locales": ("en", "x_test"), **ui}),
    )
    return await build_app(InMemorySessionProvider(), settings=settings)


def browser(server: TestServer) -> Browser:
    return Browser(server.app, base_url=AUTH, stop_at=REDIRECT)


async def all_pages(server: TestServer, b: Browser, **params: str) -> dict[str, Page]:
    """Visit error, login, patient, consent and signed-out pages."""
    pages: dict[str, Page] = {}
    query = urlencode({**PARAMS, "scope": PARAMS["scope"] + " offline_access", **params})
    pages["error"] = await b.get(
        "/authorize?" + urlencode({**PARAMS, "redirect_uri": "x", **params})
    )
    pages["login"] = await b.get("/authorize?" + query)
    pages["login-error"] = await b.submit(pages["login"], {"username": "alice", "password": "no"})
    pages["patient"] = await b.submit(pages["login"], {"username": "alice", "password": PASSWORD})
    pages["consent"] = await b.submit(pages["patient"], {"patient_id": "p1"})
    response = await b.http.post("/authorize/logout")
    pages["logged-out"] = Page(response, str(response.request.url))
    del server
    return pages
