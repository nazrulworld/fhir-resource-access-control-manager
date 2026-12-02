"""Key-generation helpers for tests (cached, because RSA generation is slow)."""

from __future__ import annotations

from functools import cache
from typing import TYPE_CHECKING, cast

from joserfc.jwk import ECKey, RSAKey

if TYPE_CHECKING:
    from pydantic import JsonValue


@cache
def rsa_key(kid: str = "rsa-1", bits: int = 2048) -> RSAKey:
    """Return a private RSA key with ``kid``."""
    return RSAKey.generate_key(bits, parameters={"kid": kid}, private=True)


@cache
def ec_key(kid: str = "ec-1", curve: str = "P-384") -> ECKey:
    """Return a private EC key with ``kid``."""
    return ECKey.generate_key(curve, parameters={"kid": kid}, private=True)


def public_jwk(key: RSAKey | ECKey) -> dict[str, JsonValue]:
    """Return the public JWK of ``key`` as a plain dict."""
    return cast("dict[str, JsonValue]", dict(key.as_dict(private=False)))


def public_jwks(*keys: RSAKey | ECKey) -> dict[str, JsonValue]:
    """Return a public JWK Set for ``keys``."""
    return {"keys": [public_jwk(k) for k in keys]}
