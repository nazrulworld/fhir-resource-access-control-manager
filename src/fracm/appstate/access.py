"""Who may reach which App State, **experimental** (feature 006 FR-012-FR-015, data-model.md §5).

A request is allowed only when all three agree:

1. **context**: the subject is the patient in context, the token's ``fhirUser``, or absent
   (global state);
2. **trust**: the app is trusted with the code in that context (:mod:`fracm.appstate.trust`);
3. **scope**: the token's ``Basic`` scopes permit the interaction (feature 001
   :func:`~fracm.scopes.check_access`), with a granular ``?code=`` constraint only if it names
   exactly this code.

Every decision is made from the request alone, never from stored data.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, Final

from fracm.appstate.model import TrustContext
from fracm.scopes import AccessOutcome, Constraint, Interaction, ScopeContext, check_access

if TYPE_CHECKING:
    from collections.abc import Sequence

    from fracm.appstate.model import StateCode, StateCodeTrust
    from fracm.guard.validation import ValidatedToken

__all__ = ["AccessResult", "Outcome", "decide", "request_context", "subject_type"]

_BASIC: Final = "Basic"
_LETTER: Final = {
    Interaction.CREATE: "c",
    Interaction.UPDATE: "u",
    Interaction.DELETE: "d",
    Interaction.SEARCH_TYPE: "s",
}


class Outcome(StrEnum):
    """The kind of decision, **experimental**."""

    ALLOWED = "allowed"
    UNREACHABLE = "unreachable"
    """The subject, context or trust does not allow the code: a fixed 403 (FR-015)."""
    INSUFFICIENT_SCOPE = "insufficient-scope"
    """Reachable, but the token's scopes lack the interaction: 403 ``insufficient_scope``."""


@dataclass(frozen=True, slots=True)
class AccessResult:
    """An access decision, **experimental**.

    Attributes:
        outcome: What was decided.
        context: The request's context, when it could be determined.
        needed_scope: For ``INSUFFICIENT_SCOPE``, a scope that would permit the request.
    """

    outcome: Outcome
    context: TrustContext | None = None
    needed_scope: str | None = None

    @property
    def allowed(self) -> bool:
        """Return True for ``ALLOWED``."""
        return self.outcome is Outcome.ALLOWED


def _absolute(reference: str, base: str) -> str:
    return reference if "://" in reference else f"{base}/{reference.lstrip('/')}"


def subject_type(subject: str | None) -> str | None:
    """Return the resource type of an absolute subject reference (experimental)."""
    if subject is None:
        return None
    parts = subject.rstrip("/").split("/")
    return parts[-2] if len(parts) >= 2 else None


def request_context(token: ValidatedToken, subject: str | None) -> TrustContext | None:
    """Return the context of a request for ``subject``, or None when it is unreachable.

    The patient in context wins over ``fhirUser`` (a patient app whose ``fhirUser`` is that same
    Patient works in patient context). Relative ``fhirUser`` values are made absolute against
    the token's FHIR base URL (research R6).
    """
    if subject is None:
        return TrustContext.GLOBAL
    patient = token.launch.patient
    if patient is not None and subject == f"{token.audience}/Patient/{patient}":
        return TrustContext.PATIENT
    if token.fhir_user is not None and subject == _absolute(token.fhir_user, token.audience):
        return TrustContext.USER
    return None


def _scope_allows(
    token: ValidatedToken, scope_context: ScopeContext, interaction: Interaction, code: StateCode
) -> bool:
    decision = check_access(
        token.scopes, context=scope_context, interaction=interaction, resource_type=_BASIC
    )
    if decision.outcome is AccessOutcome.ALLOW:
        return True
    wanted = frozenset({Constraint("code", str(code))})
    return decision.outcome is AccessOutcome.ALLOW_WITH_CONSTRAINTS and any(
        alternative == wanted for alternative in decision.alternatives
    )


def decide(
    token: ValidatedToken,
    *,
    interaction: Interaction,
    code: StateCode,
    subject: str | None,
    trust: Sequence[StateCodeTrust],
) -> AccessResult:
    """Decide one App State request, **experimental** (data-model.md §5).

    Args:
        token: The validated access token.
        interaction: ``CREATE``, ``UPDATE``, ``DELETE`` or ``SEARCH_TYPE``.
        code: The state code of the request.
        subject: The absolute subject reference, or None for global state.
        trust: The app's effective trust.
    """
    context = request_context(token, subject)
    if context is None or not any(t.matches(code, context) for t in trust):
        return AccessResult(Outcome.UNREACHABLE, context)
    scope_context = ScopeContext.PATIENT if context is TrustContext.PATIENT else ScopeContext.USER
    if _scope_allows(token, scope_context, interaction, code):
        return AccessResult(Outcome.ALLOWED, context)
    needed = f"{scope_context.value}/{_BASIC}.{_LETTER[interaction]}?code={code}"
    return AccessResult(Outcome.INSUFFICIENT_SCOPE, context, needed)
