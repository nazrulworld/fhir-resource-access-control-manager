"""Translations and theming (SC-011, FR-024a/b)."""

from __future__ import annotations

from html.parser import HTMLParser
from urllib.parse import urlencode

import pytest

from tests.e2e.test_standalone_flow import PARAMS
from tests.ui.pages import all_pages, browser, ui_server

pytestmark = pytest.mark.anyio
USER_DATA = {"Demo app", "Alice", "Ann Smith", "Bob", "p1", "app", "fracm", "Patient", "x"}


class _Text(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.texts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"code", "style", "title"}:
            self._skip += 1

    def handle_endtag(self, tag: str) -> None:
        if tag in {"code", "style", "title"}:
            self._skip -= 1

    def handle_data(self, data: str) -> None:
        text = data.strip()
        if text and not self._skip:
            self.texts.append(text)


def untranslated(html: str) -> list[str]:
    parser = _Text()
    parser.feed(html)
    leftovers: list[str] = []
    for text in parser.texts:
        stripped = text
        for value in USER_DATA:
            stripped = stripped.replace(value, "")
        stripped = stripped.strip(" .:,()-")
        if stripped and not (text.startswith("⟦") and text.endswith("⟧")) and "⟦" not in text:
            leftovers.append(text)
    return leftovers


async def test_pseudo_locale_covers_every_visible_string() -> None:
    server = await ui_server()
    async with browser(server) as b:
        pages = await all_pages(server, b, ui_locales="x-test")
        b.http.headers["accept-language"] = "x-test"
        pages["error"] = await b.get("/authorize?" + urlencode({**PARAMS, "redirect_uri": "x"}))
        pages["logged-out"] = pages["error"]
    for name, page in pages.items():
        assert untranslated(page.html) == [], name


async def test_locale_fallbacks() -> None:
    server = await ui_server()
    async with browser(server) as b:
        b.http.headers["accept-language"] = "de, x-test;q=0.5"
        pseudo = await b.get("/authorize?" + urlencode(PARAMS))
        b.http.headers["accept-language"] = "de"
        default = await b.get("/authorize?" + urlencode(PARAMS))
    assert "⟦Sign in⟧" in pseudo.html
    assert ">Sign in<" in default.html


async def test_theme_stylesheet_logo_and_product_name() -> None:
    server = await ui_server(
        theme={"--fracm-color-primary": "#123456"},
        extra_stylesheet="https://cdn.example.org/brand.css",
        logo_url="https://cdn.example.org/logo.svg",
        product_name="Acme Health",
    )
    async with browser(server) as b:
        theme = await b.http.get("/authorize/static/theme.css")
        page = await b.get("/authorize?" + urlencode(PARAMS))
    assert theme.text == ":root {\n  --fracm-color-primary: #123456;\n}\n"
    assert 'href="https://cdn.example.org/brand.css"' in page.html
    assert 'src="https://cdn.example.org/logo.svg" alt="Acme Health"' in page.html
    assert (
        "style-src 'self' https://cdn.example.org"
        in page.response.headers["content-security-policy"]
    )
