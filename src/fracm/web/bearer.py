"""Bearer token extraction shared by the routers (RFC 6750 §2.1)."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from starlette.requests import Request

__all__ = ["bearer_token"]


def bearer_token(request: Request) -> str | None:
    """Return the bearer token of the ``Authorization`` header, or None (RFC 6750 §2.1 only)."""
    scheme, _, value = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not value.strip():
        return None
    return value.strip()
