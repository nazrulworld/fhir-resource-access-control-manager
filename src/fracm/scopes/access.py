"""Decide whether a granted scope set permits a FHIR interaction (FR-010 to FR-013).

Example:
    >>> from fracm.scopes import parse_scopes, check_access, Interaction, ScopeContext
    >>> granted = parse_scopes("patient/Observation.c")
    >>> check_access(granted, context=ScopeContext.PATIENT,
    ...              interaction=Interaction.READ, resource_type="Observation").outcome
    <AccessOutcome.DENY: 'deny'>
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType
from typing import TYPE_CHECKING, Final

from fracm.scopes.model import Constraint, Permission, ResourceScope, ScopeContext

if TYPE_CHECKING:
    from collections.abc import Mapping

    from fracm.scopes.scope_set import ScopeSet

__all__ = ["AccessDecision", "AccessOutcome", "Interaction", "check_access"]


class Interaction(StrEnum):
    """FHIR RESTful interactions, plus the request kinds that scopes cannot decide."""

    READ = "read"
    VREAD = "vread"
    HISTORY_INSTANCE = "history-instance"
    HISTORY_TYPE = "history-type"
    HISTORY_SYSTEM = "history-system"
    SEARCH_TYPE = "search-type"
    SEARCH_SYSTEM = "search-system"
    CREATE = "create"
    UPDATE = "update"
    PATCH = "patch"
    DELETE = "delete"
    OPERATION = "operation"
    BATCH = "batch"
    TRANSACTION = "transaction"


class AccessOutcome(StrEnum):
    """The result of an access check."""

    DENY = "deny"
    ALLOW = "allow"
    ALLOW_WITH_CONSTRAINTS = "allow-with-constraints"
    """Allowed only if the request or its results satisfy one of the ``alternatives``."""
    NOT_DETERMINABLE = "not-determinable"
    """Scopes alone cannot decide (operations, batch, transaction). Apply integrator policy."""


_REQUIRED: Final[Mapping[Interaction, Permission | None]] = MappingProxyType(
    {
        Interaction.CREATE: Permission.C,
        Interaction.READ: Permission.R,
        Interaction.VREAD: Permission.R,
        Interaction.HISTORY_INSTANCE: Permission.R,
        Interaction.UPDATE: Permission.U,
        Interaction.PATCH: Permission.U,
        Interaction.DELETE: Permission.D,
        Interaction.SEARCH_TYPE: Permission.S,
        Interaction.SEARCH_SYSTEM: Permission.S,
        Interaction.HISTORY_TYPE: Permission.S,
        Interaction.HISTORY_SYSTEM: Permission.S,
        Interaction.OPERATION: None,
        Interaction.BATCH: None,
        Interaction.TRANSACTION: None,
    }
)
"""Interaction → required permission (FR-011)."""

_SYSTEM_LEVEL: Final = frozenset({Interaction.SEARCH_SYSTEM, Interaction.HISTORY_SYSTEM})


@dataclass(frozen=True, slots=True)
class AccessDecision:
    """The outcome of :func:`check_access`.

    Attributes:
        outcome: What was decided.
        alternatives: For ``ALLOW_WITH_CONSTRAINTS`` only, the constraint sets that can each
            satisfy the request (an OR of ANDs), sorted deterministically.
        matched: The granted scopes that justify the decision.
    """

    outcome: AccessOutcome
    alternatives: tuple[frozenset[Constraint], ...] = ()
    matched: tuple[ResourceScope, ...] = ()

    def __bool__(self) -> bool:
        return self.outcome in {AccessOutcome.ALLOW, AccessOutcome.ALLOW_WITH_CONSTRAINTS}


def _constraint_key(constraints: frozenset[Constraint]) -> tuple[Constraint, ...]:
    return tuple(sorted(constraints))


def _minimal_alternatives(
    sets: set[frozenset[Constraint]],
) -> tuple[frozenset[Constraint], ...]:
    """Remove constraint sets that are supersets of another set.

    A superset is narrower, so it is redundant in an OR.
    """
    minimal = [s for s in sets if not any(other < s for other in sets)]
    return tuple(sorted(minimal, key=_constraint_key))


def check_access(
    granted: ScopeSet,
    *,
    context: ScopeContext,
    interaction: Interaction,
    resource_type: str | None,
) -> AccessDecision:
    """Decide whether ``granted`` permits ``interaction`` on ``resource_type`` in ``context``.

    Args:
        granted: The scopes granted to the access token.
        context: The access context of the request (patient, user or system).
        interaction: The FHIR interaction requested.
        resource_type: The resource type. It must be None exactly for system-level search and
            history.

    Returns:
        The decision. ``bool(decision)`` is True for ALLOW and ALLOW_WITH_CONSTRAINTS.

    Raises:
        ValueError: If ``resource_type`` is None for a type-level interaction, or set for a
            system-level one.
    """
    required = _REQUIRED[interaction]
    if required is None:
        return AccessDecision(AccessOutcome.NOT_DETERMINABLE)

    system_level = interaction in _SYSTEM_LEVEL
    if system_level != (resource_type is None):
        msg = (
            "resource_type must be None for system-level interactions"
            if system_level
            else f"resource_type is required for {interaction}"
        )
        raise ValueError(msg)

    candidates = sorted(
        (
            s
            for s in granted.resource_scopes(context)
            if required in s.permissions
            and (s.is_wildcard or (not system_level and s.resource_type == resource_type))
        ),
        key=str,
    )
    if not candidates:
        return AccessDecision(AccessOutcome.DENY)

    unconstrained = tuple(s for s in candidates if not s.constraints)
    if unconstrained:
        return AccessDecision(AccessOutcome.ALLOW, matched=unconstrained)
    return AccessDecision(
        AccessOutcome.ALLOW_WITH_CONSTRAINTS,
        alternatives=_minimal_alternatives({s.constraints for s in candidates}),
        matched=tuple(candidates),
    )
