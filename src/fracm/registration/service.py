"""Dynamic client registration (RFC 7591) and client configuration (RFC 7592).

How a registration attempt is authorized (FR-024, clarification Q1):

1. With a bearer **initial access token** (the default model), its policy profile applies and
   one use is consumed in the same transaction that creates the client.
2. With a verified **software statement** from a trusted issuer, the issuer's profile applies.
   The statement's claims override the plain metadata. If an initial access token is also
   present, the stricter of the two profiles applies.
3. Otherwise, only if **open registration** is enabled, the restrictive open profile applies.
4. Anything else is rejected with ``invalid_token``.

RFC 7592 updates cannot broaden a client: the client's current type, grant types, scopes and
audiences act as the ceiling.
"""

from __future__ import annotations

import hmac
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

from fracm.clients import (
    Client,
    ClientService,
    ClientValidationError,
    RegistrationOrigin,
    Secret,
    client_to_metadata,
    draft_from_metadata,
    generate_secret,
    token_digest,
)
from fracm.clients.ports import InitialAccessToken
from fracm.config import PolicyProfile
from fracm.jose.statements import (
    REGISTERED_CLAIMS,
    KeySetProvider,
    SoftwareStatementError,
    verify_software_statement,
)
from fracm.registration.errors import (
    RegistrationError,
    RegistrationErrorCode,
    UnknownProfileError,
    from_validation_error,
)
from fracm.registration.policy import apply_profile, strictest

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from datetime import timedelta

    from pydantic import JsonValue

    from fracm.clients.ports import Clock

__all__ = ["IssuedInitialAccessToken", "RegistrationResult", "RegistrationService"]

_FORBIDDEN_ON_REGISTER = frozenset({"client_id", "client_type", "status"})
_FORBIDDEN_ON_UPDATE = frozenset({"client_type", "status"})


@dataclass(frozen=True, slots=True)
class IssuedInitialAccessToken:
    """A newly issued initial access token. ``value`` is shown once."""

    token: InitialAccessToken
    value: Secret


@dataclass(frozen=True, slots=True)
class RegistrationResult:
    """The outcome of a registration or update: the client and the RFC 7591 response body."""

    client: Client
    response: dict[str, JsonValue]


def _invalid_token(
    description: str = "invalid or missing registration credential",
) -> RegistrationError:
    return RegistrationError(RegistrationErrorCode.INVALID_TOKEN, description)


def _invalid_metadata(description: str) -> RegistrationError:
    return RegistrationError(RegistrationErrorCode.INVALID_CLIENT_METADATA, description)


class RegistrationService:
    """RFC 7591 / RFC 7592 dynamic client registration.

    Args:
        clients: The client registry service. Its settings, sessions and clock are reused.
        keys: Fetches JWK Sets of trusted statement issuers configured with ``jwks_uri``.
        clock: Overrides the client service's clock.
    """

    def __init__(
        self,
        clients: ClientService,
        *,
        keys: KeySetProvider | None = None,
        clock: Clock | None = None,
    ) -> None:
        self.clients = clients
        self.settings = clients.settings
        self.registration = clients.settings.registration
        self.keys = keys
        self.clock: Clock = clock or clients.clock

    # ------------------------------------------------------------------ authorization
    def _profile(self, name: str) -> PolicyProfile:
        return self.registration.profiles[name]

    async def _statement(self, value: JsonValue) -> tuple[dict[str, JsonValue], PolicyProfile]:
        if not isinstance(value, str):
            raise RegistrationError(
                RegistrationErrorCode.INVALID_SOFTWARE_STATEMENT, "must be a compact JWS string"
            )
        try:
            claims = await verify_software_statement(
                value,
                self.registration.trusted_statement_issuers,
                keys=self.keys,
                now=int(self.clock.now().timestamp()),
            )
        except SoftwareStatementError as exc:
            raise RegistrationError(RegistrationErrorCode(exc.code), exc.message) from exc
        issuer = next(
            i for i in self.registration.trusted_statement_issuers if i.iss == claims["iss"]
        )
        metadata = {k: v for k, v in claims.items() if k not in REGISTERED_CLAIMS}
        return metadata, self._profile(issuer.profile)

    async def _authorize(
        self, metadata: Mapping[str, JsonValue], bearer: str | None
    ) -> tuple[dict[str, JsonValue], PolicyProfile, InitialAccessToken | None]:
        now = self.clock.now()
        merged = dict(metadata)
        merged.pop("software_statement", None)
        token: InitialAccessToken | None = None
        profile: PolicyProfile | None = None
        if bearer is not None:
            if not self.registration.initial_access_tokens:
                raise _invalid_token()
            async with self.clients.sessions() as uow:
                token = await uow.initial_access_tokens.find_active(token_digest(bearer), now)
            if token is None:
                raise _invalid_token()
            profile = self._profile(token.profile)
        if "software_statement" in metadata:
            claims, statement_profile = await self._statement(metadata["software_statement"])
            merged.update(claims)
            profile = (
                statement_profile if profile is None else strictest(profile, statement_profile)
            )
        if profile is None:
            if not self.registration.open_registration:
                raise _invalid_token("an initial access token is required")
            profile = self._profile(self.registration.open_profile)
        return merged, profile, token

    async def _client_for(self, client_id: str, bearer: str | None) -> Client:
        if not bearer:
            raise _invalid_token()
        async with self.clients.sessions() as uow:
            owner = await uow.registration_tokens.find_client(token_digest(bearer))
            client = await uow.clients.get(client_id) if owner is not None else None
        if owner is None or client is None or not hmac.compare_digest(owner, client_id):
            raise _invalid_token()
        return client

    # ------------------------------------------------------------------ responses
    def _response(
        self,
        client: Client,
        client_uri: str,
        *,
        secret: Secret | None = None,
        registration_token: str | None = None,
    ) -> dict[str, JsonValue]:
        body = client_to_metadata(client)
        body["client_id_issued_at"] = int(client.created_at.timestamp())
        body["registration_client_uri"] = client_uri
        if secret is not None:
            body["client_secret"] = secret.reveal()
            expires = client.secret_expires_at
            body["client_secret_expires_at"] = int(expires.timestamp()) if expires else 0
        if registration_token is not None:
            body["registration_access_token"] = registration_token
        return body

    # ------------------------------------------------------------------ RFC 7591
    async def register(
        self,
        metadata: Mapping[str, JsonValue],
        *,
        bearer: str | None,
        client_uri: Callable[[str], str],
    ) -> RegistrationResult:
        """Register a client from RFC 7591 metadata.

        Args:
            metadata: The decoded request body.
            bearer: The bearer token from the ``Authorization`` header, if any.
            client_uri: Builds the ``registration_client_uri`` for a client id.

        Raises:
            RegistrationError: With the RFC 7591 error code to return.
        """
        if not self.registration.enabled:
            raise _invalid_metadata("dynamic client registration is disabled")
        forbidden = sorted(_FORBIDDEN_ON_REGISTER & set(metadata))
        if forbidden:
            raise _invalid_metadata(f"these fields are set by the server: {', '.join(forbidden)}")
        merged, profile, token = await self._authorize(metadata, bearer)
        try:
            draft = apply_profile(draft_from_metadata(merged), profile)
        except ClientValidationError as exc:
            raise from_validation_error(exc) from exc
        registration_token = generate_secret()
        now = self.clock.now()
        try:
            async with self.clients.sessions() as uow:
                if token is not None and not await uow.initial_access_tokens.consume(token.id, now):
                    raise _invalid_token()
                client, issued = await self.clients.create(
                    draft,
                    actor=None,
                    origin=RegistrationOrigin.DYNAMIC,
                    secret_lifetime=profile.secret_lifetime,
                    uow=uow,
                )
                await uow.registration_tokens.set(
                    client.client_id, token_digest(registration_token), now
                )
        except ClientValidationError as exc:
            raise from_validation_error(exc) from exc
        actor = f"initial-access-token:{token.id}" if token else "dynamic-registration"
        await self.clients.emit_created(client, actor=actor)
        body = self._response(
            client,
            client_uri(client.client_id),
            secret=issued.value if issued else None,
            registration_token=registration_token,
        )
        return RegistrationResult(client, body)

    # ------------------------------------------------------------------ RFC 7592
    async def read(
        self, client_id: str, *, bearer: str | None, client_uri: Callable[[str], str]
    ) -> dict[str, JsonValue]:
        """Return the client's current registration (RFC 7592 §2.1)."""
        client = await self._client_for(client_id, bearer)
        return self._response(client, client_uri(client_id))

    async def update(
        self,
        client_id: str,
        metadata: Mapping[str, JsonValue],
        *,
        bearer: str | None,
        client_uri: Callable[[str], str],
    ) -> RegistrationResult:
        """Replace the client's registration (RFC 7592 §2.2).

        The body must include a matching ``client_id``. Updates cannot broaden the client's
        type, grant types, scopes or audiences.
        """
        client = await self._client_for(client_id, bearer)
        if metadata.get("client_id") != client_id:
            raise _invalid_metadata("client_id must be present and match the client")
        forbidden = sorted(_FORBIDDEN_ON_UPDATE & set(metadata))
        if forbidden:
            raise _invalid_metadata(f"these fields cannot be changed: {', '.join(forbidden)}")
        ceiling = PolicyProfile(
            client_types=frozenset({client.client_type}),
            grant_types=client.grant_types,
            scope_ceiling=client.allowed_scopes,
            audience_ceiling=client.allowed_audiences or None,
        )
        try:
            draft = apply_profile(
                draft_from_metadata(metadata, client_type=client.client_type), ceiling
            )
        except ClientValidationError as exc:
            raise from_validation_error(exc) from exc
        # The client cannot see or set administrator-only fields; keep what the admin set.
        draft = replace(
            draft,
            pre_authorized=client.pre_authorized,
            app_state_trust=client.app_state_trust,
        )
        rotated = (
            generate_secret() if self.registration.registration_access_token_rotation else None
        )
        try:
            async with self.clients.sessions() as uow:
                updated = await self.clients.replace(
                    client_id, draft, expected_version=client.version, actor=None, uow=uow
                )
                if rotated is not None:
                    await uow.registration_tokens.set(
                        client_id, token_digest(rotated), self.clock.now()
                    )
        except ClientValidationError as exc:
            raise from_validation_error(exc) from exc
        body = self._response(updated, client_uri(client_id), registration_token=rotated)
        return RegistrationResult(updated, body)

    async def delete(self, client_id: str, *, bearer: str | None) -> None:
        """Delete the client; its registration access token stops working (RFC 7592 §2.3)."""
        client = await self._client_for(client_id, bearer)
        async with self.clients.sessions() as uow:
            await uow.clients.delete(client_id)
        await self.clients.emit_deleted(client, actor=f"registration:{client_id}")

    # ------------------------------------------------------------------ initial access tokens
    async def issue_initial_access_token(
        self,
        *,
        expires_in: timedelta,
        profile: str = "default",
        max_uses: int = 1,
        description: str | None = None,
        actor: str | None,
    ) -> IssuedInitialAccessToken:
        """Issue an initial access token. Only its SHA-256 digest is stored.

        Raises:
            UnknownProfileError: If ``profile`` is not configured.
        """
        if profile not in self.registration.profiles:
            msg = f"unknown registration profile {profile!r}"
            raise UnknownProfileError(msg)
        value = generate_secret()
        now = self.clock.now()
        token = InitialAccessToken(
            id=uuid4(),
            token_digest=token_digest(value),
            profile=profile,
            max_uses=max_uses,
            uses=0,
            expires_at=now + expires_in,
            created_at=now,
            description=description,
            created_by=actor,
        )
        async with self.clients.sessions() as uow:
            await uow.initial_access_tokens.add(token)
        return IssuedInitialAccessToken(token, Secret(value))

    async def list_initial_access_tokens(self) -> list[InitialAccessToken]:
        """Return all initial access tokens (digests only, never values)."""
        async with self.clients.sessions() as uow:
            return await uow.initial_access_tokens.list()

    async def revoke_initial_access_token(self, token_id: UUID) -> bool:
        """Revoke a token. Return False if it does not exist."""
        async with self.clients.sessions() as uow:
            return await uow.initial_access_tokens.revoke(token_id, self.clock.now())
