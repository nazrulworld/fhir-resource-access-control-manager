"""SC-006: the default UI has no WCAG 2.1 A/AA violations (axe-core in Chromium).

Run with ``uv run pytest -m a11y --no-cov`` after ``uv run playwright install chromium``.
"""

# Playwright and axe-playwright-python ship partial type information.
# pyright: reportUnknownMemberType=false, reportUnknownVariableType=false, reportUnknownArgumentType=false, reportMissingTypeStubs=false

from __future__ import annotations

import socket
import threading
import time
from contextlib import asynccontextmanager
from typing import TYPE_CHECKING
from urllib.parse import urlencode

import pytest

from tests.e2e.test_standalone_flow import PARAMS

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, Iterator

pytestmark = pytest.mark.a11y
TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@pytest.fixture(scope="module")
def base_url() -> Iterator[str]:
    import uvicorn  # noqa: PLC0415
    from fastapi import FastAPI  # noqa: PLC0415

    from fracm.config import UiSettings  # noqa: PLC0415
    from fracm.storage import InMemorySessionProvider  # noqa: PLC0415
    from tests.e2e.app import build_app  # noqa: PLC0415
    from tests.support.clients import registry_settings  # noqa: PLC0415

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
        settings = registry_settings(
            allow_http_loopback=True, ui=UiSettings(locales=("en", "x_test"))
        )
        built = await build_app(InMemorySessionProvider(), settings=settings)
        app.mount("/", built.app)
        yield

    port = _free_port()
    server = uvicorn.Server(
        uvicorn.Config(FastAPI(lifespan=lifespan), host="127.0.0.1", port=port, log_level="error")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 15
    while not server.started:
        if time.monotonic() > deadline:  # pragma: no cover - only when the server hangs
            msg = "uvicorn did not start"
            raise RuntimeError(msg)
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(timeout=10)


@pytest.mark.parametrize("locale", ["en", "x-test"])
def test_pages_have_no_wcag_violations(base_url: str, locale: str) -> None:
    from axe_playwright_python.sync_playwright import Axe  # type: ignore[import-untyped]  # noqa: PLC0415
    from playwright.sync_api import sync_playwright  # noqa: PLC0415

    axe = Axe()
    audited: dict[str, int] = {}
    reports: list[str] = []

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page()

        def audit(name: str) -> None:
            results = axe.run(page, options={"runOnly": {"type": "tag", "values": TAGS}})
            audited[name] = results.violations_count
            if results.violations_count:
                reports.append(f"{name}:\n{results.generate_report()}")

        query = {**PARAMS, "ui_locales": locale}
        page.goto(f"{base_url}/authorize?" + urlencode({**query, "redirect_uri": "x"}))
        audit("error")
        page.goto(
            f"{base_url}/authorize?"
            + urlencode({**query, "scope": PARAMS["scope"] + " offline_access"})
        )
        audit("login")
        page.fill("#fracm-username", "alice")
        page.fill("#fracm-password", "wrong")
        page.click("button[type=submit]")
        audit("login-error")
        page.fill("#fracm-username", "alice")
        page.fill("#fracm-password", "correct horse")
        page.click("button[type=submit]")
        audit("patient")
        page.check("#fracm-patient-1")
        page.click("form[method=post] button[type=submit]")
        audit("consent")
        browser.close()

    assert set(audited) == {"error", "login", "login-error", "patient", "consent"}
    assert not reports, "\n".join(reports)
