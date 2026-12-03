"""Storage extension points (Constitution II).

Storage is reached through a :class:`SessionProvider`. Each call opens one **unit of work**
(one transaction) that exposes the repositories. Leaving the context normally commits; an
exception rolls everything back.
"""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Protocol, TypeAlias

if TYPE_CHECKING:
    from uuid import UUID

    from fracm.clients.model import Client, ClientEvent, ClientStatus, ClientType, SecretState
    from fracm.storage.records import (
        AccessTokenRecord,
        AtomicResult,
        AuthorizationCodeRecord,
        AuthSession,
        ConsentRecord,
        LaunchRecord,
        RefreshFamily,
        RefreshTokenRecord,
        ResourceServerRecord,
        StoredSigningKey,
        TransactionRecord,
    )

__all__ = [
    "AccessTokenRepository",
    "AssertionJtiRepository",
    "AuthSessionRepository",
    "AuthorizationCodeRepository",
    "ClientEventListener",
    "ClientRepository",
    "Clock",
    "ConsentRepository",
    "InitialAccessToken",
    "InitialAccessTokenRepository",
    "LaunchRepository",
    "RefreshTokenRepository",
    "RegistrationTokenRepository",
    "ResourceServerRepository",
    "SessionProvider",
    "SigningKeyRepository",
    "SystemClock",
    "TransactionRepository",
    "UnitOfWork",
]


@dataclass(frozen=True, slots=True)
class InitialAccessToken:
    """A stored initial access token (RFC 7591 §3). Only its SHA-256 digest is kept."""

    id: UUID
    token_digest: bytes
    profile: str
    max_uses: int
    uses: int
    expires_at: datetime
    created_at: datetime
    description: str | None = None
    revoked_at: datetime | None = None
    created_by: str | None = None

    def is_usable(self, now: datetime) -> bool:
        """Return whether the token is unrevoked, unexpired and has uses left."""
        return self.revoked_at is None and self.expires_at > now and self.uses < self.max_uses


class ClientRepository(Protocol):
    """Persistence of client records and their secret verifiers."""

    async def add(self, client: Client, secret: SecretState | None) -> None:
        """Insert a client. Raises :class:`DuplicateClientError` if the id exists."""
        ...

    async def get(self, client_id: str) -> Client | None:
        """Return the client, or None."""
        ...

    async def list_page(
        self,
        *,
        status: ClientStatus | None,
        client_type: ClientType | None,
        limit: int,
        after: tuple[datetime, str] | None,
    ) -> list[Client]:
        """Return up to ``limit`` clients ordered by ``(created_at, client_id)``, after a key."""
        ...

    async def update(self, client: Client, *, expected_version: int) -> None:
        """Replace a client if it is still at ``expected_version``.

        Raises:
            ClientConflictError: If the stored version differs or the client is gone.
        """
        ...

    async def delete(self, client_id: str) -> bool:
        """Delete a client and its registration access token. Return False if absent."""
        ...

    async def get_secret_state(self, client_id: str) -> SecretState | None:
        """Return the secret verifiers of a symmetric client."""
        ...

    async def set_secret_state(self, client_id: str, state: SecretState | None) -> None:
        """Store new secret verifiers."""
        ...


class InitialAccessTokenRepository(Protocol):
    """Persistence of initial access tokens (FR-024a)."""

    async def add(self, token: InitialAccessToken) -> None:
        """Insert a token."""
        ...

    async def find_active(self, digest: bytes, now: datetime) -> InitialAccessToken | None:
        """Return the usable token with this digest, or None."""
        ...

    async def consume(self, token_id: UUID, now: datetime) -> bool:
        """Atomically use one use of the token. Return False if none were left."""
        ...

    async def list(self) -> list[InitialAccessToken]:
        """Return all tokens, newest first."""
        ...

    async def revoke(self, token_id: UUID, now: datetime) -> bool:
        """Revoke a token. Return False if it does not exist."""
        ...


class RegistrationTokenRepository(Protocol):
    """Persistence of RFC 7592 registration access tokens (one per client)."""

    async def set(self, client_id: str, digest: bytes, issued_at: datetime) -> None:
        """Store or replace the token digest of a client."""
        ...

    async def find_client(self, digest: bytes) -> str | None:
        """Return the client id owning this digest, or None."""
        ...

    async def delete(self, client_id: str) -> None:
        """Remove a client's token."""
        ...


class SigningKeyRepository(Protocol):
    """Persistence of signing keys (private keys encrypted at rest)."""

    async def lock_rotation(self) -> None:
        """Serialise key rotation across instances until the unit of work ends."""
        ...

    async def list(self) -> list[StoredSigningKey]:
        """Return every key, oldest first."""
        ...

    async def add(self, key: StoredSigningKey) -> None:
        """Insert a key."""
        ...

    async def update(self, key: StoredSigningKey) -> None:
        """Replace the stored key with the same ``kid``."""
        ...


class AuthSessionRepository(Protocol):
    """Persistence of authorization sessions."""

    async def add(self, session: AuthSession) -> None:
        """Insert a session."""
        ...

    async def find_active(self, digest: bytes, now: datetime) -> AuthSession | None:
        """Return the unexpired, unended session with this cookie digest, or None."""
        ...

    async def get(self, session_id: UUID) -> AuthSession | None:
        """Return the session by id (ended or not), or None."""
        ...

    async def touch(self, session_id: UUID, now: datetime, idle_expires_at: datetime) -> None:
        """Record activity: set ``last_seen`` and extend the idle expiry."""
        ...

    async def end(self, session_id: UUID, now: datetime) -> bool:
        """End a session. Return False if it was unknown or already ended."""
        ...


class TransactionRepository(Protocol):
    """Persistence of in-progress authorizations."""

    async def add(self, tx: TransactionRecord) -> None:
        """Insert a transaction."""
        ...

    async def get(self, tx_id: UUID) -> TransactionRecord | None:
        """Return the transaction, or None."""
        ...

    async def update(self, tx: TransactionRecord) -> None:
        """Replace the stored transaction with the same id."""
        ...

    async def delete(self, tx_id: UUID) -> None:
        """Remove a transaction."""
        ...

    async def purge_expired(self, now: datetime) -> int:
        """Delete expired transactions and return how many were removed."""
        ...


class LaunchRepository(Protocol):
    """Persistence of EHR launches."""

    async def add(self, launch: LaunchRecord) -> None:
        """Insert a launch."""
        ...

    async def consume_atomic(self, digest: bytes, now: datetime) -> AtomicResult[LaunchRecord]:
        """Mark an unused, unexpired launch as used, exactly once across instances."""
        ...


class AuthorizationCodeRepository(Protocol):
    """Persistence of authorization codes."""

    async def add(self, code: AuthorizationCodeRecord) -> None:
        """Insert a code."""
        ...

    async def redeem_atomic(
        self, digest: bytes, now: datetime
    ) -> AtomicResult[AuthorizationCodeRecord]:
        """Mark an unused, unexpired code as used, exactly once across instances.

        A code that was already used gives ``replay`` with the stored record.
        """
        ...


class AccessTokenRepository(Protocol):
    """Persistence of access-token metadata (never the token itself)."""

    async def add(self, token: AccessTokenRecord) -> None:
        """Insert a record."""
        ...

    async def get(self, jti: str) -> AccessTokenRecord | None:
        """Return the record, or None."""
        ...

    async def revoke_by_code(self, code_id: UUID, now: datetime) -> int:
        """Revoke every token issued from a code; return how many were newly revoked."""
        ...

    async def revoke_by_family(self, family_id: UUID, now: datetime) -> int:
        """Revoke every token issued from a refresh family; return the count."""
        ...

    async def inspect(self, jti: str) -> tuple[AccessTokenRecord, bool] | None:
        """Return the record and whether its client exists and is active, in one query."""
        ...

    async def revoke(self, jti: str, now: datetime) -> bool:
        """Revoke one token. Return False if unknown or already revoked (RFC 7009)."""
        ...

    async def revoke_standalone(
        self, *, user_id: str | None, client_id: str | None, now: datetime
    ) -> int:
        """Revoke the unexpired tokens that belong to no refresh family and match the filter.

        Raises:
            ValueError: When both ``user_id`` and ``client_id`` are None.
        """
        ...

    async def list_standalone_active(
        self, *, user_id: str | None, client_id: str | None, now: datetime
    ) -> list[AccessTokenRecord]:
        """Return the unrevoked, unexpired tokens without a family that match the filter.

        A None filter matches everything; the result is ordered by issue time.
        """
        ...


class RefreshTokenRepository(Protocol):
    """Persistence of refresh-token families and their tokens."""

    async def create_family(self, family: RefreshFamily) -> None:
        """Insert a family."""
        ...

    async def get_family(self, family_id: UUID) -> RefreshFamily | None:
        """Return the family, or None."""
        ...

    async def add_token(self, token: RefreshTokenRecord) -> None:
        """Insert a token into its family."""
        ...

    async def rotate_atomic(self, digest: bytes, now: datetime) -> AtomicResult[RefreshTokenRecord]:
        """Mark a current, unexpired token as rotated, exactly once across instances.

        A token that was already rotated gives ``replay`` with the stored record.
        """
        ...

    async def revoke_family(self, family_id: UUID, now: datetime) -> bool:
        """Revoke a family. Return False if unknown or already revoked."""
        ...

    async def revoke_by_code(self, code_id: UUID, now: datetime) -> list[UUID]:
        """Revoke the families created from a code; return their ids."""
        ...

    async def revoke_by_session(self, session_id: UUID, now: datetime) -> list[UUID]:
        """Revoke the ``online`` families bound to a session; return their ids."""
        ...

    async def inspect(self, digest: bytes) -> tuple[RefreshTokenRecord, RefreshFamily, bool] | None:
        """Return a token, its family and whether the client is active, in one query."""
        ...

    async def revoke_families(
        self, *, user_id: str | None, client_id: str | None, now: datetime
    ) -> list[UUID]:
        """Revoke the unrevoked, unexpired families that match the filter; return their ids.

        Raises:
            ValueError: When both ``user_id`` and ``client_id`` are None.
        """
        ...

    async def list_active_families(
        self, *, user_id: str | None, client_id: str | None, now: datetime
    ) -> list[RefreshFamily]:
        """Return the unrevoked, unexpired families that match the filter, oldest first."""
        ...


class AssertionJtiRepository(Protocol):
    """Replay protection for ``private_key_jwt`` client assertions."""

    async def record(self, client_id: str, jti: str, expires_at: datetime, now: datetime) -> bool:
        """Record a ``jti``. Return False if it is already recorded and unexpired (replay)."""
        ...

    async def purge_expired(self, now: datetime) -> int:
        """Delete expired entries and return how many were removed."""
        ...


class ConsentRepository(Protocol):
    """Persistence of remembered consent."""

    async def get(self, user_id: str, client_id: str) -> ConsentRecord | None:
        """Return the consent, or None."""
        ...

    async def put(self, consent: ConsentRecord) -> None:
        """Insert or replace the consent of a user for a client."""
        ...

    async def delete(self, user_id: str, client_id: str | None) -> int:
        """Delete one consent, or every consent of the user when ``client_id`` is None."""
        ...

    async def delete_for_client(self, client_id: str) -> int:
        """Delete every user's consent for a client."""
        ...


class ResourceServerRepository(Protocol):
    """Persistence of registered resource servers (feature 004)."""

    async def add(self, record: ResourceServerRecord) -> None:
        """Insert a resource server."""
        ...

    async def get(self, rs_id: str) -> ResourceServerRecord | None:
        """Return the resource server, or None."""
        ...

    async def list(self) -> list[ResourceServerRecord]:
        """Return every resource server ordered by creation time and id."""
        ...

    async def update(self, record: ResourceServerRecord, *, expected_version: int) -> None:
        """Replace a resource server.

        Raises:
            ResourceServerVersionConflict: If it is missing or not at ``expected_version``.
        """
        ...

    async def delete(self, rs_id: str) -> bool:
        """Delete a resource server. Return False if it did not exist."""
        ...

    async def find_by_digest(self, digest: bytes) -> ResourceServerRecord | None:
        """Return the resource server whose current or previous credential has ``digest``."""
        ...


class UnitOfWork(Protocol):
    """The repositories available inside one transaction."""

    @property
    def clients(self) -> ClientRepository:
        """The client repository."""
        ...

    @property
    def initial_access_tokens(self) -> InitialAccessTokenRepository:
        """The initial access token repository."""
        ...

    @property
    def registration_tokens(self) -> RegistrationTokenRepository:
        """The registration access token repository."""
        ...

    @property
    def signing_keys(self) -> SigningKeyRepository:
        """The signing key repository."""
        ...

    @property
    def auth_sessions(self) -> AuthSessionRepository:
        """The authorization session repository."""
        ...

    @property
    def transactions(self) -> TransactionRepository:
        """The authorization transaction repository."""
        ...

    @property
    def launches(self) -> LaunchRepository:
        """The launch repository."""
        ...

    @property
    def codes(self) -> AuthorizationCodeRepository:
        """The authorization code repository."""
        ...

    @property
    def access_tokens(self) -> AccessTokenRepository:
        """The access token record repository."""
        ...

    @property
    def refresh_tokens(self) -> RefreshTokenRepository:
        """The refresh token repository."""
        ...

    @property
    def assertion_jtis(self) -> AssertionJtiRepository:
        """The client assertion ``jti`` repository."""
        ...

    @property
    def consents(self) -> ConsentRepository:
        """The consent repository."""
        ...

    @property
    def resource_servers(self) -> ResourceServerRepository:
        """The resource server repository."""
        ...


SessionProvider: TypeAlias = Callable[[], AbstractAsyncContextManager[UnitOfWork]]
"""Opens a unit of work. See :func:`fracm.db.session_provider` and
:class:`fracm.storage.InMemorySessionProvider`."""


class ClientEventListener(Protocol):
    """Receives client lifecycle events after the change is committed (FR-020)."""

    async def on_event(self, event: ClientEvent) -> None:
        """Handle an event. Exceptions are reported, but never undo the change."""
        ...


class Clock(Protocol):
    """A source of the current time, so that tests can control it."""

    def now(self) -> datetime:
        """Return the current time as an aware UTC datetime."""
        ...


class SystemClock:
    """The real clock."""

    def now(self) -> datetime:
        """Return ``datetime.now(UTC)``."""
        return datetime.now(UTC)
