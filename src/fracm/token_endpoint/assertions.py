"""``private_key_jwt`` client authentication (RFC 7523 §3; client-confidential-asymmetric.html).

The checks run in the order of research R11, and every failure is ``invalid_client``.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Final, cast

from joserfc import jws, jwt
from joserfc.errors import JoseError

from fracm.authz.errors import InvalidClient
from fracm.clients.errors import ClientUnavailable
from fracm.jose.resolver import KeyResolutionError
from fracm.oauth import TokenEndpointAuthMethod
from fracm.storage.ports import SystemClock
from fracm.token_endpoint.client_auth import JWT_BEARER

if TYPE_CHECKING:
    from fracm.clients.model import Client
    from fracm.clients.service import ClientService
    from fracm.config import AuthorizationServerSettings
    from fracm.jose.resolver import ClientKeyResolver
    from fracm.storage.ports import Clock, SessionProvider

__all__ = ["PrivateKeyJwtVerifier"]

FUTURE_SKEW: Final = timedelta(seconds=60)
MAX_JTI: Final = 255


def _reject(description: str) -> InvalidClient:
    return InvalidClient(f"client assertion rejected: {description}")


def _timestamp(claims: dict[str, object], name: str) -> datetime | None:
    value = claims.get(name)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int | float):
        msg = f"{name} must be a number"
        raise _reject(msg)
    return datetime.fromtimestamp(value, UTC)


class PrivateKeyJwtVerifier:
    """Verifies client assertions; an :class:`~fracm.token_endpoint.AssertionVerifier`.

    Args:
        settings: The server settings (token endpoint URL, allowed algorithms, lifetimes).
        clients: The client registry.
        resolver: Selects the client's verification key (inline JWKS or ``jwks_uri``).
        sessions: The storage holding the ``jti`` replay table.
        clock: The time source.
    """

    def __init__(
        self,
        *,
        settings: AuthorizationServerSettings,
        clients: ClientService,
        resolver: ClientKeyResolver,
        sessions: SessionProvider,
        clock: Clock | None = None,
    ) -> None:
        self._token_endpoint = settings.token_endpoint
        self._algs = frozenset(settings.token_endpoint_auth_signing_alg_values_supported)
        self._max_lifetime = timedelta(seconds=settings.tokens.assertion_max_lifetime)
        self._clients = clients
        self._resolver = resolver
        self._sessions = sessions
        self._clock = clock or SystemClock()

    async def verify(self, assertion: str, *, assertion_type: str | None) -> Client:
        """Authenticate the client that signed ``assertion``.

        Raises:
            InvalidClient: For any failure.
        """
        if assertion_type != JWT_BEARER:
            raise _reject("client_assertion_type must be the JWT bearer URN")
        header, claims = self._unverified(assertion)
        alg, kid = header.get("alg"), header.get("kid")
        if str(header.get("typ", "")).upper() != "JWT":
            raise _reject("typ must be JWT")
        if not isinstance(alg, str) or alg not in self._algs:
            raise _reject("alg is not supported")
        if not isinstance(kid, str) or not kid:
            raise _reject("kid is required")
        issuer, subject = claims.get("iss"), claims.get("sub")
        if not isinstance(issuer, str) or issuer != subject:
            raise _reject("iss and sub must both be the client_id")
        client = await self._client(issuer, alg)
        jku = header.get("jku")
        try:
            key = await self._resolver.resolve(
                issuer, kid=kid, alg=alg, jku=jku if isinstance(jku, str) else None
            )
            jwt.decode(assertion, key, algorithms=[alg])
        except KeyResolutionError as error:
            raise _reject(f"no usable key ({error.code})") from None
        except (JoseError, ValueError):
            raise _reject("bad signature") from None
        expires_at = self._check_claims(claims)
        jti = claims.get("jti")
        if not isinstance(jti, str) or not jti or len(jti) > MAX_JTI:
            raise _reject("jti is required")
        async with self._sessions() as uow:
            fresh = await uow.assertion_jtis.record(issuer, jti, expires_at, self._clock.now())
        if not fresh:
            raise _reject("jti was already used")
        return client

    @staticmethod
    def _unverified(assertion: str) -> tuple[dict[str, object], dict[str, object]]:
        try:
            compact = jws.extract_compact(assertion.encode("ascii"))
            payload = json.loads(compact.payload)
        except (JoseError, ValueError, UnicodeError):
            raise _reject("malformed JWT") from None
        if not isinstance(payload, dict):
            raise _reject("malformed JWT")
        return dict(compact.headers()), cast("dict[str, object]", payload)

    async def _client(self, client_id: str, alg: str) -> Client:
        try:
            client = await self._clients.get_active(client_id)
        except ClientUnavailable:
            raise _reject("unknown client") from None
        if client.token_endpoint_auth_method is not TokenEndpointAuthMethod.PRIVATE_KEY_JWT:
            raise _reject("the client is not registered for private_key_jwt")
        if client.token_endpoint_auth_signing_alg not in {None, alg}:
            raise _reject("alg differs from the client's registered algorithm")
        return client

    def _check_claims(self, claims: dict[str, object]) -> datetime:
        now = self._clock.now()
        audience = claims.get("aud")
        audiences = cast("list[object]", audience) if isinstance(audience, list) else [audience]
        if self._token_endpoint not in audiences:
            raise _reject("aud must be the token endpoint URL")
        expires_at = _timestamp(claims, "exp")
        if expires_at is None or expires_at <= now:
            raise _reject("exp is missing or in the past")
        if expires_at > now + self._max_lifetime:
            raise _reject("exp is too far in the future")
        issued_at = _timestamp(claims, "iat")
        if issued_at is not None and issued_at > now + FUTURE_SKEW:
            raise _reject("iat is in the future")
        not_before = _timestamp(claims, "nbf")
        if not_before is not None and not_before > now + FUTURE_SKEW:
            raise _reject("nbf is in the future")
        return expires_at
