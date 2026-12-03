"""Audit events of the guard (FR-018; research R12). Events never carry token values."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from collections.abc import Sequence
    from datetime import datetime

    from fracm.guard.errors import ReasonCode

__all__ = ["GuardEvent", "GuardEventListener", "GuardEventType", "dispatch"]

_log = logging.getLogger("fracm.guard")


class GuardEventType(StrEnum):
    """What the guard decided."""

    ALLOWED = "allowed"
    REFUSED = "refused"
    TOKEN_REJECTED = "token-rejected"
    UNAVAILABLE = "unavailable"
    CONSTRAINT_NOT_APPLIED = "constraint-not-applied"


@dataclass(frozen=True, slots=True)
class GuardEvent:
    """One decision of the guard.

    Attributes:
        type: The decision.
        base_url: The FHIR base URL the request targeted.
        occurred_at: When it was decided.
        client_id: The token's client, when the token was valid.
        user: The ``fhirUser``, or the subject for user tokens, when known.
        interaction: The FHIR interaction, when the request was parsed.
        resource_type: The resource type, when there is one.
        reason: Why the request was refused, when it was.
    """

    type: GuardEventType
    base_url: str
    occurred_at: datetime
    client_id: str | None = None
    user: str | None = None
    interaction: str | None = None
    resource_type: str | None = None
    reason: ReasonCode | None = None


class GuardEventListener(Protocol):
    """Receives guard events, for example to write an audit log."""

    async def on_event(self, event: GuardEvent) -> None:
        """Handle an event. Exceptions are logged and never change the decision."""
        ...


async def dispatch(listeners: Sequence[GuardEventListener], event: GuardEvent) -> None:
    """Deliver ``event`` to every listener, isolating listener failures."""
    for listener in listeners:
        try:
            await listener.on_event(event)
        except Exception as exc:
            _log.warning(
                "guard event listener %s failed for %s event: %s",
                type(listener).__name__,
                event.type.value,
                exc,
            )
