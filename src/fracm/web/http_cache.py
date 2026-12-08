"""Conditional-request and CORS helpers for public, cacheable documents.

Shared by the SMART discovery document and the user-access Brand Bundles (feature 008).

Example:
    >>> etag = weak_etag(b"{}")
    >>> etag.startswith('W/"') and len(etag) == 26
    True
    >>> etag_matches(etag.removeprefix("W/"), etag)
    True
"""

from __future__ import annotations

import base64
import hashlib
from typing import Final

__all__ = ["CORS_PUBLIC_HEADERS", "etag_matches", "weak_etag"]

CORS_PUBLIC_HEADERS: Final = {
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Expose-Headers": "ETag",
}
"""CORS headers of a public document: any origin may read it and see its ``ETag``.

``Access-Control-Allow-Credentials`` is deliberately absent.
"""


def etag_matches(header: str | None, etag: str) -> bool:
    """Return True if an ``If-None-Match`` header matches ``etag``.

    The comparison is weak (RFC 9110 §8.8.3.2): ``W/`` prefixes are ignored on both sides, a
    list of tags is accepted, and ``*`` matches anything.
    """
    if header is None:
        return False
    candidates = {item.strip().removeprefix("W/") for item in header.split(",")}
    return "*" in candidates or etag.removeprefix("W/") in candidates


def weak_etag(body: bytes) -> str:
    """Return ``W/"<first 22 chars of base64url(sha256(body))>"`` (feature 008 research R7)."""
    digest = base64.urlsafe_b64encode(hashlib.sha256(body).digest()).decode()
    return f'W/"{digest[:22]}"'
