"""Full-text search finds the right page for what readers type (FR-015, SC-006)."""

# Playwright ships partial type information.
# pyright: reportUnknownMemberType=false, reportUnknownVariableType=false, reportUnknownArgumentType=false, reportMissingTypeStubs=false

from __future__ import annotations

import tomllib
from typing import TYPE_CHECKING
from urllib.parse import urlencode

import pytest

from tests.docs.conftest import ROOT

if TYPE_CHECKING:
    from pathlib import Path

    from playwright.sync_api import Browser

pytestmark = pytest.mark.docs
QUERIES: list[dict[str, str]] = tomllib.loads(
    (ROOT / "docs" / "_search_queries.toml").read_text(encoding="utf-8")
)["query"]
TOP = 10


def test_there_are_twenty_queries_for_existing_pages(built_html: Path) -> None:
    assert len(QUERIES) == 20
    missing = [q["expect"] for q in QUERIES if not (built_html / f"{q['expect']}.html").is_file()]
    assert not missing


def test_search_finds_the_expected_pages(browser: Browser, site_url: str) -> None:
    page = browser.new_page()
    misses: list[str] = []
    for query in QUERIES:
        page.goto(f"{site_url}/search.html?{urlencode({'q': query['text']})}")
        page.locator("#search-results .search-summary").wait_for(timeout=15000)
        results = page.locator("#search-results ul.search > li > a")
        hrefs = [
            str(results.nth(i).get_attribute("href")) for i in range(min(TOP, results.count()))
        ]
        if not any(href.split("#", 1)[0].endswith(f"{query['expect']}.html") for href in hrefs):
            misses.append(f"{query['text']!r}: expected {query['expect']}, got {hrefs}")
    page.close()
    assert not misses, "\n".join(misses)
