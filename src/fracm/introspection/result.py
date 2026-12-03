"""The introspection response body (RFC 7662 §2.2; data-model.md §5)."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from collections.abc import Mapping

    from pydantic import JsonValue

__all__ = ["INACTIVE", "INACTIVE_BODY", "IntrospectionResult"]

INACTIVE_BODY: Final = b'{"active":false}'
"""The one body sent for every inactive token, whatever the reason (SC-005)."""


def _no_claims() -> Mapping[str, JsonValue]:
    return MappingProxyType({})


@dataclass(frozen=True, slots=True)
class IntrospectionResult:
    """What a resource server learns about a token.

    Attributes:
        active: Whether the token is currently usable.
        claims: The full response members, starting with ``active``. Empty when inactive, so
            an inactive answer never carries more information (RFC 7662 §2.2).
    """

    active: bool
    claims: Mapping[str, JsonValue] = field(default_factory=_no_claims)

    def to_body(self) -> bytes:
        """Return the JSON response body. Inactive results are always :data:`INACTIVE_BODY`."""
        if not self.active:
            return INACTIVE_BODY
        return json.dumps(dict(self.claims), separators=(",", ":")).encode()


INACTIVE: Final = IntrospectionResult(active=False)
