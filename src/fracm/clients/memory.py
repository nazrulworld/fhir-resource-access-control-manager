"""In-memory storage for tests, demos and single-process deployments.

Each unit of work holds one lock for its whole duration and works on copies of the tables.
The copies replace the store only when the unit of work finishes without an exception, so
failed work leaves no trace. Units of work are serialised, which makes every transaction
trivially serializable.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from dataclasses import replace
from typing import TYPE_CHECKING

import anyio

from fracm.clients.errors import ClientConflictError, DuplicateClientError

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator
    from datetime import datetime
    from uuid import UUID

    from fracm.clients.model import Client, ClientStatus, ClientType, SecretState
    from fracm.clients.ports import InitialAccessToken, UnitOfWork

__all__ = ["InMemorySessionProvider", "InMemoryStore"]


class InMemoryStore:
    """The tables of the in-memory backend."""

    def __init__(
        self,
        clients: dict[str, Client] | None = None,
        secrets: dict[str, SecretState] | None = None,
        initial_access_tokens: dict[UUID, InitialAccessToken] | None = None,
        registration_tokens: dict[str, tuple[bytes, datetime]] | None = None,
    ) -> None:
        self.clients: dict[str, Client] = clients or {}
        self.secrets: dict[str, SecretState] = secrets or {}
        self.initial_access_tokens: dict[UUID, InitialAccessToken] = initial_access_tokens or {}
        self.registration_tokens: dict[str, tuple[bytes, datetime]] = registration_tokens or {}

    def copy(self) -> InMemoryStore:
        """Return a shallow copy of every table. The values are immutable."""
        return InMemoryStore(
            dict(self.clients),
            dict(self.secrets),
            dict(self.initial_access_tokens),
            dict(self.registration_tokens),
        )


class _Clients:
    def __init__(self, store: InMemoryStore) -> None:
        self._s = store

    async def add(self, client: Client, secret: SecretState | None) -> None:
        if client.client_id in self._s.clients:
            raise DuplicateClientError(client.client_id)
        self._s.clients[client.client_id] = client
        if secret is not None:
            self._s.secrets[client.client_id] = secret

    async def get(self, client_id: str) -> Client | None:
        return self._s.clients.get(client_id)

    async def list_page(
        self,
        *,
        status: ClientStatus | None,
        client_type: ClientType | None,
        limit: int,
        after: tuple[datetime, str] | None,
    ) -> list[Client]:
        rows = sorted(self._s.clients.values(), key=lambda c: (c.created_at, c.client_id))
        selected = [
            c
            for c in rows
            if (status is None or c.status is status)
            and (client_type is None or c.client_type is client_type)
            and (after is None or (c.created_at, c.client_id) > after)
        ]
        return selected[:limit]

    async def update(self, client: Client, *, expected_version: int) -> None:
        current = self._s.clients.get(client.client_id)
        if current is None or current.version != expected_version:
            raise ClientConflictError(client.client_id, expected_version)
        self._s.clients[client.client_id] = client

    async def delete(self, client_id: str) -> bool:
        existed = self._s.clients.pop(client_id, None) is not None
        self._s.secrets.pop(client_id, None)
        self._s.registration_tokens.pop(client_id, None)
        return existed

    async def get_secret_state(self, client_id: str) -> SecretState | None:
        return self._s.secrets.get(client_id)

    async def set_secret_state(self, client_id: str, state: SecretState | None) -> None:
        if state is None:
            self._s.secrets.pop(client_id, None)
        else:
            self._s.secrets[client_id] = state


class _InitialAccessTokens:
    def __init__(self, store: InMemoryStore) -> None:
        self._s = store

    async def add(self, token: InitialAccessToken) -> None:
        self._s.initial_access_tokens[token.id] = token

    async def find_active(self, digest: bytes, now: datetime) -> InitialAccessToken | None:
        return next(
            (
                t
                for t in self._s.initial_access_tokens.values()
                if t.token_digest == digest and t.is_usable(now)
            ),
            None,
        )

    async def consume(self, token_id: UUID, now: datetime) -> bool:
        token = self._s.initial_access_tokens.get(token_id)
        if token is None or not token.is_usable(now):
            return False
        self._s.initial_access_tokens[token_id] = replace(token, uses=token.uses + 1)
        return True

    async def list(self) -> list[InitialAccessToken]:
        return sorted(
            self._s.initial_access_tokens.values(), key=lambda t: t.created_at, reverse=True
        )

    async def revoke(self, token_id: UUID, now: datetime) -> bool:
        token = self._s.initial_access_tokens.get(token_id)
        if token is None:
            return False
        self._s.initial_access_tokens[token_id] = replace(token, revoked_at=now)
        return True


class _RegistrationTokens:
    def __init__(self, store: InMemoryStore) -> None:
        self._s = store

    async def set(self, client_id: str, digest: bytes, issued_at: datetime) -> None:
        self._s.registration_tokens[client_id] = (digest, issued_at)

    async def find_client(self, digest: bytes) -> str | None:
        return next(
            (cid for cid, (d, _) in self._s.registration_tokens.items() if d == digest), None
        )

    async def delete(self, client_id: str) -> None:
        self._s.registration_tokens.pop(client_id, None)


class _UnitOfWork:
    def __init__(self, store: InMemoryStore) -> None:
        self.clients = _Clients(store)
        self.initial_access_tokens = _InitialAccessTokens(store)
        self.registration_tokens = _RegistrationTokens(store)


class InMemorySessionProvider:
    """A :class:`~fracm.clients.ports.SessionProvider` backed by :class:`InMemoryStore`."""

    def __init__(self, store: InMemoryStore | None = None) -> None:
        self.store = store if store is not None else InMemoryStore()
        self._lock = anyio.Lock()

    @asynccontextmanager
    async def __call__(self) -> AsyncGenerator[UnitOfWork]:
        """Open a unit of work. The changes are applied only if no exception escapes."""
        async with self._lock:
            working = self.store.copy()
            yield _UnitOfWork(working)
            self.store = working
