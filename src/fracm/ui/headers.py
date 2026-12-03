"""Security headers for every UI response (research R6)."""

from __future__ import annotations

from typing import TYPE_CHECKING
from urllib.parse import urlsplit

if TYPE_CHECKING:
    from collections.abc import Iterable

__all__ = ["origin_of", "security_headers"]


def origin_of(url: str) -> str:
    """Return ``scheme://host[:port]`` of a URL."""
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}"


def security_headers(
    *, form_targets: Iterable[str] = (), extra_style_origins: Iterable[str] = ()
) -> dict[str, str]:
    """Return the headers of a UI page.

    Args:
        form_targets: URLs (usually the client's redirect URIs) that forms may post or redirect
            to; their origins are added to ``form-action``.
        extra_style_origins: Origins of integrator stylesheets.
    """
    form_action = " ".join(["'self'", *sorted({origin_of(u) for u in form_targets})])
    style_src = " ".join(["'self'", *sorted(set(extra_style_origins))])
    csp = "; ".join(
        [
            "default-src 'none'",
            f"style-src {style_src}",
            "img-src 'self' data: https:",
            f"form-action {form_action}",
            "frame-ancestors 'none'",
            "base-uri 'none'",
        ]
    )
    return {
        "Content-Security-Policy": csp,
        "X-Frame-Options": "DENY",
        "Referrer-Policy": "no-referrer",
        "Cache-Control": "no-store",
        "Pragma": "no-cache",
        "X-Content-Type-Options": "nosniff",
    }
