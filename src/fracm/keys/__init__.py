"""Signing keys: the :class:`KeyProvider` extension point and two implementations.

- :class:`DatabaseKeyProvider` generates RSA-3072 keys, stores them encrypted with AES-256-GCM,
  rotates them with pre-publishing, and fails closed.
- :class:`StaticKeyProvider` signs with one key the integrator supplies.
"""

from fracm.keys.crypto import jwk_thumbprint, unwrap_private_key, wrap_private_key
from fracm.keys.database import DatabaseKeyProvider
from fracm.keys.errors import KeyProviderError
from fracm.keys.provider import KeyProvider, PublicJwk, SigningKey
from fracm.keys.static import StaticKeyProvider

__all__ = [
    "DatabaseKeyProvider",
    "KeyProvider",
    "KeyProviderError",
    "PublicJwk",
    "SigningKey",
    "StaticKeyProvider",
    "jwk_thumbprint",
    "unwrap_private_key",
    "wrap_private_key",
]
