"""Encryption of private keys at rest and JWK thumbprints (research R4)."""

from __future__ import annotations

import base64
import hashlib
import json
import secrets
from typing import TYPE_CHECKING, Final

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from fracm.keys.errors import KeyProviderError

if TYPE_CHECKING:
    from collections.abc import Mapping

    from pydantic import JsonValue

__all__ = ["jwk_thumbprint", "unwrap_private_key", "wrap_private_key"]

NONCE_BYTES: Final = 12
_THUMBPRINT_MEMBERS: Final = {
    "RSA": ("e", "kty", "n"),
    "EC": ("crv", "kty", "x", "y"),
    "OKP": ("crv", "kty", "x"),
}


def _aad(kid: str, master_key_id: str) -> bytes:
    return f"{kid}\x00{master_key_id}".encode()


def wrap_private_key(
    der: bytes, *, master_key: bytes, kid: str, master_key_id: str
) -> tuple[bytes, bytes]:
    """Encrypt a PKCS#8 DER private key with AES-256-GCM.

    The associated data binds the ciphertext to ``kid`` and ``master_key_id``, so a ciphertext
    copied to another row does not decrypt.

    Returns:
        ``(nonce, ciphertext_and_tag)``. The nonce is 96 random bits.
    """
    nonce = secrets.token_bytes(NONCE_BYTES)
    return nonce, AESGCM(master_key).encrypt(nonce, der, _aad(kid, master_key_id))


def unwrap_private_key(
    ciphertext: bytes, nonce: bytes, *, master_key: bytes, kid: str, master_key_id: str
) -> bytes:
    """Decrypt a key encrypted by :func:`wrap_private_key`.

    Raises:
        KeyProviderError: If the master key, nonce, associated data or ciphertext is wrong.
    """
    try:
        return AESGCM(master_key).decrypt(nonce, ciphertext, _aad(kid, master_key_id))
    except (InvalidTag, ValueError) as exc:
        msg = f"cannot decrypt signing key {kid!r} with master key {master_key_id!r}"
        raise KeyProviderError(msg) from exc


def jwk_thumbprint(jwk: Mapping[str, JsonValue]) -> str:
    """Return the RFC 7638 SHA-256 thumbprint of a public JWK, base64url without padding."""
    members = _THUMBPRINT_MEMBERS.get(str(jwk.get("kty")))
    if members is None:
        msg = f"unsupported key type for a thumbprint: {jwk.get('kty')!r}"
        raise KeyProviderError(msg)
    canonical = json.dumps({m: jwk[m] for m in members}, separators=(",", ":"), sort_keys=True)
    digest = hashlib.sha256(canonical.encode()).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
