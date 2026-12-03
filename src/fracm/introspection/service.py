"""Token introspection for resource servers (RFC 7662; token-introspection.html; R8)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from fracm.authz.events import AuthorizationEvent, AuthorizationEventType, dispatch
from fracm.introspection.result import INACTIVE, IntrospectionResult
from fracm.scopes import IdentityScopeName, parse_scopes
from fracm.tokens.inspection import InspectedAccessToken, TokenInspector
from fracm.tokens.model import STORED_SCOPES, GrantContext

if TYPE_CHECKING:
    from collections.abc import Sequence
    from datetime import datetime

    from pydantic import JsonValue

    from fracm.authz.events import AuthorizationEventListener
    from fracm.config import AuthorizationServerSettings
    from fracm.resource_servers import ResourceServer
    from fracm.storage.ports import Clock
    from fracm.tokens.inspection import InspectedRefreshToken

__all__ = ["IntrospectionService"]


def _ts(value: datetime) -> int:
    return int(value.timestamp())


class IntrospectionService:
    """Answers "is this token active, and what does it allow?" (framework-free).

    Args:
        settings: The server settings (``issuer`` is reported as ``iss``).
        inspector: Recognises this server's tokens.
        events: Receive a ``TOKEN_INTROSPECTED`` event per call (FR-019).
        clock: The time source. Defaults to the inspector's clock.
    """

    def __init__(
        self,
        *,
        settings: AuthorizationServerSettings,
        inspector: TokenInspector,
        events: Sequence[AuthorizationEventListener] = (),
        clock: Clock | None = None,
    ) -> None:
        self._issuer = str(settings.issuer)
        self._inspector = inspector
        self._events = tuple(events)
        self._clock = clock or inspector.clock

    async def introspect(
        self, token: str, *, hint: str | None, caller: ResourceServer
    ) -> IntrospectionResult:
        """Describe ``token`` to ``caller`` (RFC 7662 §2.2).

        The result is :data:`~fracm.introspection.INACTIVE` unless the token is one of this
        server's, currently active (FR-010, FR-011), and issued for one of the caller's FHIR
        servers (FR-008a).
        """
        now = self._clock.now()
        found = await self._inspector.inspect(token, hint=hint)
        result = INACTIVE
        if found is not None and found.is_active(now):
            aud = found.record.aud if isinstance(found, InspectedAccessToken) else found.family.aud
            if aud in caller.fhir_base_urls:
                result = (
                    self._access(found)
                    if isinstance(found, InspectedAccessToken)
                    else self._refresh(found)
                )
        if self._events:
            client_id = result.claims.get("client_id", "")
            await dispatch(
                self._events,
                AuthorizationEvent(
                    AuthorizationEventType.TOKEN_INTROSPECTED,
                    client_id if isinstance(client_id, str) else "",
                    now,
                    details={"resource_server_id": caller.id, "active": result.active},
                ),
            )
        return result

    def _access(self, found: InspectedAccessToken) -> IntrospectionResult:
        record = found.record
        context = GrantContext.from_json(record.context)
        # Context first, so that launch-context extensions can never override a standard member.
        claims: dict[str, JsonValue] = {"active": True, **context.launch.to_token_response()}
        claims |= {
            "active": True,
            "scope": record.scopes,
            "client_id": record.client_id,
            "exp": _ts(record.expires_at),
            "iat": _ts(record.issued_at),
            "iss": self._issuer,
            "aud": record.aud,
            "sub": record.user_id or record.client_id,
            "token_type": "Bearer",
        }
        granted = parse_scopes(record.scopes, options=STORED_SCOPES)
        if context.fhir_user is not None and granted.has_identity(IdentityScopeName.FHIR_USER):
            claims["fhirUser"] = context.fhir_user
        return IntrospectionResult(active=True, claims=claims)

    def _refresh(self, found: InspectedRefreshToken) -> IntrospectionResult:
        family = found.family
        claims: dict[str, JsonValue] = {
            "active": True,
            "scope": family.scopes,
            "client_id": family.client_id,
            "exp": _ts(found.expires_at()),
            "iat": _ts(found.token.issued_at),
            "iss": self._issuer,
            "aud": family.aud,
            "sub": family.user_id,
        }
        return IntrospectionResult(active=True, claims=claims)
