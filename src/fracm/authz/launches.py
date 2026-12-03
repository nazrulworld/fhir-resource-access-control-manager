"""EHR launches (research R8; app-launch.html#launch-app-ehr-launch).

The EHR creates a launch for a client, optionally bound to the signed-in EHR user, and passes
the opaque value to the app. The app sends it back with the ``launch`` scope. A launch value is
single-use, expires, is bound to its client, and **never authenticates anyone**: the user must
still have a session at the authorization server.
"""

from __future__ import annotations

import secrets
from dataclasses import dataclass, field
from datetime import timedelta
from typing import TYPE_CHECKING
from uuid import uuid4

from fracm.clients.secrets import token_digest
from fracm.context import LaunchContext
from fracm.errors import FracmError
from fracm.storage.ports import SystemClock
from fracm.storage.records import LaunchRecord

if TYPE_CHECKING:
    from datetime import datetime

    from fracm.authz.hooks import AuthenticatedUser, LaunchAuthorizer
    from fracm.clients.service import ClientService
    from fracm.config import AuthorizationServerSettings
    from fracm.storage.ports import Clock, SessionProvider

__all__ = ["IssuedLaunch", "LaunchError", "LaunchService"]


class LaunchError(FracmError):
    """A launch cannot be used.

    Attributes:
        error: ``invalid_request`` (unknown, expired, used or another client's launch) or
            ``access_denied`` (the signed-in user may not use it).
    """

    def __init__(self, error: str, description: str) -> None:
        super().__init__(f"{error}: {description}")
        self.error = error
        self.description = description


@dataclass(frozen=True, slots=True)
class IssuedLaunch:
    """A new launch. ``value`` is given to the app once and stored only as a digest."""

    value: str = field(repr=False)
    expires_at: datetime


class LaunchService:
    """Creates and consumes EHR launches."""

    def __init__(
        self,
        *,
        settings: AuthorizationServerSettings,
        sessions: SessionProvider,
        clients: ClientService,
        clock: Clock | None = None,
    ) -> None:
        self._ttl = timedelta(seconds=settings.session.launch_lifetime)
        self._sessions = sessions
        self._clients = clients
        self._clock = clock or SystemClock()

    async def create(
        self,
        client_id: str,
        context: LaunchContext,
        *,
        user_id: str | None = None,
        ttl: timedelta | None = None,
    ) -> IssuedLaunch:
        """Create a launch for an active client.

        Args:
            client_id: The app being launched.
            context: The context returned with the token.
            user_id: Bind the launch to this user; only they can complete it.
            ttl: The lifetime. Defaults to ``SessionSettings.launch_lifetime`` (5 minutes).

        Raises:
            ClientUnavailable: If the client is unknown or disabled.
        """
        await self._clients.get_active(client_id)
        now = self._clock.now()
        value = secrets.token_urlsafe(32)
        record = LaunchRecord(
            id=uuid4(),
            launch_digest=token_digest(value),
            client_id=client_id,
            context=context.to_json(),
            created_at=now,
            expires_at=now + (ttl or self._ttl),
            user_id=user_id,
        )
        async with self._sessions() as uow:
            await uow.launches.add(record)
        return IssuedLaunch(value, record.expires_at)

    async def consume(
        self,
        value: str,
        *,
        client_id: str,
        user: AuthenticatedUser,
        authorizer: LaunchAuthorizer,
    ) -> LaunchContext:
        """Use a launch once, after the user has authenticated (research R10 step 6).

        Raises:
            LaunchError: If the launch cannot be used by this client and user.
        """
        async with self._sessions() as uow:
            result = await uow.launches.consume_atomic(token_digest(value), self._clock.now())
        record = result.record
        if result.status != "ok" or record is None or record.client_id != client_id:
            msg = "the launch is invalid, expired or already used"
            raise LaunchError("invalid_request", msg)
        context = LaunchContext.model_validate(record.context)
        allowed = await authorizer.authorize(
            user=user, client_id=client_id, launch_user_id=record.user_id, context=context
        )
        if not allowed:
            raise LaunchError("access_denied", "the user may not use this launch")
        return context
