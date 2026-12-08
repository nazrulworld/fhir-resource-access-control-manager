"""Events of user-access brands (feature 008 research R13).

Events never carry brand values: publication failures list rule codes and paths only, and data
changes name the entity kind, ids and the administrator.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal, Protocol, TypeAlias

if TYPE_CHECKING:
    from collections.abc import Sequence

    from fracm.brands.model import BrandIssue

__all__ = [
    "BrandDataChanged",
    "BrandEvent",
    "BrandEventListener",
    "BrandPublicationFailed",
    "BrandPublished",
    "dispatch",
]

_log = logging.getLogger("fracm.brands")


@dataclass(frozen=True, slots=True)
class BrandPublished:
    """A new snapshot of every bundle was published.

    Attributes:
        generation: The publisher generation (1 for the first publication).
        bundle_ids: The bundles in the snapshot.
    """

    generation: int
    bundle_ids: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class BrandPublicationFailed:
    """Stored brand data is invalid; the previous snapshot (if any) stays published.

    Attributes:
        issues: The rule errors (codes and paths; messages are fixed texts).
    """

    issues: tuple[BrandIssue, ...]


@dataclass(frozen=True, slots=True)
class BrandDataChanged:
    """An administrator changed brand data through :class:`fracm.brands.BrandService`.

    Attributes:
        kind: The entity kind.
        bundle_id: The bundle, for bundles, brands and endpoints and the link's bundle.
        entity_id: The entity id (a link's FHIR base URL).
        action: What happened.
        admin: The administrator, when known.
    """

    kind: Literal["bundle", "brand", "endpoint", "link"]
    bundle_id: str | None
    entity_id: str
    action: Literal["created", "updated", "deleted"]
    admin: str | None


BrandEvent: TypeAlias = BrandPublished | BrandPublicationFailed | BrandDataChanged
"""Every brand event."""


class BrandEventListener(Protocol):
    """Receives brand events, for example to audit administrative changes."""

    async def __call__(self, event: BrandEvent) -> None:
        """Handle an event. Exceptions are logged and never change the outcome."""
        ...


async def dispatch(listeners: Sequence[BrandEventListener], event: BrandEvent) -> None:
    """Deliver ``event`` to every listener, isolating listener failures."""
    for listener in listeners:
        try:
            await listener(event)
        except Exception as exc:
            _log.warning(
                "brand event listener %s failed for %s: %s",
                type(listener).__name__,
                type(event).__name__,
                type(exc).__name__,
            )
