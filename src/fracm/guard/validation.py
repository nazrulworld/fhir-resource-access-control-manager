"""Validating bearer tokens for the guard (FR-001 to FR-006; research R4)."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Final, Protocol, cast

import httpx
from joserfc import jws, jwt
from joserfc.errors import JoseError
from joserfc.jwk import KeySet
from pydantic import ValidationError

from fracm.config import ConfigurationError
from fracm.context import LaunchContext
from fracm.errors import FracmError
from fracm.jose import JwksFetcher, KeysUnavailable
from fracm.scopes import IdentityScopeName, parse_scopes
from fracm.storage.ports import SystemClock
from fracm.tokens.inspection import InspectedAccessToken
from fracm.tokens.model import STORED_SCOPES, GrantContext

if TYPE_CHECKING:
    from collections.abc import Collection, Mapping

    from fracm.config import GuardSettings
    from fracm.keys import KeyProvider
    from fracm.scopes import ScopeSet
    from fracm.storage.ports import Clock
    from fracm.tokens import TokenInspector

__all__ = [
    "AuthorizationServerUnavailable",
    "InProcessValidator",
    "IntrospectionValidator",
    "LocalJwtValidator",
    "TokenRejected",
    "TokenValidator",
    "ValidatedToken",
]

_ACCESS_TOKEN_TYPE: Final = "at+jwt"
_LAUNCH_FIELDS: Final = (
    "patient",
    "encounter",
    "fhirContext",
    "need_patient_banner",
    "smart_style_url",
    "intent",
    "tenant",
)


class TokenRejected(FracmError):
    """The token is not valid for the requested FHIR server (answered with 401).

    The message never contains the token and is never sent to the client.
    """


class AuthorizationServerUnavailable(FracmError):
    """The authorization server or its keys could not be reached (answered with 503)."""


@dataclass(frozen=True, slots=True)
class ValidatedToken:
    """A valid token, as the guard needs it (data-model.md §3).

    Attributes:
        client_id: The client the token was issued to.
        scopes: The granted scopes.
        subject: The ``sub`` claim (the user, or the client for backend services).
        audience: The FHIR base URL the token was issued for.
        expires_at: When the token expires.
        fhir_user: The user's FHIR resource, when ``fhirUser`` was granted.
        launch: The launch context (``fhirContext`` is empty with local JWT validation).
    """

    client_id: str
    scopes: ScopeSet
    subject: str
    audience: str
    expires_at: datetime
    fhir_user: str | None = None
    launch: LaunchContext = field(default_factory=LaunchContext)


class TokenValidator(Protocol):
    """Checks a bearer token for one FHIR base URL, or for one of several."""

    async def validate(
        self, token: str, *, audience: str | None = None, audiences: Collection[str] = ()
    ) -> ValidatedToken:
        """Return the token's grant.

        Pass exactly one of ``audience`` and ``audiences``. With ``audiences`` the token must
        be issued for one of them (feature 006 research R3); the matched one is returned in
        :attr:`ValidatedToken.audience`.

        Raises:
            ValueError: When both or neither of ``audience`` and ``audiences`` are given.
            TokenRejected: When the token is not valid for ``audience`` / any of ``audiences``.
            AuthorizationServerUnavailable: When validation needs the authorization server and
                it cannot be reached (fail closed, FR-006).
        """
        ...


def _wanted_audiences(audience: str | None, audiences: Collection[str]) -> tuple[str, ...]:
    """Return the accepted audiences of a ``validate`` call.

    Raises:
        ValueError: When both or neither of ``audience`` and ``audiences`` are given.
    """
    if (audience is None) == (not audiences):
        msg = "pass exactly one of audience and audiences"
        raise ValueError(msg)
    return (audience,) if audience is not None else tuple(audiences)


def _matched(wanted: tuple[str, ...], issued: tuple[str, ...]) -> str:
    """Return the first wanted audience the token was issued for."""
    for candidate in wanted:
        if candidate in issued:
            return candidate
    msg = "the token was issued for another FHIR server"
    raise TokenRejected(msg)


def _parse_scopes(scope: str) -> ScopeSet:
    return parse_scopes(scope, options=STORED_SCOPES)


def _audiences(value: object) -> tuple[str, ...]:
    if isinstance(value, str):
        return (value,)
    if isinstance(value, list):
        return tuple(a for a in cast("list[object]", value) if isinstance(a, str))
    return ()


def _fhir_user(scopes: ScopeSet, value: object) -> str | None:
    """``fhirUser`` is part of the grant only when the scope was granted."""
    if isinstance(value, str) and scopes.has_identity(IdentityScopeName.FHIR_USER):
        return value
    return None


class InProcessValidator:
    """Validates against the token records of an authorization server in the same process.

    Uses feature 004's :class:`~fracm.tokens.TokenInspector`: signature with a published key,
    issuer, stored record, client status, expiry and revocation, all checked on every request
    (revocation is immediate).
    """

    def __init__(self, inspector: TokenInspector, *, clock: Clock | None = None) -> None:
        self._inspector = inspector
        self._clock = clock or inspector.clock

    async def validate(
        self, token: str, *, audience: str | None = None, audiences: Collection[str] = ()
    ) -> ValidatedToken:
        """Return the grant of an active access token issued for an accepted audience."""
        wanted = _wanted_audiences(audience, audiences)
        found = await self._inspector.inspect(token)
        if not isinstance(found, InspectedAccessToken) or not found.is_active(self._clock.now()):
            msg = "the token is unknown, expired, revoked or not an access token"
            raise TokenRejected(msg)
        record = found.record
        _matched(wanted, (record.aud,))
        scopes = _parse_scopes(record.scopes)
        context = GrantContext.from_json(record.context)
        subject = found.claims.get("sub")
        return ValidatedToken(
            client_id=record.client_id,
            scopes=scopes,
            subject=subject if isinstance(subject, str) else record.client_id,
            audience=record.aud,
            expires_at=record.expires_at,
            fhir_user=_fhir_user(scopes, context.fhir_user),
            launch=context.launch,
        )


class IntrospectionValidator:
    """Validates by RFC 7662 introspection at a remote authorization server (research R4).

    Answers are not cached unless ``introspection_cache_seconds`` is set (at most 60 s). A cached
    answer never outlives the token's ``exp``, and inactive answers are never cached.

    Args:
        settings: Guard settings with ``introspection_endpoint`` and
            ``resource_server_credential`` (feature 004 resource-server credential).
        transport: An httpx transport (tests).
        clock: The time source.

    Raises:
        ConfigurationError: When the introspection settings are missing.
    """

    max_cache_entries: int = 10_000
    """Upper bound of cached answers; when reached, expired entries go first, then all."""

    def __init__(
        self,
        *,
        settings: GuardSettings,
        transport: httpx.AsyncBaseTransport | None = None,
        clock: Clock | None = None,
    ) -> None:
        if settings.introspection_endpoint is None or settings.resource_server_credential is None:
            msg = (
                "IntrospectionValidator requires introspection_endpoint and "
                "resource_server_credential"
            )
            raise ConfigurationError((msg,))
        self._endpoint = settings.introspection_endpoint
        self._credential = settings.resource_server_credential
        self._window = timedelta(seconds=settings.introspection_cache_seconds)
        self._client = httpx.AsyncClient(
            transport=transport, timeout=settings.timeout_seconds, follow_redirects=False
        )
        self._clock = clock or SystemClock()
        self._cache: dict[bytes, tuple[datetime, ValidatedToken, tuple[str, ...]]] = {}

    async def validate(
        self, token: str, *, audience: str | None = None, audiences: Collection[str] = ()
    ) -> ValidatedToken:
        """Return the grant of an active token issued for an accepted audience (one call)."""
        wanted = _wanted_audiences(audience, audiences)
        now = self._clock.now()
        key = hashlib.sha256(token.encode()).digest()
        cached = self._cache.get(key)
        if cached is not None and cached[0] > now:
            _, found, issued = cached
        else:
            found, issued = await self._introspect(token, now=now)
            if self._window:
                self._remember(key, found, issued, now)
        audience = _matched(wanted, issued)
        return found if found.audience == audience else replace(found, audience=audience)

    def _remember(
        self, key: bytes, found: ValidatedToken, issued: tuple[str, ...], now: datetime
    ) -> None:
        if len(self._cache) >= self.max_cache_entries:
            self._cache = {k: v for k, v in self._cache.items() if v[0] > now}
            if len(self._cache) >= self.max_cache_entries:
                self._cache.clear()
        self._cache[key] = (min(now + self._window, found.expires_at), found, issued)

    async def _introspect(
        self, token: str, *, now: datetime
    ) -> tuple[ValidatedToken, tuple[str, ...]]:
        """Return the grant (audience: the first issued one) and every issued audience."""
        try:
            response = await self._client.post(
                self._endpoint,
                data={"token": token},
                headers={"Authorization": f"Bearer {self._credential.get_secret_value()}"},
            )
            body: object = response.json() if response.status_code == 200 else None
        except (httpx.HTTPError, ValueError):
            body = None
        if not isinstance(body, dict):
            msg = "the introspection endpoint did not answer"
            raise AuthorizationServerUnavailable(msg)
        answer = cast("dict[str, object]", body)
        if answer.get("active") is not True:
            msg = "the authorization server reports the token inactive"
            raise TokenRejected(msg)
        return self._grant(answer, now=now)

    @staticmethod
    def _grant(
        answer: Mapping[str, object], *, now: datetime
    ) -> tuple[ValidatedToken, tuple[str, ...]]:
        client_id, scope, exp = answer.get("client_id"), answer.get("scope"), answer.get("exp")
        if not isinstance(client_id, str) or not isinstance(scope, str) or not isinstance(exp, int):
            msg = "the introspection answer lacks client_id, scope or exp"
            raise AuthorizationServerUnavailable(msg)
        expires_at = datetime.fromtimestamp(exp, UTC)
        if expires_at <= now:
            msg = "the token has expired"
            raise TokenRejected(msg)
        issued = _audiences(answer.get("aud"))
        if not issued:
            msg = "the token was issued for another FHIR server"
            raise TokenRejected(msg)
        try:
            launch = LaunchContext.model_validate(
                {k: answer[k] for k in _LAUNCH_FIELDS if k in answer}
            )
        except ValidationError:
            msg = "the introspection answer has an invalid launch context"
            raise AuthorizationServerUnavailable(msg) from None
        scopes = _parse_scopes(scope)
        subject = answer.get("sub")
        grant = ValidatedToken(
            client_id=client_id,
            scopes=scopes,
            subject=subject if isinstance(subject, str) else client_id,
            audience=issued[0],
            expires_at=expires_at,
            fhir_user=_fhir_user(scopes, answer.get("fhirUser")),
            launch=launch,
        )
        return grant, issued


class LocalJwtValidator:
    """Validates fracm's RS256 JWT access tokens locally, without the authorization server.

    Revocation is not seen until the token expires; choose this only when that is acceptable.
    ``fhirContext`` is not in the token (feature 003), so ``launch.fhir_context`` is empty.

    Args:
        settings: Guard settings (``issuer``, ``leeway_seconds``, and ``jwks_uri`` unless
            ``keys`` is given).
        keys: The authorization server's key provider, when it runs in the same process.
        fetcher: Fetches ``jwks_uri`` (one refetch per unknown ``kid``, rate-limited).
        clock: The time source.

    Raises:
        ConfigurationError: Without ``keys`` and without ``jwks_uri``.
    """

    def __init__(
        self,
        *,
        settings: GuardSettings,
        keys: KeyProvider | None = None,
        fetcher: JwksFetcher | None = None,
        clock: Clock | None = None,
    ) -> None:
        if keys is None and settings.jwks_uri is None:
            msg = "LocalJwtValidator requires a key provider or GuardSettings.jwks_uri"
            raise ConfigurationError((msg,))
        self._issuer = settings.issuer
        self._jwks_uri = settings.jwks_uri
        self._keys = keys
        self._fetcher = fetcher or JwksFetcher()
        self._leeway = timedelta(seconds=settings.leeway_seconds)
        self._clock = clock or SystemClock()

    async def _key_set(self, kid: str) -> KeySet:
        if self._keys is not None:
            published = await self._keys.public_keys()
            return KeySet.import_key_set(cast("dict[str, object]", {"keys": list(published)}))  # type: ignore[arg-type]
        assert self._jwks_uri is not None  # noqa: S101 - guaranteed by __init__
        try:
            keys = await self._fetcher.get(self._jwks_uri)
            if not any(k.kid == kid for k in keys.keys):
                keys = await self._fetcher.get(self._jwks_uri, refresh_for_kid=kid)
        except KeysUnavailable:
            msg = "the authorization server's keys cannot be fetched"
            raise AuthorizationServerUnavailable(msg) from None
        return keys

    async def validate(
        self, token: str, *, audience: str | None = None, audiences: Collection[str] = ()
    ) -> ValidatedToken:
        """Return the grant of a valid, unexpired token issued for an accepted audience."""
        wanted = _wanted_audiences(audience, audiences)
        try:
            header = dict(jws.extract_compact(token.encode("ascii")).headers())
        except (JoseError, ValueError, UnicodeError):
            msg = "the token is not a JWT"
            raise TokenRejected(msg) from None
        kid = header.get("kid")
        if str(header.get("typ", "")).lower() != _ACCESS_TOKEN_TYPE or not isinstance(kid, str):
            msg = "the token is not an access token"
            raise TokenRejected(msg)
        key_set = await self._key_set(kid)
        if not any(k.kid == kid for k in key_set.keys):
            msg = "the token is signed with an unknown key"
            raise TokenRejected(msg)
        try:
            claims = dict(jwt.decode(token, key_set, algorithms=["RS256"]).claims)
        except (JoseError, ValueError, json.JSONDecodeError):
            msg = "the token signature is invalid"
            raise TokenRejected(msg) from None
        return self._grant(claims, wanted=wanted)

    def _grant(self, claims: Mapping[str, object], *, wanted: tuple[str, ...]) -> ValidatedToken:
        client_id, scope, exp = claims.get("client_id"), claims.get("scope"), claims.get("exp")
        if (
            claims.get("iss") != self._issuer
            or not isinstance(client_id, str)
            or not isinstance(scope, str)
            or not isinstance(exp, int)
        ):
            msg = "the token lacks required claims or has another issuer"
            raise TokenRejected(msg)
        expires_at = datetime.fromtimestamp(exp, UTC)
        if expires_at + self._leeway <= self._clock.now():
            msg = "the token has expired"
            raise TokenRejected(msg)
        audience = _matched(wanted, _audiences(claims.get("aud")))
        scopes = _parse_scopes(scope)
        patient, encounter, subject = (claims.get(k) for k in ("patient", "encounter", "sub"))
        launch = LaunchContext(
            patient=patient if isinstance(patient, str) else None,
            encounter=encounter if isinstance(encounter, str) else None,
        )
        return ValidatedToken(
            client_id=client_id,
            scopes=scopes,
            subject=subject if isinstance(subject, str) else client_id,
            audience=audience,
            expires_at=expires_at,
            fhir_user=_fhir_user(scopes, claims.get("fhirUser")),
            launch=launch,
        )
