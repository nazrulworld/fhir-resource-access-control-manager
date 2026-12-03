"""Authorization sessions: who is signed in at the authorization server (research R6)."""

from __future__ import annotations

import secrets
from dataclasses import dataclass, replace
from datetime import timedelta
from typing import TYPE_CHECKING
from uuid import uuid4

from fracm.clients.secrets import token_digest
from fracm.storage.records import AuthSession

if TYPE_CHECKING:
    from datetime import datetime
    from uuid import UUID

    from fracm.authz.hooks import AuthenticatedUser
    from fracm.config import AuthorizationServerSettings
    from fracm.storage.ports import Clock, SessionProvider

__all__ = ["CookieNames", "SessionManager", "cookie_names"]


@dataclass(frozen=True, slots=True)
class CookieNames:
    """The cookie names in use (``__Host-`` prefixed unless in http loopback development)."""

    session: str
    browser: str


def cookie_names(settings: AuthorizationServerSettings) -> CookieNames:
    """Return the cookie names for these settings."""
    prefix = "__Host-" if settings.cookie_secure else ""
    return CookieNames(session=f"{prefix}fracm_session", browser=f"{prefix}fracm_tx")


class SessionManager:
    """Creates, resolves and ends authorization sessions. Only cookie digests are stored."""

    def __init__(
        self, *, settings: AuthorizationServerSettings, sessions: SessionProvider, clock: Clock
    ) -> None:
        self._settings = settings.session
        self._sessions = sessions
        self._clock = clock

    async def create(self, user: AuthenticatedUser) -> tuple[str, AuthSession]:
        """Start a session for ``user``; return the cookie value and the record."""
        now = self._clock.now()
        secret = secrets.token_urlsafe(32)
        session = AuthSession(
            id=uuid4(),
            session_digest=token_digest(secret),
            user_id=user.id,
            auth_time=user.auth_time,
            amr=user.amr,
            created_at=now,
            last_seen=now,
            idle_expires_at=now + timedelta(seconds=self._settings.idle_timeout),
            expires_at=now + timedelta(seconds=self._settings.absolute_timeout),
        )
        async with self._sessions() as uow:
            await uow.auth_sessions.add(session)
        return secret, session

    async def resolve(self, cookie: str | None) -> AuthSession | None:
        """Return the active session of this cookie and extend its idle expiry."""
        if not cookie:
            return None
        now = self._clock.now()
        idle = now + timedelta(seconds=self._settings.idle_timeout)
        async with self._sessions() as uow:
            session = await uow.auth_sessions.find_active(token_digest(cookie), now)
            if session is None:
                return None
            await uow.auth_sessions.touch(session.id, now, idle)
        return replace(session, last_seen=now, idle_expires_at=idle)

    async def end(self, session_id: UUID) -> bool:
        """End a session."""
        async with self._sessions() as uow:
            return await uow.auth_sessions.end(session_id, self._clock.now())

    def too_old(self, session: AuthSession, max_age: int | None, now: datetime) -> bool:
        """Return whether the authentication is older than ``max_age`` seconds (OIDC)."""
        return max_age is not None and (now - session.auth_time) > timedelta(seconds=max_age)
