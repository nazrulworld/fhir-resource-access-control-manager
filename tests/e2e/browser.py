"""A minimal browser for end-to-end tests: redirects, cookies and HTML forms over ASGI."""

from __future__ import annotations

from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import TYPE_CHECKING
from urllib.parse import urlencode, urljoin

import httpx

if TYPE_CHECKING:
    from collections.abc import Mapping

    from fastapi import FastAPI

MAX_HOPS = 10


@dataclass
class Form:
    """A parsed ``<form>``."""

    action: str
    method: str
    fields: dict[str, list[str]] = field(default_factory=dict[str, list[str]])
    buttons: list[tuple[str, str]] = field(default_factory=list[tuple[str, str]])
    choices: dict[str, list[str]] = field(default_factory=dict[str, list[str]])
    """Radio and checkbox values by name (all of them, checked or not)."""


class _FormParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.forms: list[Form] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = {k: v or "" for k, v in attrs}
        if tag == "form":
            self.forms.append(Form(a.get("action", ""), a.get("method", "get").lower()))
        elif not self.forms:
            return
        elif tag == "input":
            form, name, kind = self.forms[-1], a.get("name"), a.get("type", "text")
            if not name:
                return
            if kind in {"radio", "checkbox"}:
                form.choices.setdefault(name, []).append(a.get("value", "on"))
                if "checked" in a:
                    form.fields.setdefault(name, []).append(a.get("value", "on"))
            else:
                form.fields.setdefault(name, []).append(a.get("value", ""))
        elif tag == "button" and a.get("name"):
            self.forms[-1].buttons.append((a["name"], a.get("value", "")))


@dataclass
class Page:
    """A loaded page or the final redirect to the client."""

    response: httpx.Response
    url: str

    @property
    def html(self) -> str:
        return self.response.text

    @property
    def forms(self) -> list[Form]:
        parser = _FormParser()
        parser.feed(self.html)
        return parser.forms


class Browser:
    """Follows same-origin redirects and stops at any URL starting with ``stop_at``."""

    def __init__(self, app: FastAPI, *, base_url: str, stop_at: str) -> None:
        self.base_url = base_url
        self.stop_at = stop_at
        self.http = httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url=base_url, follow_redirects=False
        )
        self.hops: list[httpx.Response] = []

    async def __aenter__(self) -> Browser:
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.http.aclose()

    async def _follow(self, response: httpx.Response) -> Page:
        url = str(response.request.url)
        for _ in range(MAX_HOPS):
            self.hops.append(response)
            location = response.headers.get("location")
            if response.status_code not in {302, 303} or location is None:
                return Page(response, url)
            url = urljoin(url, location)
            if url.startswith(self.stop_at):
                return Page(response, url)
            response = await self.http.get(url)
        msg = "too many redirects"
        raise AssertionError(msg)

    async def get(self, url: str) -> Page:
        return await self._follow(await self.http.get(url))

    async def post(self, url: str, data: Mapping[str, str] | list[tuple[str, str]]) -> Page:
        pairs = list(data.items()) if not isinstance(data, list) else data
        response = await self.http.post(
            url,
            content=urlencode(pairs).encode(),
            headers={"content-type": "application/x-www-form-urlencoded"},
        )
        return await self._follow(response)

    async def submit(
        self,
        page: Page,
        values: Mapping[str, str | list[str]] | None = None,
        *,
        form: int = -1,
        button: tuple[str, str] | None = None,
    ) -> Page:
        """Fill and submit a form; ``values`` override the form's own values."""
        chosen = page.forms[form]
        data: dict[str, list[str]] = {k: list(v) for k, v in chosen.fields.items()}
        for name, value in (values or {}).items():
            data[name] = [value] if isinstance(value, str) else list(value)
        pairs = [(k, v) for k, vs in data.items() for v in vs]
        if button is not None:
            pairs.append(button)
        target = urljoin(page.url, chosen.action)
        if chosen.method == "get":
            query = urlencode(pairs)
            return await self._follow(await self.http.get(f"{target}?{query}"))
        return await self.post(target, pairs)
