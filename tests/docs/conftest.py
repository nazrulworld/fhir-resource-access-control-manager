"""Fixtures for checks on the built documentation (``pytest -m docs``).

Build the site first with ``make -C docs html``; these tests read ``docs/_build/html``.
"""

# Playwright ships partial type information.
# pyright: reportUnknownMemberType=false, reportUnknownVariableType=false, reportUnknownArgumentType=false, reportMissingTypeStubs=false

from __future__ import annotations

import functools
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from collections.abc import Iterator

    from playwright.sync_api import Browser

ROOT = Path(__file__).resolve().parents[2]
BUILT = ROOT / "docs" / "_build" / "html"


class _QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:
        del format, args


@functools.cache
def _require_build() -> Path:
    if not (BUILT / "index.html").is_file():
        pytest.fail("build the documentation first: make -C docs html")
    return BUILT


def serve(directory: Path) -> tuple[ThreadingHTTPServer, str]:
    """Serve ``directory`` over HTTP on a free local port and return the server and its URL."""
    handler = functools.partial(_QuietHandler, directory=str(directory))
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_address[1]}"


@pytest.fixture(scope="session")
def built_html() -> Path:
    """The built site."""
    return _require_build()


@pytest.fixture(scope="session")
def site_url(built_html: Path) -> Iterator[str]:
    """URL of a local server for the built site."""
    server, url = serve(built_html)
    yield url
    server.shutdown()
    server.server_close()


@pytest.fixture(scope="session")
def browser() -> Iterator[Browser]:
    """A headless Chromium."""
    from playwright.sync_api import sync_playwright  # noqa: PLC0415

    with sync_playwright() as playwright:
        launched = playwright.chromium.launch()
        yield launched
        launched.close()
