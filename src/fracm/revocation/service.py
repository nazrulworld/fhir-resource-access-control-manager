"""Client-initiated token revocation (RFC 7009 §2; FR-013 to FR-017; research R10)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal

from fracm.authz.events import AuthorizationEvent, AuthorizationEventType, dispatch
from fracm.storage.ports import SystemClock
from fracm.tokens.inspection import InspectedAccessToken

if TYPE_CHECKING:
    from collections.abc import Sequence

    from fracm.authz.events import AuthorizationEventListener
    from fracm.clients.model import Client
    from fracm.storage.ports import Clock
    from fracm.tokens import TokenService
    from fracm.tokens.inspection import TokenInspector

__all__ = ["RevocationService"]


class RevocationService:
    """Lets a client end its own tokens (framework-free).

    Revoking a refresh token ends its whole grant: every refresh token of the family and every
    access token issued from it (FR-014). Revoking an access token ends that token only
    (FR-015). Nothing about the outcome is returned, so callers cannot learn whether a token
    exists or whose it is (RFC 7009 §2.2; SC-006).

    Args:
        inspector: Recognises this server's tokens.
        tokens: Performs the revocation.
        events: Receive a ``TOKEN_REVOKED`` event when something was revoked (FR-019).
        clock: The time source for events.
    """

    def __init__(
        self,
        *,
        inspector: TokenInspector,
        tokens: TokenService,
        events: Sequence[AuthorizationEventListener] = (),
        clock: Clock | None = None,
    ) -> None:
        self._inspector = inspector
        self._tokens = tokens
        self._events = tuple(events)
        self._clock = clock or SystemClock()

    async def revoke(self, token: str, *, hint: str | None, client: Client) -> None:
        """Revoke ``token`` if it is one of ``client``'s; otherwise do nothing.

        Unknown, expired, already revoked or foreign tokens, ID tokens and authorization codes
        are all silently ignored (RFC 7009 §2.1, §2.2). ``hint`` is only a hint.
        """
        found = await self._inspector.inspect(token, hint=hint)
        if found is None:
            return
        kind: Literal["access", "refresh"]
        if isinstance(found, InspectedAccessToken):
            if found.record.client_id != client.client_id:
                return
            kind = "access"
            changed = await self._tokens.revoke_access_token(found.record.jti)
        else:
            if found.family.client_id != client.client_id:
                return
            kind = "refresh"
            changed = await self._tokens.revoke_grant(found.family.id)
        if changed:
            await dispatch(
                self._events,
                AuthorizationEvent(
                    AuthorizationEventType.TOKEN_REVOKED,
                    client.client_id,
                    self._clock.now(),
                    details={"kind": kind, "by": "client"},
                ),
            )
