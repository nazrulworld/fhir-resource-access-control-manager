"""Extension points of the client registry (Constitution II).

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

__all__ = [
    "ClientEventListener",
    "ClientRepository",
    "Clock",
    "InitialAccessToken",
    "InitialAccessTokenRepository",
    "RegistrationTokenRepository",
    "SessionProvider",
    "SystemClock",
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


SessionProvider: TypeAlias = Callable[[], AbstractAsyncContextManager[UnitOfWork]]
"""Opens a unit of work. See :func:`fracm.db.session_provider` and
:class:`fracm.clients.InMemorySessionProvider`."""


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
