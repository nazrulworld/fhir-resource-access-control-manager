"""Helpers to mint software statements in tests."""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

from joserfc import jwt

from fracm.config import TrustedIssuer
from tests.support.keys import public_jwks, rsa_key

if TYPE_CHECKING:
    from joserfc.jwk import ECKey, RSAKey

ISSUER: Final = "https://statements.example.org"


def issuer_key() -> RSAKey:
    return rsa_key("issuer-1")


def trusted_issuer(**overrides: object) -> TrustedIssuer:
    data: dict[str, object] = {"iss": ISSUER, "jwks": public_jwks(issuer_key())}
    data.update(overrides)
    return TrustedIssuer.model_validate(data)


def statement(
    claims: dict[str, object], *, key: RSAKey | ECKey | None = None, alg: str = "RS384"
) -> str:
    key = key or issuer_key()
    header = {"alg": alg, "kid": key.kid}
    return jwt.encode(header, {"iss": ISSUER, **claims}, key, algorithms=[alg])
