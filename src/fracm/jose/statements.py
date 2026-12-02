"""Verification of software statements (RFC 7591 §2.3)."""

from __future__ import annotations

import base64
import binascii
import json
from typing import TYPE_CHECKING, Protocol, cast

from joserfc import jwt
from joserfc.errors import JoseError
from joserfc.jwk import KeySet

from fracm.errors import FracmError

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from pydantic import JsonValue

    from fracm.config import TrustedIssuer

__all__ = [
    "REGISTERED_CLAIMS",
    "KeySetProvider",
    "SoftwareStatementError",
    "verify_software_statement",
]

REGISTERED_CLAIMS = frozenset({"iss", "sub", "aud", "exp", "nbf", "iat", "jti"})
"""JWT claims that describe the statement itself, not the client's metadata."""


class KeySetProvider(Protocol):
    """Fetches a JWK Set by URL (implemented by :class:`fracm.jose.JwksFetcher`)."""

    async def get(self, url: str, *, refresh_for_kid: str | None = None) -> KeySet:
        """Return the key set at ``url``."""
        ...


class SoftwareStatementError(FracmError):
    """A software statement was rejected.

    Attributes:
        code: ``invalid_software_statement`` or ``unapproved_software_statement``.
    """

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message


def _invalid(message: str) -> SoftwareStatementError:
    return SoftwareStatementError("invalid_software_statement", message)


def _unverified_issuer(token: str) -> str:
    parts = token.split(".")
    if len(parts) != 3:
        raise _invalid("not a compact JWS")
    try:
        payload = json.loads(base64.urlsafe_b64decode(parts[1] + "=" * (-len(parts[1]) % 4)))
    except (binascii.Error, ValueError) as exc:
        raise _invalid("the payload is not JSON") from exc
    claims = cast("dict[str, object]", payload) if isinstance(payload, dict) else {}
    iss = claims.get("iss")
    if not isinstance(iss, str):
        raise _invalid("the statement has no iss claim")
    return iss


async def verify_software_statement(
    token: str,
    issuers: Sequence[TrustedIssuer],
    *,
    keys: KeySetProvider | None,
    now: int,
    skew: int = 60,
) -> dict[str, JsonValue]:
    """Verify a software statement and return its claims.

    The issuer is looked up by the statement's ``iss``. The signature must verify with one of
    the issuer's keys and one of its configured algorithms (``none`` is never accepted).
    ``exp``, ``nbf`` and ``iat`` are checked with ``skew`` seconds of tolerance.

    Args:
        token: The compact JWS.
        issuers: The trusted issuers from the registration settings.
        keys: Fetches the key set of issuers configured with ``jwks_uri``.
        now: The current time in seconds since the epoch.
        skew: Clock skew tolerance in seconds.

    Raises:
        SoftwareStatementError: ``unapproved_software_statement`` for an unknown issuer,
            ``invalid_software_statement`` for anything else.
    """
    iss = _unverified_issuer(token)
    issuer = next((i for i in issuers if i.iss == iss), None)
    if issuer is None:
        raise SoftwareStatementError("unapproved_software_statement", "the issuer is not trusted")
    if issuer.jwks is not None:
        keyset = KeySet.import_key_set(cast("Mapping[str, object]", issuer.jwks))  # type: ignore[arg-type]
    elif keys is not None and issuer.jwks_uri is not None:
        keyset = await keys.get(issuer.jwks_uri)
    else:
        raise _invalid("the issuer's keys are not available")
    try:
        decoded = jwt.decode(token, keyset, algorithms=list(issuer.algorithms))
        jwt.JWTClaimsRegistry(now=now, leeway=skew).validate(decoded.claims)
    except (JoseError, ValueError) as exc:
        raise _invalid(type(exc).__name__) from exc
    return cast("dict[str, JsonValue]", decoded.claims)
