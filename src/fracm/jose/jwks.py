"""Validation of client public JWK Sets and JWK Set URLs.

These are the SMART App Launch v2.2.0 rules from client-confidential-asymmetric.html, "Registering
a client (communicating public keys)":

- keys are conveyed as a JWK Set of bare public keys;
- ``kty`` and a unique ``kid`` are required;
- RS384 and/or ES384 must be usable.
"""

from __future__ import annotations

import base64
import binascii
import ipaddress
from collections.abc import Collection, Mapping
from typing import Final, cast
from urllib.parse import urlsplit

from joserfc.errors import JoseError
from joserfc.jwk import ECKey, KeySet, RSAKey, import_key

from fracm.errors import FracmError

__all__ = [
    "JwksValidationError",
    "check_jwks_uri",
    "key_fits_algorithm",
    "validate_public_jwks",
]

PRIVATE_MEMBERS: Final = frozenset({"d", "p", "q", "dp", "dq", "qi", "k", "oth"})
"""JWK members that only appear in private or symmetric keys."""

MIN_RSA_BITS: Final = 2048
ALLOWED_CURVES: Final = frozenset({"P-256", "P-384", "P-521"})
_CURVE_FOR_ALG: Final = {"ES256": "P-256", "ES384": "P-384", "ES512": "P-521"}


class JwksValidationError(FracmError, ValueError):
    """A JWK Set or JWK Set URL was rejected.

    Attributes:
        code: A value from :class:`fracm.clients.ClientValidationCode`, for example
            ``private-key-material``.
        message: A human-readable explanation. It never contains key material.
    """

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message


def key_fits_algorithm(key: RSAKey | ECKey, alg: str) -> bool:
    """Return whether ``key`` can verify signatures made with ``alg``."""
    if alg.startswith(("RS", "PS")):
        return isinstance(key, RSAKey)
    curve = _CURVE_FOR_ALG.get(alg)
    return isinstance(key, ECKey) and curve is not None and key.curve_name == curve


def _check_member_shape(index: int, raw: object) -> Mapping[str, object]:
    if not isinstance(raw, Mapping):
        raise JwksValidationError("invalid-jwks", f"keys[{index}] is not an object")
    members = cast("Mapping[str, object]", raw)
    if PRIVATE_MEMBERS & set(members):
        raise JwksValidationError(
            "private-key-material", f"keys[{index}] contains private or symmetric key material"
        )
    kty = members.get("kty")
    if kty not in {"RSA", "EC"}:
        raise JwksValidationError(
            "unsupported-key-type", f"keys[{index}] has kty {kty!r}; only RSA and EC are allowed"
        )
    kid = members.get("kid")
    if not isinstance(kid, str) or not kid:
        raise JwksValidationError("missing-kid", f"keys[{index}] has no kid")
    if kty == "RSA":
        bits = _rsa_modulus_bits(index, members.get("n"))
        if bits < MIN_RSA_BITS:
            raise JwksValidationError(
                "weak-key", f"keys[{index}] RSA modulus is {bits} bits; at least 2048 required"
            )
    return members


def _rsa_modulus_bits(index: int, n: object) -> int:
    """Return the bit length of a base64url-encoded RSA modulus.

    The size is checked before import, so that joserfc never sees a weak key.
    """
    if not isinstance(n, str) or not n:
        raise JwksValidationError("invalid-jwks", f"keys[{index}] has no RSA modulus")
    try:
        raw = base64.urlsafe_b64decode(n + "=" * (-len(n) % 4))
    except (binascii.Error, ValueError) as exc:
        raise JwksValidationError("invalid-jwks", f"keys[{index}] has a malformed modulus") from exc
    return int.from_bytes(raw, "big").bit_length()


def _import_public(index: int, members: Mapping[str, object]) -> RSAKey | ECKey:
    try:
        key = import_key(cast("dict[str, str | list[str]]", dict(members)))
    except (JoseError, ValueError, TypeError) as exc:
        raise JwksValidationError("invalid-jwks", f"keys[{index}] is not a valid JWK") from exc
    if isinstance(key, RSAKey):
        return key
    if not isinstance(key, ECKey):  # pragma: no cover - kty was checked above
        raise JwksValidationError("unsupported-key-type", f"keys[{index}] is not RSA or EC")
    if key.curve_name not in ALLOWED_CURVES:
        raise JwksValidationError(
            "unsupported-key-type", f"keys[{index}] uses unsupported curve {key.curve_name!r}"
        )
    return key


def validate_public_jwks(jwks: object, *, allowed_algs: Collection[str]) -> KeySet:
    """Validate a client's public JWK Set and return it as a joserfc :class:`KeySet`.

    Args:
        jwks: The decoded JSON JWK Set (``{"keys": [...]}``).
        allowed_algs: The signing algorithms the server accepts. At least one key must be
            usable with one of them.

    Returns:
        The parsed public keys.

    Raises:
        JwksValidationError: With codes ``invalid-jwks``, ``private-key-material``,
            ``unsupported-key-type``, ``weak-key``, ``missing-kid``, ``duplicate-kid`` or
            ``no-usable-key``.
    """
    if not isinstance(jwks, Mapping):
        raise JwksValidationError("invalid-jwks", "a JWK Set must be a JSON object")
    raw_keys: object = cast("Mapping[str, object]", jwks).get("keys")
    if not isinstance(raw_keys, list) or not raw_keys:
        raise JwksValidationError("invalid-jwks", "a JWK Set needs a non-empty 'keys' array")

    keys: list[RSAKey | ECKey] = []
    seen: set[str] = set()
    for index, raw in enumerate(cast("list[object]", raw_keys)):
        members = _check_member_shape(index, raw)
        kid = str(members["kid"])
        if kid in seen:
            raise JwksValidationError("duplicate-kid", f"kid {kid!r} appears more than once")
        seen.add(kid)
        keys.append(_import_public(index, members))

    if not any(key_fits_algorithm(k, alg) for k in keys for alg in allowed_algs):
        raise JwksValidationError(
            "no-usable-key",
            f"no key can verify any allowed algorithm ({', '.join(sorted(allowed_algs))})",
        )
    return KeySet(list(keys))


def check_jwks_uri(url: str, *, allow_private_networks: bool = False) -> None:
    """Statically check a client's JWK Set URL.

    The URL must be ``https``, unless ``allow_private_networks`` is set and it is a loopback
    ``http`` URL. A host that is an IP literal must be a public address, unless
    ``allow_private_networks`` is set. Hostnames are checked again at fetch time
    (:mod:`fracm.jose.network`), where DNS is resolved.

    Raises:
        JwksValidationError: With code ``unsafe-jwks-uri``.
    """
    parts = urlsplit(url)
    host = parts.hostname or ""
    if not host:
        raise JwksValidationError("unsafe-jwks-uri", "jwks_uri must be an absolute URL")
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        address = None
    non_public = (address is not None and not address.is_global) or host == "localhost"
    if non_public and not allow_private_networks:
        raise JwksValidationError("unsafe-jwks-uri", "jwks_uri points to a non-public address")
    if parts.scheme == "https":
        return
    if parts.scheme == "http" and allow_private_networks and non_public:
        return
    raise JwksValidationError("unsafe-jwks-uri", "jwks_uri must use https")
