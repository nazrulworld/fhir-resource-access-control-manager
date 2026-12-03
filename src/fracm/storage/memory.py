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

from fracm.storage.errors import (
    ClientConflictError,
    DuplicateClientError,
    ResourceServerVersionConflict,
)
from fracm.storage.records import AtomicResult

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator
    from datetime import datetime
    from uuid import UUID

    from fracm.clients.model import Client, ClientStatus, ClientType, SecretState
    from fracm.storage.ports import InitialAccessToken, UnitOfWork
    from fracm.storage.records import (
        AccessTokenRecord,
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

__all__ = ["InMemorySessionProvider", "InMemoryStore"]


class InMemoryStore:
    """The tables of the in-memory backend. Every value is immutable."""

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
        self.signing_keys: dict[str, StoredSigningKey] = {}
        self.auth_sessions: dict[UUID, AuthSession] = {}
        self.transactions: dict[UUID, TransactionRecord] = {}
        self.launches: dict[bytes, LaunchRecord] = {}
        self.codes: dict[bytes, AuthorizationCodeRecord] = {}
        self.access_tokens: dict[str, AccessTokenRecord] = {}
        self.refresh_families: dict[UUID, RefreshFamily] = {}
        self.refresh_tokens: dict[bytes, RefreshTokenRecord] = {}
        self.assertion_jtis: dict[tuple[str, str], datetime] = {}
        self.consents: dict[tuple[str, str], ConsentRecord] = {}
        self.resource_servers: dict[str, ResourceServerRecord] = {}

    def client_active(self, client_id: str) -> bool:
        """Return whether the client exists and is active (mirrors the SQL ``LEFT JOIN``)."""
        client = self.clients.get(client_id)
        return client is not None and client.status.value == "active"

    def copy(self) -> InMemoryStore:
        """Return a shallow copy of every table."""
        new = InMemoryStore()
        for name, table in vars(self).items():
            setattr(new, name, dict(table))
        return new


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
        # Mirror the ON DELETE CASCADE foreign keys of the SQL schema.
        self._s.consents = {k: v for k, v in self._s.consents.items() if k[1] != client_id}
        self._s.launches = {k: v for k, v in self._s.launches.items() if v.client_id != client_id}
        self._s.codes = {k: v for k, v in self._s.codes.items() if v.client_id != client_id}
        self._s.transactions = {
            k: v for k, v in self._s.transactions.items() if v.client_id != client_id
        }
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


class _SigningKeys:
    def __init__(self, store: InMemoryStore) -> None:
        self._s = store

    async def lock_rotation(self) -> None:
        """No-op: units of work are already serialised by the store lock."""

    async def list(self) -> list[StoredSigningKey]:
        return sorted(self._s.signing_keys.values(), key=lambda k: (k.created_at, k.kid))

    async def add(self, key: StoredSigningKey) -> None:
        self._s.signing_keys[key.kid] = key

    async def update(self, key: StoredSigningKey) -> None:
        self._s.signing_keys[key.kid] = key


class _AuthSessions:
    def __init__(self, store: InMemoryStore) -> None:
        self._s = store

    async def add(self, session: AuthSession) -> None:
        self._s.auth_sessions[session.id] = session

    async def find_active(self, digest: bytes, now: datetime) -> AuthSession | None:
        return next(
            (
                s
                for s in self._s.auth_sessions.values()
                if s.session_digest == digest and s.is_active(now)
            ),
            None,
        )

    async def get(self, session_id: UUID) -> AuthSession | None:
        return self._s.auth_sessions.get(session_id)

    async def touch(self, session_id: UUID, now: datetime, idle_expires_at: datetime) -> None:
        session = self._s.auth_sessions.get(session_id)
        if session is not None:
            self._s.auth_sessions[session_id] = replace(
                session, last_seen=now, idle_expires_at=idle_expires_at
            )

    async def end(self, session_id: UUID, now: datetime) -> bool:
        session = self._s.auth_sessions.get(session_id)
        if session is None or session.ended_at is not None:
            return False
        self._s.auth_sessions[session_id] = replace(session, ended_at=now)
        return True


class _Transactions:
    def __init__(self, store: InMemoryStore) -> None:
        self._s = store

    async def add(self, tx: TransactionRecord) -> None:
        self._s.transactions[tx.id] = tx

    async def get(self, tx_id: UUID) -> TransactionRecord | None:
        return self._s.transactions.get(tx_id)

    async def update(self, tx: TransactionRecord) -> None:
        self._s.transactions[tx.id] = tx

    async def delete(self, tx_id: UUID) -> None:
        self._s.transactions.pop(tx_id, None)

    async def purge_expired(self, now: datetime) -> int:
        expired = [k for k, v in self._s.transactions.items() if v.expires_at <= now]
        for key in expired:
            del self._s.transactions[key]
        return len(expired)


class _Launches:
    def __init__(self, store: InMemoryStore) -> None:
        self._s = store

    async def add(self, launch: LaunchRecord) -> None:
        self._s.launches[launch.launch_digest] = launch

    async def consume_atomic(self, digest: bytes, now: datetime) -> AtomicResult[LaunchRecord]:
        launch = self._s.launches.get(digest)
        if launch is None or (launch.used_at is None and launch.expires_at <= now):
            return AtomicResult("not-found")
        if launch.used_at is not None:
            return AtomicResult("replay", launch)
        used = replace(launch, used_at=now)
        self._s.launches[digest] = used
        return AtomicResult("ok", used)


class _Codes:
    def __init__(self, store: InMemoryStore) -> None:
        self._s = store

    async def add(self, code: AuthorizationCodeRecord) -> None:
        self._s.codes[code.code_digest] = code

    async def redeem_atomic(
        self, digest: bytes, now: datetime
    ) -> AtomicResult[AuthorizationCodeRecord]:
        code = self._s.codes.get(digest)
        if code is None or (code.used_at is None and code.expires_at <= now):
            return AtomicResult("not-found")
        if code.used_at is not None:
            return AtomicResult("replay", code)
        used = replace(code, used_at=now)
        self._s.codes[digest] = used
        return AtomicResult("ok", used)


class _AccessTokens:
    def __init__(self, store: InMemoryStore) -> None:
        self._s = store

    async def add(self, token: AccessTokenRecord) -> None:
        self._s.access_tokens[token.jti] = token

    async def get(self, jti: str) -> AccessTokenRecord | None:
        return self._s.access_tokens.get(jti)

    def _revoke_where(self, now: datetime, *, code_id: UUID | None, family: UUID | None) -> int:
        count = 0
        for jti, token in list(self._s.access_tokens.items()):
            match = (code_id is not None and token.code_id == code_id) or (
                family is not None and token.refresh_family_id == family
            )
            if match and token.revoked_at is None:
                self._s.access_tokens[jti] = replace(token, revoked_at=now)
                count += 1
        return count

    async def revoke_by_code(self, code_id: UUID, now: datetime) -> int:
        return self._revoke_where(now, code_id=code_id, family=None)

    async def revoke_by_family(self, family_id: UUID, now: datetime) -> int:
        return self._revoke_where(now, code_id=None, family=family_id)

    async def inspect(self, jti: str) -> tuple[AccessTokenRecord, bool] | None:
        token = self._s.access_tokens.get(jti)
        return None if token is None else (token, self._s.client_active(token.client_id))

    async def revoke(self, jti: str, now: datetime) -> bool:
        token = self._s.access_tokens.get(jti)
        if token is None or token.revoked_at is not None:
            return False
        self._s.access_tokens[jti] = replace(token, revoked_at=now)
        return True

    def _standalone(
        self, user_id: str | None, client_id: str | None, now: datetime
    ) -> list[AccessTokenRecord]:
        return sorted(
            (
                t
                for t in self._s.access_tokens.values()
                if t.refresh_family_id is None
                and t.revoked_at is None
                and t.expires_at > now
                and user_id in (None, t.user_id)
                and client_id in (None, t.client_id)
            ),
            key=lambda t: (t.issued_at, t.jti),
        )

    async def revoke_standalone(
        self, *, user_id: str | None, client_id: str | None, now: datetime
    ) -> int:
        _require_filter(user_id, client_id)
        matching = self._standalone(user_id, client_id, now)
        for token in matching:
            self._s.access_tokens[token.jti] = replace(token, revoked_at=now)
        return len(matching)

    async def list_standalone_active(
        self, *, user_id: str | None, client_id: str | None, now: datetime
    ) -> list[AccessTokenRecord]:
        return self._standalone(user_id, client_id, now)


def _require_filter(user_id: str | None, client_id: str | None) -> None:
    if user_id is None and client_id is None:
        msg = "a user_id or client_id filter is required"
        raise ValueError(msg)


class _RefreshTokens:
    def __init__(self, store: InMemoryStore) -> None:
        self._s = store

    async def create_family(self, family: RefreshFamily) -> None:
        self._s.refresh_families[family.id] = family

    async def get_family(self, family_id: UUID) -> RefreshFamily | None:
        return self._s.refresh_families.get(family_id)

    async def add_token(self, token: RefreshTokenRecord) -> None:
        self._s.refresh_tokens[token.token_digest] = token

    async def rotate_atomic(self, digest: bytes, now: datetime) -> AtomicResult[RefreshTokenRecord]:
        token = self._s.refresh_tokens.get(digest)
        if token is None or (token.rotated_at is None and token.idle_expires_at <= now):
            return AtomicResult("not-found")
        if token.rotated_at is not None:
            return AtomicResult("replay", token)
        rotated = replace(token, rotated_at=now)
        self._s.refresh_tokens[digest] = rotated
        return AtomicResult("ok", rotated)

    async def revoke_family(self, family_id: UUID, now: datetime) -> bool:
        family = self._s.refresh_families.get(family_id)
        if family is None or family.revoked_at is not None:
            return False
        self._s.refresh_families[family_id] = replace(family, revoked_at=now)
        return True

    async def _revoke_matching(self, now: datetime, ids: list[UUID]) -> list[UUID]:
        return [i for i in ids if await self.revoke_family(i, now)]

    async def revoke_by_code(self, code_id: UUID, now: datetime) -> list[UUID]:
        ids = [f.id for f in self._s.refresh_families.values() if f.code_id == code_id]
        return await self._revoke_matching(now, ids)

    async def revoke_by_session(self, session_id: UUID, now: datetime) -> list[UUID]:
        ids = [
            f.id
            for f in self._s.refresh_families.values()
            if f.session_id == session_id and f.kind == "online"
        ]
        return await self._revoke_matching(now, ids)

    async def inspect(self, digest: bytes) -> tuple[RefreshTokenRecord, RefreshFamily, bool] | None:
        token = self._s.refresh_tokens.get(digest)
        if token is None:
            return None
        family = self._s.refresh_families[token.family_id]
        return token, family, self._s.client_active(family.client_id)

    def _families(
        self, user_id: str | None, client_id: str | None, now: datetime
    ) -> list[RefreshFamily]:
        return sorted(
            (
                f
                for f in self._s.refresh_families.values()
                if f.revoked_at is None
                and f.absolute_expires_at > now
                and user_id in (None, f.user_id)
                and client_id in (None, f.client_id)
            ),
            key=lambda f: (f.created_at, str(f.id)),
        )

    async def revoke_families(
        self, *, user_id: str | None, client_id: str | None, now: datetime
    ) -> list[UUID]:
        _require_filter(user_id, client_id)
        ids = [f.id for f in self._families(user_id, client_id, now)]
        return await self._revoke_matching(now, ids)

    async def list_active_families(
        self, *, user_id: str | None, client_id: str | None, now: datetime
    ) -> list[RefreshFamily]:
        return self._families(user_id, client_id, now)


class _AssertionJtis:
    def __init__(self, store: InMemoryStore) -> None:
        self._s = store

    async def record(self, client_id: str, jti: str, expires_at: datetime, now: datetime) -> bool:
        existing = self._s.assertion_jtis.get((client_id, jti))
        if existing is not None and existing > now:
            return False
        self._s.assertion_jtis[client_id, jti] = expires_at
        return True

    async def purge_expired(self, now: datetime) -> int:
        expired = [k for k, v in self._s.assertion_jtis.items() if v <= now]
        for key in expired:
            del self._s.assertion_jtis[key]
        return len(expired)


class _Consents:
    def __init__(self, store: InMemoryStore) -> None:
        self._s = store

    async def get(self, user_id: str, client_id: str) -> ConsentRecord | None:
        return self._s.consents.get((user_id, client_id))

    async def put(self, consent: ConsentRecord) -> None:
        self._s.consents[consent.user_id, consent.client_id] = consent

    async def delete(self, user_id: str, client_id: str | None) -> int:
        keys = [k for k in self._s.consents if k[0] == user_id and client_id in (None, k[1])]
        for key in keys:
            del self._s.consents[key]
        return len(keys)

    async def delete_for_client(self, client_id: str) -> int:
        keys = [k for k in self._s.consents if k[1] == client_id]
        for key in keys:
            del self._s.consents[key]
        return len(keys)


class _ResourceServers:
    def __init__(self, store: InMemoryStore) -> None:
        self._s = store

    async def add(self, record: ResourceServerRecord) -> None:
        self._s.resource_servers[record.id] = record

    async def get(self, rs_id: str) -> ResourceServerRecord | None:
        return self._s.resource_servers.get(rs_id)

    async def list(self) -> list[ResourceServerRecord]:
        return sorted(self._s.resource_servers.values(), key=lambda r: (r.created_at, r.id))

    async def update(self, record: ResourceServerRecord, *, expected_version: int) -> None:
        current = self._s.resource_servers.get(record.id)
        if current is None or current.version != expected_version:
            raise ResourceServerVersionConflict(record.id, expected_version)
        self._s.resource_servers[record.id] = record

    async def delete(self, rs_id: str) -> bool:
        return self._s.resource_servers.pop(rs_id, None) is not None

    async def find_by_digest(self, digest: bytes) -> ResourceServerRecord | None:
        return next(
            (
                r
                for r in self._s.resource_servers.values()
                if digest in (r.credential_digest, r.previous_digest)
            ),
            None,
        )


class _UnitOfWork:
    def __init__(self, store: InMemoryStore) -> None:
        self.clients = _Clients(store)
        self.initial_access_tokens = _InitialAccessTokens(store)
        self.registration_tokens = _RegistrationTokens(store)
        self.signing_keys = _SigningKeys(store)
        self.auth_sessions = _AuthSessions(store)
        self.transactions = _Transactions(store)
        self.launches = _Launches(store)
        self.codes = _Codes(store)
        self.access_tokens = _AccessTokens(store)
        self.refresh_tokens = _RefreshTokens(store)
        self.assertion_jtis = _AssertionJtis(store)
        self.consents = _Consents(store)
        self.resource_servers = _ResourceServers(store)


class InMemorySessionProvider:
    """A :class:`~fracm.storage.ports.SessionProvider` backed by :class:`InMemoryStore`."""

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
