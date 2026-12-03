"""Remembered consent and the default consent policy (FR-025, research R9)."""

from __future__ import annotations

from datetime import timedelta
from typing import TYPE_CHECKING

from fracm.authz.hooks import ConsentDecision, ConsentOutcome
from fracm.scopes import parse_scopes, render_scopes
from fracm.storage.records import ConsentRecord
from fracm.tokens.model import STORED_SCOPES

if TYPE_CHECKING:
    from fracm.authz.hooks import AuthenticatedUser
    from fracm.clients.model import Client
    from fracm.config import AuthorizationServerSettings
    from fracm.scopes import ScopeSet
    from fracm.storage.ports import Clock, SessionProvider

__all__ = ["ConsentService", "DefaultConsentPolicy"]


class DefaultConsentPolicy:
    """The default consent policy (research R9).

    - A client an administrator marked ``pre_authorized`` is approved without asking.
    - Remembered consent that covers the request is approved without asking.
    - Otherwise the user is asked.
    """

    async def decide(
        self,
        *,
        user: AuthenticatedUser,
        client: Client,
        scopes: ScopeSet,
        remembered: ScopeSet | None,
    ) -> ConsentDecision:
        """Return APPROVE for pre-authorized clients and covered requests, otherwise ASK."""
        del user
        if client.pre_authorized:
            return ConsentDecision(ConsentOutcome.APPROVE)
        if remembered is not None and len(scopes) > 0 and remembered.covers(scopes):
            return ConsentDecision(ConsentOutcome.APPROVE)
        return ConsentDecision(ConsentOutcome.ASK)


class ConsentService:
    """Stores, looks up and revokes remembered consent."""

    def __init__(
        self, *, settings: AuthorizationServerSettings, sessions: SessionProvider, clock: Clock
    ) -> None:
        self._lifetime = timedelta(seconds=settings.session.consent_lifetime)
        self._sessions = sessions
        self._clock = clock

    async def remembered(self, user_id: str, client_id: str) -> ScopeSet | None:
        """Return the unexpired remembered scopes, or None."""
        async with self._sessions() as uow:
            record = await uow.consents.get(user_id, client_id)
        if record is None or record.expires_at <= self._clock.now():
            return None
        return parse_scopes(record.scopes, options=STORED_SCOPES)

    async def remember(self, user_id: str, client_id: str, scopes: ScopeSet) -> None:
        """Replace the remembered consent of the user for the client."""
        now = self._clock.now()
        async with self._sessions() as uow:
            await uow.consents.put(
                ConsentRecord(user_id, client_id, render_scopes(scopes), now, now + self._lifetime)
            )

    async def revoke(self, user_id: str, client_id: str | None = None) -> int:
        """Forget one or all of a user's consents; return how many were removed."""
        async with self._sessions() as uow:
            return await uow.consents.delete(user_id, client_id)
