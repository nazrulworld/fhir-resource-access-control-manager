"""Recognising this server's tokens and deciding whether they are active (research R7).

Introspection (RFC 7662), revocation (RFC 7009) and the later resource-server guard all need
the same answer to "is this one of our tokens, and is it still good?". :class:`TokenInspector`
gives it without HTTP:

- **Access tokens** are RFC 9068 JWTs (``typ: at+jwt``). They are recognised only if the
  signature verifies with a key this server currently publishes, ``iss`` is this server, and a
  record with the token's ``jti`` exists. ID tokens (``typ: JWT``) are therefore never found.
- **Refresh tokens** are opaque values found by their SHA-256 digest.

The two shapes cannot overlap: a compact JWS has exactly two dots, while refresh tokens are
URL-safe base64 without dots. The shape therefore decides the type, and ``token_type_hint`` is
accepted but never needed (RFC 7009 §2.1, RFC 7662 §2.1: "only a hint").
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Final, Literal, TypeAlias, cast

from joserfc import jws, jwt
from joserfc.errors import JoseError
from joserfc.jwk import KeySet

from fracm.clients.secrets import token_digest
from fracm.config import ConfigurationError
from fracm.storage.ports import SystemClock

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from datetime import datetime

    from pydantic import JsonValue

    from fracm.config import AuthorizationServerSettings
    from fracm.keys import KeyProvider, PublicJwk
    from fracm.storage.ports import Clock, SessionProvider
    from fracm.storage.records import AccessTokenRecord, RefreshFamily, RefreshTokenRecord

__all__ = [
    "InspectedAccessToken",
    "InspectedRefreshToken",
    "InspectedToken",
    "TokenInspector",
    "TokenTypeHint",
]

TokenTypeHint: TypeAlias = Literal["access_token", "refresh_token"]
"""The ``token_type_hint`` values of RFC 7009 §2.1 and RFC 7662 §2.1."""

MAX_TOKEN_LENGTH: Final = 8192
"""Longer values cannot be tokens issued by this server; they are reported as unknown."""

_ACCESS_TOKEN_TYPE: Final = "at+jwt"
_ALGORITHMS: Final = ["RS256"]


@dataclass(frozen=True, slots=True)
class InspectedAccessToken:
    """One of this server's access tokens: verified claims and its stored record.

    Attributes:
        record: The stored metadata (scopes, audience, launch context, revocation time).
        claims: The verified JWT claims.
        client_active: Whether the token's client still exists and is active.
    """

    record: AccessTokenRecord
    claims: Mapping[str, JsonValue] = field(repr=False)
    client_active: bool

    def is_active(self, now: datetime) -> bool:
        """Return whether the token may still be used (FR-010)."""
        return (
            self.client_active and self.record.revoked_at is None and self.record.expires_at > now
        )


@dataclass(frozen=True, slots=True)
class InspectedRefreshToken:
    """One of this server's refresh tokens with its family (grant).

    Attributes:
        token: The stored token record (digest, idle expiry, rotation time).
        family: The grant the token belongs to.
        client_active: Whether the grant's client still exists and is active.
    """

    token: RefreshTokenRecord
    family: RefreshFamily
    client_active: bool

    def expires_at(self) -> datetime:
        """Return when this token stops working: its idle expiry or the grant's end."""
        return min(self.token.idle_expires_at, self.family.absolute_expires_at)

    def is_active(self, now: datetime) -> bool:
        """Return whether the token may still be exchanged (FR-011).

        A rotated token is no longer usable, even though its family may be.
        """
        return (
            self.client_active
            and self.token.rotated_at is None
            and self.family.revoked_at is None
            and self.expires_at() > now
        )


InspectedToken: TypeAlias = InspectedAccessToken | InspectedRefreshToken
"""What :meth:`TokenInspector.inspect` can find."""


def _header(token: str) -> dict[str, object] | None:
    try:
        compact = jws.extract_compact(token.encode("ascii"))
    except (JoseError, ValueError, UnicodeError):
        return None
    return dict(compact.headers())


class TokenInspector:
    """Finds this server's tokens and reports what they are (framework-free).

    Args:
        settings: The server settings; ``issuer`` is required.
        keys: The key provider whose published keys verify access tokens.
        sessions: The storage holding token records.
        clock: The time source.

    Raises:
        ConfigurationError: If ``settings.issuer`` is unset.
    """

    def __init__(
        self,
        *,
        settings: AuthorizationServerSettings,
        keys: KeyProvider,
        sessions: SessionProvider,
        clock: Clock | None = None,
    ) -> None:
        if settings.issuer is None:
            msg = "TokenInspector requires AuthorizationServerSettings.issuer"
            raise ConfigurationError((msg,))
        self._issuer = settings.issuer
        self._keys = keys
        self._sessions = sessions
        self.clock: Clock = clock or SystemClock()
        self._key_set: tuple[tuple[str, ...], KeySet] | None = None

    async def inspect(self, token: str, *, hint: str | None = None) -> InspectedToken | None:
        """Return the token's description, or None if it is not one of this server's tokens.

        The result is returned whether or not the token is still active; call ``is_active``.

        Args:
            token: The presented token string.
            hint: ``token_type_hint``. Accepted for interface compatibility; the token's shape
                already decides its type (see the module docstring).
        """
        del hint
        if not token or len(token) > MAX_TOKEN_LENGTH:
            return None
        if token.count(".") == 2:
            return await self._access(token)
        return await self._refresh(token)

    async def _verification_keys(self) -> tuple[frozenset[str], KeySet]:
        published: Sequence[PublicJwk] = await self._keys.public_keys()
        kids = tuple(str(k.get("kid")) for k in published)
        if self._key_set is None or self._key_set[0] != kids:
            data = {"keys": [dict(k) for k in published]}
            self._key_set = (kids, KeySet.import_key_set(cast("dict[str, object]", data)))  # type: ignore[arg-type]
        return frozenset(kids), self._key_set[1]

    async def _access(self, token: str) -> InspectedAccessToken | None:
        header = _header(token)
        if header is None or str(header.get("typ", "")).lower() != _ACCESS_TOKEN_TYPE:
            return None
        kids, key_set = await self._verification_keys()
        if header.get("kid") not in kids:
            return None
        try:
            claims = cast("dict[str, JsonValue]", jwt.decode(token, key_set, _ALGORITHMS).claims)
        except (JoseError, ValueError, json.JSONDecodeError):
            return None
        jti = claims.get("jti")
        if claims.get("iss") != self._issuer or not isinstance(jti, str):
            return None
        async with self._sessions() as uow:
            found = await uow.access_tokens.inspect(jti)
        if found is None:
            return None
        record, client_active = found
        return InspectedAccessToken(record, claims, client_active)

    async def _refresh(self, token: str) -> InspectedRefreshToken | None:
        async with self._sessions() as uow:
            found = await uow.refresh_tokens.inspect(token_digest(token))
        if found is None:
            return None
        record, family, client_active = found
        return InspectedRefreshToken(record, family, client_active)
