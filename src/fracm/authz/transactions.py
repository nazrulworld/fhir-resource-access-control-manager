"""Authorization transactions: one in-progress authorization per browser tab (research R6)."""

from __future__ import annotations

import secrets
from dataclasses import replace
from datetime import timedelta
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

from fracm.clients.secrets import token_digest
from fracm.storage.records import TransactionRecord

if TYPE_CHECKING:
    from fracm.authz.request import AuthorizationRequest
    from fracm.config import AuthorizationServerSettings
    from fracm.storage.ports import Clock, SessionProvider

__all__ = ["TransactionStore", "new_browser_secret"]


def new_browser_secret() -> str:
    """Return a new browser-binding secret (the transaction cookie value)."""
    return secrets.token_urlsafe(32)


class TransactionStore:
    """Stores transactions bound to a browser through the transaction cookie's digest."""

    def __init__(
        self, *, settings: AuthorizationServerSettings, sessions: SessionProvider, clock: Clock
    ) -> None:
        self._lifetime = timedelta(seconds=settings.session.transaction_lifetime)
        self._sessions = sessions
        self._clock = clock

    async def create(self, request: AuthorizationRequest, browser_secret: str) -> TransactionRecord:
        """Store a new pending transaction."""
        now = self._clock.now()
        tx = TransactionRecord(
            id=uuid4(),
            browser_digest=token_digest(browser_secret),
            client_id=request.client_id,
            request=request.to_json(),
            status="pending",
            created_at=now,
            expires_at=now + self._lifetime,
        )
        async with self._sessions() as uow:
            await uow.transactions.purge_expired(now)
            await uow.transactions.add(tx)
        return tx

    async def load(self, tx_id: str, browser_secret: str | None) -> TransactionRecord | None:
        """Return the unexpired transaction if this browser owns it."""
        try:
            key = UUID(tx_id)
        except ValueError:
            return None
        async with self._sessions() as uow:
            tx = await uow.transactions.get(key)
        if (
            tx is None
            or browser_secret is None
            or tx.expires_at <= self._clock.now()
            or not secrets.compare_digest(tx.browser_digest, token_digest(browser_secret))
        ):
            return None
        return tx

    async def save(self, tx: TransactionRecord, **changes: object) -> TransactionRecord:
        """Store changes to a transaction and return the new record."""
        updated = replace(tx, **changes)  # type: ignore[arg-type]
        async with self._sessions() as uow:
            await uow.transactions.update(updated)
        return updated

    async def finish(self, tx: TransactionRecord) -> None:
        """Delete a finished transaction."""
        async with self._sessions() as uow:
            await uow.transactions.delete(tx.id)
