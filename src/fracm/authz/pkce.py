"""PKCE with S256 only (RFC 7636; app-launch.html#considerations-for-pkce-support)."""

from __future__ import annotations

import base64
import hashlib
import hmac
import re
from typing import Final

__all__ = ["S256", "is_valid_challenge", "is_valid_verifier", "s256", "verify_pkce"]

S256: Final = "S256"
_VERIFIER: Final = re.compile(r"[A-Za-z0-9\-._~]{43,128}")
_CHALLENGE: Final = re.compile(r"[A-Za-z0-9\-_]{43}")


def is_valid_verifier(verifier: str) -> bool:
    """Return whether ``verifier`` has 43 to 128 unreserved characters (RFC 7636 §4.1)."""
    return _VERIFIER.fullmatch(verifier) is not None


def is_valid_challenge(challenge: str) -> bool:
    """Return whether ``challenge`` is 43 base64url characters without padding."""
    return _CHALLENGE.fullmatch(challenge) is not None


def s256(verifier: str) -> str:
    """Return ``BASE64URL(SHA256(ASCII(verifier)))`` (RFC 7636 §4.2)."""
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def verify_pkce(verifier: str, challenge: str, method: str = S256) -> bool:
    """Check a verifier against the stored challenge in constant time (RFC 7636 §4.6).

    Only ``S256`` is accepted; ``plain`` and unknown methods always fail.
    """
    if method != S256 or not is_valid_verifier(verifier):
        return False
    return hmac.compare_digest(s256(verifier), challenge)
