"""Derive a cache lifetime from HTTP caching headers (FR-029; RFC 9111 §5.2, §5.3)."""

from __future__ import annotations

from email.utils import parsedate_to_datetime
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping
    from datetime import datetime

__all__ = ["lifetime_from_headers"]


def _header(headers: Mapping[str, str], name: str) -> str | None:
    wanted = name.lower()
    return next((v for k, v in headers.items() if k.lower() == wanted), None)


def lifetime_from_headers(
    headers: Mapping[str, str], *, now: datetime, default: int, maximum: int
) -> int:
    """Return how many seconds a response may be reused, clamped to ``[0, maximum]``.

    - ``Cache-Control: no-store`` or ``no-cache`` means 0 (do not reuse).
    - Otherwise ``max-age`` is used, then ``Expires``. Without either, ``default`` applies.
    - Malformed values fall back to ``default``.

    Header names and directives are matched case-insensitively.
    """
    lifetime = default
    cache_control = _header(headers, "cache-control")
    directives: dict[str, str | None] = {}
    if cache_control:
        for part in cache_control.split(","):
            name, sep, value = part.strip().partition("=")
            directives[name.strip().lower()] = value.strip().strip('"') if sep else None
    expires = _header(headers, "expires")
    if "no-store" in directives or "no-cache" in directives:
        lifetime = 0
    elif "max-age" in directives:
        raw = directives["max-age"] or ""
        lifetime = int(raw) if raw.isdigit() else default
    elif expires is not None:
        try:
            lifetime = int((parsedate_to_datetime(expires) - now).total_seconds())
        except (TypeError, ValueError):
            lifetime = default
    return max(0, min(lifetime, maximum))
