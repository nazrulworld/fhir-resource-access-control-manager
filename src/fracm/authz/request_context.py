"""A framework-free snapshot of the browser request (so services never import Starlette)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping

__all__ = ["RequestContext"]


def _empty() -> Mapping[str, str]:
    return {}


@dataclass(frozen=True, slots=True)
class RequestContext:
    """What the authorization service may know about the current browser request.

    Attributes:
        base_url: The externally visible base URL of the server (scheme and host).
        cookies: Request cookies.
        headers: Request headers with lower-case names.
        remote_addr: The client address, if known.
        form: Submitted form fields (POST steps), already decoded.
    """

    base_url: str
    cookies: Mapping[str, str] = field(default_factory=_empty)
    headers: Mapping[str, str] = field(default_factory=_empty)
    remote_addr: str | None = None
    form: Mapping[str, str] = field(default_factory=_empty)

    def __post_init__(self) -> None:
        object.__setattr__(self, "headers", {k.lower(): v for k, v in self.headers.items()})

    def header(self, name: str) -> str | None:
        """Return a header value by case-insensitive name."""
        return self.headers.get(name.lower())

    def cookie(self, name: str) -> str | None:
        """Return a cookie value."""
        return self.cookies.get(name)

    @property
    def accept_language(self) -> str | None:
        """Return the ``Accept-Language`` header."""
        return self.header("accept-language")
