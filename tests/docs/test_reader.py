"""Reader checks on the built site: accessibility, layout, copy buttons, navigation.

FR-016, FR-017, FR-018, FR-019 and SC-008. Run ``make -C docs html`` first, then
``uv run pytest -m docs --no-cov``.
"""

# Playwright and axe-playwright-python ship partial type information.
# pyright: reportUnknownMemberType=false, reportUnknownVariableType=false, reportUnknownArgumentType=false, reportMissingTypeStubs=false

from __future__ import annotations

from typing import TYPE_CHECKING, Literal

import pytest

if TYPE_CHECKING:
    from playwright.sync_api import Browser

pytestmark = pytest.mark.docs
TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]
PAGES = ["index.html", "guides/guard.html", "reference/api/_autosummary/fracm.scopes.html"]


@pytest.mark.parametrize("scheme", ["light", "dark"])
@pytest.mark.parametrize("width", [375, 1280])
def test_pages_meet_wcag_21_aa(
    browser: Browser, site_url: str, scheme: Literal["light", "dark"], width: int
) -> None:
    from axe_playwright_python.sync_playwright import Axe  # type: ignore[import-untyped]  # noqa: PLC0415

    axe = Axe()
    page = browser.new_page(viewport={"width": width, "height": 900}, color_scheme=scheme)
    reports: list[str] = []
    for path in PAGES:
        page.goto(f"{site_url}/{path}")
        page.wait_for_load_state("networkidle")
        results = axe.run(page, options={"runOnly": {"type": "tag", "values": TAGS}})
        if results.violations_count:
            reports.append(f"{path} ({scheme}, {width}px):\n{results.generate_report()}")
        if width == 375:
            overflow = page.evaluate(
                "document.documentElement.scrollWidth - document.documentElement.clientWidth"
            )
            if overflow > 0:
                reports.append(f"{path} scrolls horizontally by {overflow}px at 375px")
    page.close()
    assert not reports, "\n".join(reports)


def test_copy_button_copies_code_without_prompts_or_output(browser: Browser, site_url: str) -> None:
    context = browser.new_context(permissions=["clipboard-read", "clipboard-write"])
    page = context.new_page()
    page.goto(f"{site_url}/index.html")
    block = page.locator("div.highlight-pycon, div.doctest").first
    block.hover()
    block.locator("button.copybtn").click()
    copied = str(page.evaluate("navigator.clipboard.readText()"))
    context.close()
    assert "from fracm.scopes import" in copied
    assert ">>>" not in copied
    assert "..." not in copied.split("\n", maxsplit=1)[0]
    assert "AccessOutcome.ALLOW" not in copied


def test_guides_offer_navigation_and_edit_links(browser: Browser, site_url: str) -> None:
    page = browser.new_page()
    page.goto(f"{site_url}/guides/guard.html")
    edit = page.locator("a:has-text('Edit on GitHub')")
    assert edit.count() >= 1
    assert "/edit/main/docs/guides/guard.md" in str(edit.first.get_attribute("href"))
    assert page.locator(".prev-next-area a").count() == 2
    assert page.locator(".bd-sidebar-primary a[href*='authorization-server']").count() >= 1
    assert page.locator(".bd-toc a[href='#required-constraints']").count() == 1
    page.close()


def test_experimental_pages_show_the_notice(browser: Browser, site_url: str) -> None:
    page = browser.new_page()
    page.goto(f"{site_url}/guides/app-state.html")
    notice = page.locator(".admonition.fracm-experimental").first
    assert "may change in minor releases" in notice.inner_text()
    page.close()
