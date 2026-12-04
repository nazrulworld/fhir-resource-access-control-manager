"""The client registry service (FR-011…FR-020).

:class:`ClientService` is framework-free. The admin router, the registration service and the
token endpoint all use it. Every public method runs in one unit of work. Lifecycle events are
dispatched only after the unit of work commits.
"""

from __future__ import annotations

import base64
import binascii
import json
import logging
from dataclasses import fields, replace
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Protocol

import anyio.to_thread

from fracm.clients.errors import (
    ClientNotFound,
    ClientUnavailable,
    InvalidCursorError,
)
from fracm.clients.metadata import client_to_metadata, draft_from_metadata
from fracm.clients.model import (
    Client,
    ClientDraft,
    ClientEvent,
    ClientEventType,
    ClientStatus,
    ClientType,
    IssuedSecret,
    Page,
    RegistrationOrigin,
    Secret,
    SecretState,
)
from fracm.clients.ports import SystemClock
from fracm.clients.secrets import Argon2idHasher, SecretHasher, generate_secret
from fracm.clients.validation import (
    ClientValidationCode,
    ClientValidationError,
    ClientValidationIssue,
    validate_client,
)

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from pydantic import JsonValue

    from fracm.clients.ports import ClientEventListener, Clock, SessionProvider, UnitOfWork
    from fracm.config import AuthorizationServerSettings

__all__ = ["ClientService", "ListenerErrorHandler", "apply_merge_patch"]

_log = logging.getLogger("fracm.clients")
MAX_PAGE_SIZE = 200


class ListenerErrorHandler(Protocol):
    """Called when a lifecycle listener raises."""

    def __call__(self, listener: ClientEventListener, event: ClientEvent, error: Exception) -> None:
        """Handle the failure. It must not raise."""
        ...


def _log_listener_error(
    listener: ClientEventListener, event: ClientEvent, error: Exception
) -> None:
    _log.warning(
        "client event listener %s failed for %s event on %s: %s",
        type(listener).__name__,
        event.type,
        event.client_id,
        type(error).__name__,
    )


def apply_merge_patch(target: JsonValue, patch: JsonValue) -> JsonValue:
    """Apply a JSON Merge Patch (RFC 7396) to ``target`` and return the result."""
    if not isinstance(patch, dict):
        return patch
    result: dict[str, JsonValue] = dict(target) if isinstance(target, dict) else {}
    for key, value in patch.items():
        if value is None:
            result.pop(key, None)
        else:
            result[key] = apply_merge_patch(result.get(key), value)
    return result


def _encode_cursor(client: Client) -> str:
    raw = json.dumps([client.created_at.isoformat(), client.client_id]).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _decode_cursor(cursor: str) -> tuple[datetime, str]:
    try:
        raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4))
        created, client_id = json.loads(raw)
        return datetime.fromisoformat(created), str(client_id)
    except (binascii.Error, ValueError, TypeError) as exc:
        msg = "invalid pagination cursor"
        raise InvalidCursorError(msg) from exc


def _changed_fields(before: Client, after: Client) -> frozenset[str]:
    ignored = {"updated_at", "version"}
    return frozenset(
        f.name
        for f in fields(Client)
        if f.name not in ignored and getattr(before, f.name) != getattr(after, f.name)
    )


class ClientService:
    """Create, read, update and delete clients, and verify their secrets.

    Args:
        settings: The validated server settings.
        sessions: Opens units of work (:func:`fracm.db.session_provider` or
            :class:`~fracm.clients.InMemorySessionProvider`).
        events: Listeners notified after each committed change.
        hasher: The secret hasher. Defaults to :class:`Argon2idHasher`.
        clock: The time source. Defaults to the system clock.
        on_listener_error: Called when a listener raises. The default logs a warning.
    """

    def __init__(
        self,
        *,
        settings: AuthorizationServerSettings,
        sessions: SessionProvider,
        events: Sequence[ClientEventListener] = (),
        hasher: SecretHasher | None = None,
        clock: Clock | None = None,
        on_listener_error: ListenerErrorHandler | None = None,
    ) -> None:
        self.settings = settings
        self.sessions = sessions
        self.events = tuple(events)
        self.hasher: SecretHasher = hasher or Argon2idHasher()
        self.clock: Clock = clock or SystemClock()
        self.on_listener_error: ListenerErrorHandler = on_listener_error or _log_listener_error

    # ------------------------------------------------------------------ helpers
    async def _hash(self, secret: str) -> str:
        return await anyio.to_thread.run_sync(self.hasher.hash, secret)

    async def _verify(self, secret: str, verifier: str) -> bool:
        return await anyio.to_thread.run_sync(self.hasher.verify, secret, verifier)

    async def _emit(
        self,
        event_type: ClientEventType,
        client: Client,
        actor: str | None,
        changed: frozenset[str] = frozenset(),
    ) -> None:
        event = ClientEvent(
            type=event_type,
            client_id=client.client_id,
            actor=actor,
            changed_fields=changed,
            occurred_at=self.clock.now(),
            origin=client.origin,
        )
        for listener in self.events:
            try:
                await listener.on_event(event)
            except Exception as exc:
                self.on_listener_error(listener, event, exc)

    @staticmethod
    async def _require(uow: UnitOfWork, client_id: str) -> Client:
        client = await uow.clients.get(client_id)
        if client is None:
            raise ClientNotFound(client_id)
        return client

    async def _new_secret(
        self, now: datetime, lifetime: timedelta | None
    ) -> tuple[IssuedSecret, SecretState]:
        value = generate_secret()
        expires = now + lifetime if lifetime is not None else None
        state = SecretState(verifier=await self._hash(value), expires_at=expires)
        return IssuedSecret(Secret(value), expires), state

    # ------------------------------------------------------------------ commands
    async def create(
        self,
        draft: ClientDraft,
        *,
        actor: str | None,
        origin: RegistrationOrigin = RegistrationOrigin.ADMINISTRATIVE,
        secret_lifetime: timedelta | None = None,
        uow: UnitOfWork | None = None,
    ) -> tuple[Client, IssuedSecret | None]:
        """Validate and register a new client.

        A symmetric client receives a secret, which is returned here once and stored only as
        an Argon2id verifier.

        Args:
            draft: The requested registration.
            actor: Who performed the change, for lifecycle events.
            origin: Administrative or dynamic registration.
            secret_lifetime: The secret's lifetime. None means it never expires.
            uow: Join an existing unit of work instead of opening one. Events are then the
                caller's responsibility; use :meth:`emit_created` after committing.

        Raises:
            ClientValidationError: If the draft is invalid.
            DuplicateClientError: If ``draft.client_id`` is taken.
        """
        now = self.clock.now()
        issued: IssuedSecret | None = None
        state: SecretState | None = None
        if draft.client_type is ClientType.CONFIDENTIAL_SYMMETRIC:
            issued, state = await self._new_secret(now, secret_lifetime)
        client = validate_client(
            draft,
            self.settings,
            now=now,
            origin=origin,
            secret_expires_at=issued.expires_at if issued else None,
        )
        if uow is not None:
            await uow.clients.add(client, state)
            return client, issued
        async with self.sessions() as own:
            await own.clients.add(client, state)
        await self._emit(ClientEventType.CREATED, client, actor)
        return client, issued

    async def emit_created(self, client: Client, *, actor: str | None) -> None:
        """Emit the ``created`` event for a client created inside a caller's unit of work."""
        await self._emit(ClientEventType.CREATED, client, actor)

    async def emit_deleted(self, client: Client, *, actor: str | None) -> None:
        """Emit the ``deleted`` event for a client deleted inside a caller's unit of work."""
        await self._emit(ClientEventType.DELETED, client, actor)

    async def get(self, client_id: str) -> Client:
        """Return a client in any state. Raises :class:`ClientNotFound`."""
        async with self.sessions() as uow:
            return await self._require(uow, client_id)

    async def list(
        self,
        *,
        status: ClientStatus | None = None,
        client_type: ClientType | None = None,
        limit: int = 50,
        cursor: str | None = None,
    ) -> Page[Client]:
        """Return one page of clients ordered by creation time.

        Raises:
            InvalidCursorError: If ``cursor`` is malformed.
        """
        after = _decode_cursor(cursor) if cursor else None
        size = max(1, min(limit, MAX_PAGE_SIZE))
        async with self.sessions() as uow:
            rows = await uow.clients.list_page(
                status=status, client_type=client_type, limit=size + 1, after=after
            )
        items = tuple(rows[:size])
        next_cursor = _encode_cursor(items[-1]) if len(rows) > size else None
        return Page(items, next_cursor)

    async def replace(
        self,
        client_id: str,
        draft: ClientDraft,
        *,
        expected_version: int,
        actor: str | None,
        uow: UnitOfWork | None = None,
    ) -> Client:
        """Replace a client's registration (full update).

        The client type cannot change. Create a new client instead.

        Raises:
            ClientNotFound: If the client does not exist.
            ClientValidationError: If the draft is invalid or changes the client type.
            ClientConflictError: If the client is no longer at ``expected_version``.
        """
        if uow is not None:
            return (await self._replace_in(uow, client_id, draft, expected_version))[1]
        async with self.sessions() as own:
            before, after = await self._replace_in(own, client_id, draft, expected_version)
        await self._emit(ClientEventType.UPDATED, after, actor, _changed_fields(before, after))
        return after

    async def _replace_in(
        self, uow: UnitOfWork, client_id: str, draft: ClientDraft, expected_version: int
    ) -> tuple[Client, Client]:
        before = await self._require(uow, client_id)
        if draft.client_type is not before.client_type:
            raise ClientValidationError(
                (
                    ClientValidationIssue(
                        "client_type",
                        ClientValidationCode.CLIENT_TYPE_IMMUTABLE,
                        "the client type cannot change; register a new client",
                    ),
                )
            )
        after = validate_client(
            replace(draft, client_id=client_id),
            self.settings,
            now=self.clock.now(),
            origin=before.origin,
            created_at=before.created_at,
            version=expected_version + 1,
            secret_expires_at=before.secret_expires_at,
        )
        await uow.clients.update(after, expected_version=expected_version)
        return before, after

    async def patch(
        self,
        client_id: str,
        changes: Mapping[str, JsonValue],
        *,
        expected_version: int,
        actor: str | None,
    ) -> Client:
        """Apply a JSON Merge Patch (RFC 7396) to the client's metadata, then re-validate.

        Raises:
            ClientNotFound, ClientValidationError, ClientConflictError: As for :meth:`replace`.
        """
        current = await self.get(client_id)
        document = client_to_metadata(current, admin=False)
        document["client_type"] = str(current.client_type)
        document["status"] = str(current.status)
        document["fracm_pre_authorized"] = current.pre_authorized
        document["fracm_app_state_trust"] = [t.to_json() for t in current.app_state_trust]
        merged = apply_merge_patch(document, dict(changes))
        if not isinstance(merged, dict):  # pragma: no cover - a dict patch yields a dict
            msg = "patch must be a JSON object"
            raise TypeError(msg)
        merged.pop("response_types", None)
        draft = draft_from_metadata(merged, admin=True)
        return await self.replace(client_id, draft, expected_version=expected_version, actor=actor)

    async def set_status(
        self, client_id: str, status: ClientStatus, *, actor: str | None
    ) -> Client:
        """Enable or disable a client. Raises :class:`ClientNotFound`."""
        async with self.sessions() as uow:
            before = await self._require(uow, client_id)
            if before.status is status:
                return before
            after = replace(
                before, status=status, updated_at=self.clock.now(), version=before.version + 1
            )
            await uow.clients.update(after, expected_version=before.version)
        kind = (
            ClientEventType.ENABLED if status is ClientStatus.ACTIVE else ClientEventType.DISABLED
        )
        await self._emit(kind, after, actor, frozenset({"status"}))
        return after

    async def rotate_secret(
        self,
        client_id: str,
        *,
        grace_period: timedelta = timedelta(0),
        lifetime: timedelta | None = None,
        actor: str | None,
    ) -> IssuedSecret:
        """Issue a new secret for a symmetric client.

        During ``grace_period`` the previous secret also verifies. With no grace period, it
        stops verifying at once.

        Raises:
            ClientNotFound: If the client does not exist.
            ClientValidationError: If the client is not symmetric (code
                ``auth-method-mismatch``).
        """
        now = self.clock.now()
        async with self.sessions() as uow:
            client = await self._require(uow, client_id)
            if client.client_type is not ClientType.CONFIDENTIAL_SYMMETRIC:
                raise ClientValidationError(
                    (
                        ClientValidationIssue(
                            "client_type",
                            ClientValidationCode.AUTH_METHOD_MISMATCH,
                            "only symmetric clients have secrets",
                        ),
                    )
                )
            current = await uow.clients.get_secret_state(client_id)
            issued, state = await self._new_secret(now, lifetime)
            if current is not None and grace_period > timedelta(0):
                state = replace(
                    state,
                    previous_verifier=current.verifier,
                    previous_valid_until=now + grace_period,
                )
            await uow.clients.set_secret_state(client_id, state)
            updated = replace(
                client,
                secret_expires_at=issued.expires_at,
                updated_at=now,
                version=client.version + 1,
            )
            await uow.clients.update(updated, expected_version=client.version)
        await self._emit(ClientEventType.SECRET_ROTATED, updated, actor, frozenset({"secret"}))
        return issued

    async def delete(self, client_id: str, *, actor: str | None) -> None:
        """Delete a client and its registration access token. Raises :class:`ClientNotFound`."""
        async with self.sessions() as uow:
            client = await self._require(uow, client_id)
            await uow.clients.delete(client_id)
        await self._emit(ClientEventType.DELETED, client, actor)

    # ------------------------------------------------------------------ queries for other features
    async def get_active(self, client_id: str) -> Client:
        """Return an active client (FR-018).

        Raises:
            ClientUnavailable: If the client is unknown, disabled or deleted. The cases are
                deliberately indistinguishable.
        """
        async with self.sessions() as uow:
            client = await uow.clients.get(client_id)
        if client is None or client.status is not ClientStatus.ACTIVE:
            raise ClientUnavailable
        return client

    async def verify_secret(self, client_id: str, presented: str) -> bool:
        """Verify a symmetric client's secret in constant time (FR-014).

        The current secret is tried first (unless it has expired), then the previous one while
        its grace period lasts. On success, a verifier made with outdated parameters is
        rehashed. Unknown, disabled and non-symmetric clients simply fail.
        """
        now = self.clock.now()
        async with self.sessions() as uow:
            client = await uow.clients.get(client_id)
            state = await uow.clients.get_secret_state(client_id) if client else None
            if client is None or client.status is not ClientStatus.ACTIVE or state is None:
                # Spend comparable time so the outcome does not leak whether the client exists.
                await self._verify(presented, _DUMMY_VERIFIER)
                return False
            current_ok = state.expires_at is None or state.expires_at > now
            if current_ok and await self._verify(presented, state.verifier):
                if self.hasher.needs_rehash(state.verifier):
                    rehashed = replace(state, verifier=await self._hash(presented))
                    await uow.clients.set_secret_state(client_id, rehashed)
                return True
            previous = state.previous_verifier
            until = state.previous_valid_until
            if previous is not None and until is not None and until > now:
                return await self._verify(presented, previous)
            return False


_DUMMY_VERIFIER = (
    "$argon2id$v=19$m=19456,t=2,p=1$AAAAAAAAAAAAAAAAAAAAAA"
    "$AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
)
