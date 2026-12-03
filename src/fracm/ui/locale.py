"""Locale negotiation: ``ui_locales``, then ``Accept-Language``, then the default (R12)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from babel.core import negotiate_locale as _negotiate

if TYPE_CHECKING:
    from fracm.config import UiSettings

__all__ = ["negotiate_locale", "parse_accept_language"]

_MAX_TAGS = 20


def parse_accept_language(header: str | None) -> list[str]:
    """Return the language tags of an ``Accept-Language`` header, best first (RFC 9110 §12.5.4)."""
    if not header:
        return []
    weighted: list[tuple[float, int, str]] = []
    for index, part in enumerate(header.split(",")[:_MAX_TAGS]):
        tag, _, params = part.strip().partition(";")
        quality = 1.0
        params = params.strip()
        if params.startswith("q="):
            try:
                quality = float(params[2:])
            except ValueError:
                quality = 0.0
        if tag and tag != "*" and quality > 0:
            weighted.append((-quality, index, tag.strip()))
    return [tag for _, _, tag in sorted(weighted)]


def negotiate_locale(
    settings: UiSettings, *, ui_locales: str | None = None, accept_language: str | None = None
) -> str:
    """Choose a configured locale for the user."""
    available = [loc.replace("_", "-") for loc in settings.locales]
    for preferred in (
        (ui_locales or "").split()[:_MAX_TAGS],
        parse_accept_language(accept_language),
    ):
        if preferred:
            chosen = _negotiate(preferred, available, sep="-", aliases={})
            if chosen is not None:
                return settings.locales[available.index(chosen)]
    return settings.default_locale
