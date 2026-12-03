"""Per-transaction CSRF tokens (research R6)."""

from __future__ import annotations

import base64
import hashlib
import hmac

__all__ = ["csrf_token", "verify_csrf"]


def csrf_token(secret: bytes, tx_id: str, form: str) -> str:
    """Return ``HMAC-SHA256(secret, tx_id || form)`` as base64url."""
    mac = hmac.new(secret, f"{tx_id}\x00{form}".encode(), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(mac).rstrip(b"=").decode()


def verify_csrf(secret: bytes, tx_id: str, form: str, token: str | None) -> bool:
    """Check a submitted token in constant time."""
    if not token:
        return False
    return hmac.compare_digest(csrf_token(secret, tx_id, form), token)
