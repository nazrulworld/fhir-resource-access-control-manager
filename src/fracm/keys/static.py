"""A key provider for a key the integrator manages (no rotation)."""

from __future__ import annotations

import warnings
from typing import TYPE_CHECKING, Any, Final, cast

from joserfc.errors import JoseError, SecurityWarning
from joserfc.jwk import RSAKey

from fracm.keys.crypto import jwk_thumbprint
from fracm.keys.errors import KeyProviderError
from fracm.keys.provider import PublicJwk, SigningKey

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from pydantic import JsonValue

__all__ = ["StaticKeyProvider"]

MIN_RSA_BITS: Final = 2048


def public_jwk(key: RSAKey, kid: str, alg: str) -> PublicJwk:
    """Return the published form of ``key``."""
    data = cast("dict[str, JsonValue]", dict(key.as_dict(private=False)))
    return {**{k: data[k] for k in ("kty", "n", "e")}, "kid": kid, "use": "sig", "alg": alg}


class StaticKeyProvider:
    """Signs with one RSA key supplied as PEM or as a private JWK.

    Args:
        key: A PEM string or bytes, or a private JWK mapping.
        kid: The key id. Defaults to the JWK's ``kid``, else the RFC 7638 thumbprint.
        alg: The JWS algorithm.

    Raises:
        KeyProviderError: If the key is not a private RSA key of at least 2048 bits.
    """

    def __init__(
        self,
        key: str | bytes | Mapping[str, Any],
        *,
        kid: str | None = None,
        alg: str = "RS256",
    ) -> None:
        try:
            source = key if isinstance(key, str | bytes) else cast("Any", dict(key))
            with warnings.catch_warnings():
                # Small keys are rejected below with a clearer error.
                warnings.simplefilter("ignore", SecurityWarning)
                imported = RSAKey.import_key(source)
        except (JoseError, ValueError, TypeError) as exc:
            msg = "StaticKeyProvider needs a private RSA key (PEM or JWK)"
            raise KeyProviderError(msg) from exc
        if not imported.is_private:
            msg = "StaticKeyProvider needs a private key"
            raise KeyProviderError(msg)
        bits = imported.private_key.key_size  # type: ignore[union-attr]
        if bits < MIN_RSA_BITS:
            msg = f"RSA keys must have at least {MIN_RSA_BITS} bits, got {bits}"
            raise KeyProviderError(msg)
        bare = cast("dict[str, JsonValue]", dict(imported.as_dict(private=False)))
        self._kid = kid or imported.kid or jwk_thumbprint(bare)
        self._key = SigningKey(self._kid, alg, imported)
        self._public = public_jwk(imported, self._kid, alg)

    async def signing_key(self) -> SigningKey:
        """Return the configured key."""
        return self._key

    async def public_keys(self) -> Sequence[PublicJwk]:
        """Return the single public key."""
        return [self._public]
