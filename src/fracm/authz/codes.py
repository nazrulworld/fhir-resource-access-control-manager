"""Authorization codes: issued once, stored as digests, redeemed atomically (FR-013, R5)."""

from __future__ import annotations

import secrets
from datetime import timedelta
from typing import TYPE_CHECKING
from uuid import uuid4

from fracm.clients.secrets import token_digest
from fracm.scopes import render_scopes
from fracm.storage.records import AuthorizationCodeRecord

if TYPE_CHECKING:
    from uuid import UUID

    from fracm.authz.request import AuthorizationRequest
    from fracm.config import AuthorizationServerSettings
    from fracm.scopes import ScopeSet
    from fracm.storage.ports import Clock, SessionProvider
    from fracm.storage.records import AtomicResult, AuthSession
    from fracm.tokens import GrantContext

__all__ = ["CodeStore"]


class CodeStore:
    """Issues and redeems authorization codes (lifetime at most 60 s)."""

    def __init__(
        self, *, settings: AuthorizationServerSettings, sessions: SessionProvider, clock: Clock
    ) -> None:
        self._lifetime = timedelta(seconds=settings.tokens.code_lifetime)
        self._sessions = sessions
        self._clock = clock

    async def issue(
        self,
        request: AuthorizationRequest,
        *,
        session: AuthSession,
        scopes: ScopeSet,
        context: GrantContext,
    ) -> tuple[str, UUID]:
        """Store a new code bound to the client, redirect URI, PKCE challenge and audience."""
        now = self._clock.now()
        code = secrets.token_urlsafe(32)
        record = AuthorizationCodeRecord(
            id=uuid4(),
            code_digest=token_digest(code),
            client_id=request.client_id,
            redirect_uri=request.redirect_uri,
            code_challenge=request.code_challenge,
            aud=request.aud,
            scopes=render_scopes(scopes),
            context=context.to_json(),
            user_id=session.user_id,
            session_id=session.id,
            auth_time=session.auth_time,
            created_at=now,
            expires_at=now + self._lifetime,
            requested_syntax=None
            if scopes.requested_syntax is None
            else scopes.requested_syntax.value,
            nonce=request.nonce,
        )
        async with self._sessions() as uow:
            await uow.codes.add(record)
        return code, record.id

    async def redeem(self, code: str) -> AtomicResult[AuthorizationCodeRecord]:
        """Mark the code used, exactly once."""
        async with self._sessions() as uow:
            return await uow.codes.redeem_atomic(token_digest(code), self._clock.now())
