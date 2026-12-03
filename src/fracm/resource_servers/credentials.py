"""Resource-server identifiers, credentials and the ``Authorization`` header (research R9).

A credential is ``frs_`` followed by 256 random bits (43 URL-safe characters). Only its
SHA-256 digest is stored. A slow password hash would add nothing for a value with 256 bits of
entropy but would cost tens of milliseconds per introspection (SC-003); the same reasoning
applies to registration access tokens.
"""

from __future__ import annotations

import base64
import binascii
import secrets
from typing import Final
from urllib.parse import unquote_plus

__all__ = [
    "CREDENTIAL_PREFIX",
    "ID_PREFIX",
    "PresentedCredential",
    "generate_credential",
    "generate_resource_server_id",
    "parse_authorization",
]

CREDENTIAL_PREFIX: Final = "frs_"
"""Lets secret scanners recognise leaked credentials."""

ID_PREFIX: Final = "rs_"

PresentedCredential = tuple[str | None, str]
"""The resource-server id (from HTTP Basic only) and the credential."""


def generate_credential() -> str:
    """Return a new credential with 256 bits of entropy."""
    return CREDENTIAL_PREFIX + secrets.token_urlsafe(32)


def generate_resource_server_id() -> str:
    """Return a new identifier with 128 bits of entropy."""
    return ID_PREFIX + secrets.token_urlsafe(16)


def parse_authorization(header: str | None) -> PresentedCredential | None:
    """Read ``Basic base64(id:credential)`` or ``Bearer credential`` (RFC 7662 §2.1).

    Basic credentials are form-encoded before base64, as for clients (RFC 6749 §2.3.1).

    Returns:
        None when the header is missing, uses another scheme, or is malformed.
    """
    if not header:
        return None
    scheme, _, value = header.partition(" ")
    value = value.strip()
    if not value:
        return None
    if scheme.lower() == "bearer":
        return None, value
    if scheme.lower() != "basic":
        return None
    try:
        decoded = base64.b64decode(value, validate=True).decode("utf-8")
    except (binascii.Error, UnicodeDecodeError):
        return None
    rs_id, sep, credential = decoded.partition(":")
    if not sep or not rs_id or not credential:
        return None
    return unquote_plus(rs_id), unquote_plus(credential)
