"""The version switcher and outdated-version banner across published versions (US6, FR-020).

The built site is published twice with tools/docs_publish.py into a temporary gh-pages folder:
once as ``dev`` and once as release line ``9.9``. The second copy gets the switcher settings a
release build would have (``DOCS_VERSION_LABEL=9.9``), so no second Sphinx build is needed.
"""

# Playwright ships partial type information.
# pyright: reportUnknownMemberType=false, reportUnknownVariableType=false, reportUnknownArgumentType=false, reportMissingTypeStubs=false

from __future__ import annotations

import re
import shutil
from typing import TYPE_CHECKING

import pytest
from tools.docs_publish import Build, publish

from tests.docs.conftest import serve

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    from playwright.sync_api import Browser

pytestmark = pytest.mark.docs
MATCH = "theme_switcher_version_match = 'dev';"
JSON = "theme_switcher_json_url = '_static/versions.json';"


def _stage(built: Path, target: Path, label: str, site_url: str, release: str) -> Path:
    """Copy the build as version ``label``.

    The page version the theme compares (``DOCUMENTATION_OPTIONS.VERSION``) is set to
    ``release``, so the banner does not depend on the commit the docs were built from: on a
    release tag that version is final (``0.1.0``), elsewhere it is a ``.devN`` version.
    """
    shutil.copytree(built, target)
    options = target / "_static" / "documentation_options.js"
    options.write_text(
        re.sub(r"VERSION: '[^']*'", f"VERSION: '{release}'", options.read_text("utf-8")),
        encoding="utf-8",
    )
    for page in target.rglob("*.html"):
        text = page.read_text(encoding="utf-8")
        text = text.replace(MATCH, f"theme_switcher_version_match = '{label}';")
        text = text.replace(JSON, f"theme_switcher_json_url = '{site_url}/versions.json';")
        page.write_text(text, encoding="utf-8")
    return target


@pytest.fixture(scope="module")
def versions_url(built_html: Path, tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    root = tmp_path_factory.mktemp("versions")
    site = root / "site"
    site.mkdir()
    server, url = serve(site)
    publish(
        site,
        _stage(built_html, root / "dev", "dev", url, "9.10.0.dev1"),
        Build("dev", "9.10.0.dev1", "main", "a" * 40),
        f"{url}/",
    )
    staged = _stage(built_html, root / "9.9", "9.9", url, "9.9.1")
    (staged / "guides" / "app-state.html").unlink()  # a page this older release does not have
    publish(site, staged, Build("9.9", "9.9.1", "v9.9.1", "b" * 40), f"{url}/")
    yield url
    server.shutdown()
    server.server_close()


def test_switcher_lists_stable_and_dev(browser: Browser, versions_url: str) -> None:
    page = browser.new_page()
    page.goto(f"{versions_url}/dev/guides/guard.html")
    page.locator(".version-switcher__button").first.click()
    items = page.locator(".version-switcher__menu").first.locator("a")
    items.first.wait_for()
    assert [items.nth(i).inner_text().strip() for i in range(items.count())] == [
        "9.9 (stable)",
        "dev",
    ]
    page.close()


def test_switching_keeps_the_page(browser: Browser, versions_url: str) -> None:
    page = browser.new_page()
    page.goto(f"{versions_url}/dev/guides/guard.html")
    page.locator(".version-switcher__button").first.click()
    page.locator(".version-switcher__menu a", has_text="9.9 (stable)").first.click()
    page.wait_for_url(f"{versions_url}/9.9/guides/guard.html")
    page.close()


def test_switching_to_a_missing_page_lands_on_the_version_home(
    browser: Browser, versions_url: str
) -> None:
    page = browser.new_page()
    page.goto(f"{versions_url}/dev/guides/app-state.html")
    page.locator(".version-switcher__button").first.click()
    page.locator(".version-switcher__menu a", has_text="9.9 (stable)").first.click()
    page.wait_for_url(f"{versions_url}/9.9/")
    page.close()


def test_only_non_stable_versions_show_the_warning_banner(
    browser: Browser, versions_url: str
) -> None:
    page = browser.new_page()
    page.goto(f"{versions_url}/dev/index.html")
    banner = page.locator("#bd-header-version-warning")
    banner.wait_for()
    assert "development version" in banner.inner_text()
    assert "/9.9/" in str(banner.locator("a").first.get_attribute("href"))
    page.goto(f"{versions_url}/9.9/index.html")
    page.wait_for_load_state("networkidle")
    assert not page.locator("#bd-header-version-warning").is_visible()
    page.goto(f"{versions_url}/stable/guides/guard.html")
    page.wait_for_url(f"{versions_url}/9.9/guides/guard.html")
    page.close()
