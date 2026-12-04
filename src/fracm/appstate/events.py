"""Audit events of App State, **experimental** (feature 006 FR-017, data-model.md §7).

Events never carry extension values, subject ids, token values, ``jti`` values or digests.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from collections.abc import Sequence
    from datetime import datetime

__all__ = ["AppStateEvent", "AppStateEventListener", "AppStateEventType", "dispatch"]

_log = logging.getLogger("fracm.appstate")


class AppStateEventType(StrEnum):
    """What happened, **experimental**."""

    CREATED = "created"
    UPDATED = "updated"
    DELETED = "deleted"
    SEARCHED = "searched"
    REFUSED = "refused"


@dataclass(frozen=True, slots=True)
class AppStateEvent:
    """One App State request outcome, **experimental** (FR-017).

    Attributes:
        type: The outcome.
        occurred_at: When it happened.
        client_id: The token's client, when the token was valid.
        user: The token's subject (``sub``), when the token was valid.
        interaction: ``create``, ``update``, ``delete`` or ``search``.
        code: The state code ``system|code``, when known.
        subject_type: The subject's resource type (never its id), when there is a subject.
        context: ``patient``, ``user`` or ``global``, when decided.
        reason: A fixed reason code for refusals.
    """

    type: AppStateEventType
    occurred_at: datetime
    interaction: str
    client_id: str | None = None
    user: str | None = None
    code: str | None = None
    subject_type: str | None = None
    context: str | None = None
    reason: str | None = None


class AppStateEventListener(Protocol):
    """Receives App State events, **experimental**, for example to write an audit log."""

    async def on_event(self, event: AppStateEvent) -> None:
        """Handle an event. Exceptions are logged and never change the outcome."""
        ...


async def dispatch(listeners: Sequence[AppStateEventListener], event: AppStateEvent) -> None:
    """Deliver ``event`` to every listener, isolating listener failures (experimental)."""
    for listener in listeners:
        try:
            await listener.on_event(event)
        except Exception as exc:
            _log.warning(
                "app state event listener %s failed for %s event: %s",
                type(listener).__name__,
                event.type.value,
                type(exc).__name__,
            )
