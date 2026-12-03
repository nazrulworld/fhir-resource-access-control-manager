"""What an allowed request carries to the FHIR server (data-model.md §4-§5; research R9).

The guard decides what the request and the token determine. What depends on stored data is
handed to the FHIR server as **required constraints**. The server declares which kinds it
enforces (:class:`EnforcementCapabilities`) and acknowledges each one it applied; the middleware
replaces the response with an error when one was not acknowledged.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Final, TypeAlias

from fracm.errors import FracmError

if TYPE_CHECKING:
    from collections.abc import Mapping
    from datetime import datetime

    from fracm.context import FhirContextItem
    from fracm.guard.request import FhirRequest
    from fracm.scopes import Constraint, ScopeSet

__all__ = [
    "SCOPE_KEY",
    "AccessContext",
    "EnforcementCapabilities",
    "GuardNotRun",
    "PatientMembership",
    "RequiredConstraint",
    "SearchConstraint",
    "access_context",
]

SCOPE_KEY: Final = "fracm.guard"
"""The ASGI scope key holding the :class:`AccessContext` of an allowed request."""


@dataclass(frozen=True, slots=True)
class PatientMembership:
    """The resource read, changed, deleted or included must belong to ``patient_id``.

    Membership is the FHIR Patient compartment of the endpoint's FHIR version
    (:func:`fracm.fhir.patient_compartment`).
    """

    patient_id: str
    resource_type: str


@dataclass(frozen=True, slots=True)
class SearchConstraint:
    """Resources of ``resource_type`` must match at least one alternative (granular scopes).

    Each alternative is a set of search-parameter constraints that must all hold.
    """

    resource_type: str
    alternatives: tuple[frozenset[Constraint], ...]


RequiredConstraint: TypeAlias = PatientMembership | SearchConstraint
"""A condition on stored data that the FHIR server must apply."""


@dataclass(frozen=True, slots=True)
class EnforcementCapabilities:
    """The kinds of required constraints a FHIR server enforces (FR-016).

    A request that would need an undeclared kind is refused by the guard.
    """

    patient_membership: bool = False
    search_constraints: bool = False

    def supports(self, constraint: RequiredConstraint) -> bool:
        """Return whether the server enforces this kind of constraint."""
        if isinstance(constraint, PatientMembership):
            return self.patient_membership
        return self.search_constraints


class GuardNotRun(FracmError):
    """The guard did not run for this request, so there is no access context."""

    def __init__(self) -> None:
        super().__init__("the resource-server guard did not authorize this request")


def _no_acknowledgements() -> set[RequiredConstraint]:
    return set()


@dataclass(eq=False, slots=True)
class AccessContext:
    """The caller of an allowed request and what the FHIR server must still enforce (FR-017).

    Attributes:
        client_id: The client the token was issued to.
        subject: The token subject (the user, or the client for backend services).
        fhir_user: The user's FHIR resource, when ``fhirUser`` was granted.
        patient: The patient in context, if any.
        encounter: The encounter in context, if any.
        fhir_context: Further launch context items (empty with local JWT validation).
        scopes: The granted scopes.
        expires_at: When the token expires.
        request: The FHIR request as forwarded (after narrowing).
        required: The constraints the FHIR server must apply and acknowledge.
    """

    client_id: str
    subject: str
    fhir_user: str | None
    patient: str | None
    encounter: str | None
    fhir_context: tuple[FhirContextItem, ...]
    scopes: ScopeSet
    expires_at: datetime
    request: FhirRequest
    required: tuple[RequiredConstraint, ...] = ()
    _acknowledged: set[RequiredConstraint] = field(default_factory=_no_acknowledgements)

    def acknowledge(self, constraint: RequiredConstraint) -> None:
        """Record that the FHIR server applied ``constraint``.

        Raises:
            ValueError: If ``constraint`` was not required for this request.
        """
        if constraint not in self.required:
            msg = "this constraint was not required for the request"
            raise ValueError(msg)
        self._acknowledged.add(constraint)

    @property
    def unacknowledged(self) -> tuple[RequiredConstraint, ...]:
        """Return the required constraints not acknowledged yet."""
        return tuple(c for c in self.required if c not in self._acknowledged)


def access_context(scope: Mapping[str, object]) -> AccessContext:
    """Return the access context the guard stored in an ASGI ``scope``.

    Raises:
        GuardNotRun: When the request did not pass through the guard. Handlers that require
            authorization should let this propagate (fail closed).
    """
    context = scope.get(SCOPE_KEY)
    if not isinstance(context, AccessContext):
        raise GuardNotRun
    return context
