"""Administrative listing and bulk revocation of grants (FR-018a, FR-018b; data-model.md §6).

A **grant** is what a user (or backend service) authorized for a client:

- a refresh-token family (``offline`` or ``online``), identified as ``f.<family uuid>``;
- or an access token issued without a refresh token (``access`` for users, ``backend`` for
  client-credentials tokens), identified as ``t.<jti>``.

Neither identifier is a credential, and no token value or digest ever leaves this module.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Final, Literal, TypeAlias
from uuid import UUID

from fracm.authz.events import AuthorizationEvent, AuthorizationEventType, dispatch
from fracm.revocation.errors import GrantNotFound, InvalidGrantFilter
from fracm.storage.ports import SystemClock

if TYPE_CHECKING:
    from collections.abc import Sequence
    from datetime import datetime

    from pydantic import JsonValue

    from fracm.authz.events import AuthorizationEventListener
    from fracm.storage.ports import Clock, SessionProvider, UnitOfWork
    from fracm.storage.records import AccessTokenRecord, RefreshFamily

__all__ = ["GrantAdministration", "GrantFilter", "GrantKind", "GrantView"]

GrantKind: TypeAlias = Literal["offline", "online", "access", "backend"]

_FAMILY: Final = "f."
_TOKEN: Final = "t."


@dataclass(frozen=True, slots=True)
class GrantView:
    """One active grant, as administrators see it. It never contains token values."""

    id: str
    kind: GrantKind
    client_id: str
    user_id: str | None
    aud: str
    scopes: str
    created_at: datetime
    expires_at: datetime

    @classmethod
    def of_family(cls, family: RefreshFamily) -> GrantView:
        """Describe a refresh-token family."""
        return cls(
            id=f"{_FAMILY}{family.id}",
            kind=family.kind,
            client_id=family.client_id,
            user_id=family.user_id,
            aud=family.aud,
            scopes=family.scopes,
            created_at=family.created_at,
            expires_at=family.absolute_expires_at,
        )

    @classmethod
    def of_token(cls, token: AccessTokenRecord) -> GrantView:
        """Describe an access token that belongs to no family."""
        return cls(
            id=f"{_TOKEN}{token.jti}",
            kind="backend" if token.user_id is None else "access",
            client_id=token.client_id,
            user_id=token.user_id,
            aud=token.aud,
            scopes=token.scopes,
            created_at=token.issued_at,
            expires_at=token.expires_at,
        )


@dataclass(frozen=True, slots=True)
class GrantFilter:
    """Which grants to revoke.

    Exactly one of these forms is allowed:

    - ``grant_id`` alone: one grant;
    - ``user_id``, optionally with ``client_id``: a user's grants;
    - ``client_id`` alone: every grant of a client.

    Raises:
        InvalidGrantFilter: For any other combination, or an empty value.
    """

    grant_id: str | None = None
    user_id: str | None = None
    client_id: str | None = None

    def __post_init__(self) -> None:
        values = (self.grant_id, self.user_id, self.client_id)
        if any(v == "" for v in values):
            msg = "filter values must not be empty"
            raise InvalidGrantFilter(msg)
        if self.grant_id is not None and (self.user_id or self.client_id):
            msg = "grant_id cannot be combined with user_id or client_id"
            raise InvalidGrantFilter(msg)
        if not any(values):
            msg = "give grant_id, user_id or client_id"
            raise InvalidGrantFilter(msg)


class GrantAdministration:
    """Lists and revokes grants for administrators (framework-free).

    Every revocation runs in one unit of work and is visible to introspection on every instance
    at once (FR-018, SC-008a).

    Args:
        sessions: The storage.
        events: Receive a ``GRANTS_REVOKED`` event per call (FR-019).
        clock: The time source.
    """

    def __init__(
        self,
        *,
        sessions: SessionProvider,
        events: Sequence[AuthorizationEventListener] = (),
        clock: Clock | None = None,
    ) -> None:
        self._sessions = sessions
        self._events = tuple(events)
        self._clock = clock or SystemClock()

    async def list_grants(self, *, user_id: str, client_id: str | None = None) -> list[GrantView]:
        """Return a user's active grants, oldest first (FR-018b)."""
        now = self._clock.now()
        async with self._sessions() as uow:
            families = await uow.refresh_tokens.list_active_families(
                user_id=user_id, client_id=client_id, now=now
            )
            tokens = await uow.access_tokens.list_standalone_active(
                user_id=user_id, client_id=client_id, now=now
            )
        views = [GrantView.of_family(f) for f in families] + [GrantView.of_token(t) for t in tokens]
        return sorted(views, key=lambda g: (g.created_at, g.id))

    async def revoke(self, grants: GrantFilter, *, actor: str | None) -> int:
        """Revoke the matching grants and their remembered consent (FR-018a).

        Returns:
            How many grants were revoked (already revoked or expired ones are not counted).

        Raises:
            GrantNotFound: If ``grants.grant_id`` is malformed or unknown.
        """
        now = self._clock.now()
        user_id: str | None
        client_id: str | None
        async with self._sessions() as uow:
            if grants.grant_id is not None:
                count, user_id, client_id = await self._revoke_one(uow, grants.grant_id, now)
            else:
                user_id, client_id = grants.user_id, grants.client_id
                count = await self._revoke_many(uow, user_id, client_id, now)
        details: dict[str, JsonValue] = {"by": "admin", "actor": actor}
        if grants.user_id is not None:
            details["user_id"] = grants.user_id
        if grants.client_id is not None:
            details["client_id"] = grants.client_id
        details["count"] = count
        await dispatch(
            self._events,
            AuthorizationEvent(
                AuthorizationEventType.GRANTS_REVOKED,
                client_id or "",
                now,
                user_id=user_id,
                details=details,
            ),
        )
        return count

    @staticmethod
    async def _revoke_many(
        uow: UnitOfWork, user_id: str | None, client_id: str | None, now: datetime
    ) -> int:
        families = await uow.refresh_tokens.revoke_families(
            user_id=user_id, client_id=client_id, now=now
        )
        for family_id in families:
            await uow.access_tokens.revoke_by_family(family_id, now)
        tokens = await uow.access_tokens.revoke_standalone(
            user_id=user_id, client_id=client_id, now=now
        )
        if user_id is not None:
            await uow.consents.delete(user_id, client_id)
        else:
            assert client_id is not None  # noqa: S101 - GrantFilter guarantees a filter
            await uow.consents.delete_for_client(client_id)
        return len(families) + tokens

    @staticmethod
    async def _revoke_one(
        uow: UnitOfWork, grant_id: str, now: datetime
    ) -> tuple[int, str | None, str]:
        """Revoke one grant; return the count, its user and its client."""
        if grant_id.startswith(_FAMILY):
            try:
                family_id = UUID(grant_id.removeprefix(_FAMILY))
            except ValueError:
                raise GrantNotFound from None
            family = await uow.refresh_tokens.get_family(family_id)
            if family is None:
                raise GrantNotFound
            revoked = await uow.refresh_tokens.revoke_family(family_id, now)
            await uow.access_tokens.revoke_by_family(family_id, now)
            await uow.consents.delete(family.user_id, family.client_id)
            return int(revoked), family.user_id, family.client_id
        if grant_id.startswith(_TOKEN):
            token = await uow.access_tokens.get(grant_id.removeprefix(_TOKEN))
            if token is not None and token.refresh_family_id is None:
                revoked = await uow.access_tokens.revoke(token.jti, now)
                if token.user_id is not None:
                    await uow.consents.delete(token.user_id, token.client_id)
                return int(revoked), token.user_id, token.client_id
        raise GrantNotFound
