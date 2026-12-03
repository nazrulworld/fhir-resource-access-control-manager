"""Integrator policies for decisions scopes cannot make (FR-009, FR-010, FR-014; research R10).

Defaults fail closed: operations, batches, transactions, system-level interactions and
requests allowed only by ``user/`` scopes are refused until the integrator supplies a policy.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from fracm.guard.context import RequiredConstraint
    from fracm.guard.request import FhirRequest
    from fracm.guard.validation import ValidatedToken

__all__ = [
    "ALLOW",
    "REFUSE",
    "AllowAll",
    "OperationPolicy",
    "PolicyDecision",
    "RefuseAll",
    "SharedResourcePolicy",
    "UserAccessPolicy",
]


@dataclass(frozen=True, slots=True)
class PolicyDecision:
    """A policy's answer.

    Attributes:
        allowed: Whether the request may proceed.
        required: Further constraints the FHIR server must apply when it does.
    """

    allowed: bool
    required: tuple[RequiredConstraint, ...] = ()


ALLOW = PolicyDecision(allowed=True)
REFUSE = PolicyDecision(allowed=False)


class OperationPolicy(Protocol):
    """Decides operations, batches, transactions and system-level search or history (FR-009)."""

    async def decide(self, request: FhirRequest, token: ValidatedToken) -> PolicyDecision:
        """Return whether the request may proceed."""
        ...


class UserAccessPolicy(Protocol):
    """Confirms requests allowed only by ``user/`` scopes against the user's own rights (FR-010)."""

    async def decide(self, request: FhirRequest, token: ValidatedToken) -> PolicyDecision:
        """Return whether the user may make this request."""
        ...


class SharedResourcePolicy(Protocol):
    """Further restricts reads of explicitly granted shared types under ``patient/`` scopes."""

    async def decide(self, request: FhirRequest, token: ValidatedToken) -> PolicyDecision:
        """Return whether this shared resource type may be read."""
        ...


class RefuseAll:
    """Refuses everything: the fail-closed default of operation and user-access policies."""

    async def decide(self, request: FhirRequest, token: ValidatedToken) -> PolicyDecision:
        """Return :data:`REFUSE`."""
        del request, token
        return REFUSE


class AllowAll:
    """Allows everything: the default shared-resource policy (the scope already names the type)."""

    async def decide(self, request: FhirRequest, token: ValidatedToken) -> PolicyDecision:
        """Return :data:`ALLOW`."""
        del request, token
        return ALLOW
