"""Authorization events for audit logging (data-model §2). Events never carry secrets."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from enum import StrEnum
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence
    from datetime import datetime

    from pydantic import JsonValue

__all__ = [
    "AuthorizationEvent",
    "AuthorizationEventListener",
    "AuthorizationEventType",
    "dispatch",
]

_log = logging.getLogger("fracm.authz")


class AuthorizationEventType(StrEnum):
    """The kinds of authorization event."""

    STARTED = "started"
    CONSENT_GIVEN = "consent-given"
    CONSENT_DENIED = "consent-denied"
    CODE_ISSUED = "code-issued"
    CODE_EXCHANGED = "code-exchanged"
    CODE_REPLAYED = "code-replayed"
    TOKEN_ISSUED = "token-issued"
    REFRESH_ROTATED = "refresh-rotated"
    REFRESH_REPLAYED = "refresh-replayed"
    TOKEN_INTROSPECTED = "token-introspected"
    """A resource server introspected a token (RFC 7662). ``client_id`` is the token's client
    when it is active and ``""`` otherwise; ``details`` names the resource server."""
    TOKEN_REVOKED = "token-revoked"
    """A client revoked one of its tokens (RFC 7009)."""
    GRANTS_REVOKED = "grants-revoked"
    """An administrator revoked grants in bulk."""


def _no_details() -> dict[str, JsonValue]:
    return {}


@dataclass(frozen=True, slots=True)
class AuthorizationEvent:
    """Something happened in the authorization flow."""

    type: AuthorizationEventType
    client_id: str
    occurred_at: datetime
    user_id: str | None = None
    details: Mapping[str, JsonValue] = field(default_factory=_no_details)


class AuthorizationEventListener(Protocol):
    """Receives authorization events after the change is committed."""

    async def on_event(self, event: AuthorizationEvent) -> None:
        """Handle an event. Exceptions are reported, but never undo the change."""
        ...


def _log_error(
    listener: AuthorizationEventListener, event: AuthorizationEvent, error: Exception
) -> None:
    _log.warning(
        "authorization event listener %s failed for %s event: %s",
        type(listener).__name__,
        event.type.value,
        error,
    )


async def dispatch(
    listeners: Sequence[AuthorizationEventListener],
    event: AuthorizationEvent,
    on_error: Callable[
        [AuthorizationEventListener, AuthorizationEvent, Exception], None
    ] = _log_error,
) -> None:
    """Deliver ``event`` to every listener, isolating listener failures."""
    for listener in listeners:
        try:
            await listener.on_event(event)
        except Exception as exc:
            on_error(listener, event, exc)
