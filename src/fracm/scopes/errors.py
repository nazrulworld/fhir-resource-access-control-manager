"""Diagnostics and exceptions for SMART scope handling.

``ReasonCode`` values are a **public, stable contract**. New codes may be added in minor releases.
Existing codes are only renamed in a major release.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING

from fracm.errors import FracmError

if TYPE_CHECKING:
    from fracm.scopes.model import Scope
    from fracm.scopes.negotiation import Drop

__all__ = [
    "InvalidScopeError",
    "IssueSeverity",
    "ReasonCode",
    "ScopeError",
    "ScopeIssue",
    "ScopeNotSubsetError",
    "ScopeSyntaxError",
]


class IssueSeverity(StrEnum):
    """How serious a :class:`ScopeIssue` is."""

    ERROR = "error"
    """The token is invalid and was not parsed into a scope."""

    WARNING = "warning"
    """The token was parsed, but something about it deserves attention."""


class ReasonCode(StrEnum):
    """Machine-readable reason attached to every scope issue or negotiation drop."""

    # --- parse errors ---
    INVALID_CHARACTERS = "invalid-characters"
    UNKNOWN_CONTEXT = "unknown-context"
    MISSING_RESOURCE_TYPE = "missing-resource-type"
    UNKNOWN_RESOURCE_TYPE = "unknown-resource-type"
    INVALID_PERMISSIONS = "invalid-permissions"
    PERMISSIONS_OUT_OF_ORDER = "permissions-out-of-order"
    DUPLICATE_PERMISSIONS = "duplicate-permissions"
    EMPTY_PERMISSIONS = "empty-permissions"
    INVALID_CONSTRAINT = "invalid-constraint"
    INVALID_LAUNCH_SCOPE = "invalid-launch-scope"
    LAUNCH_TYPE_NOT_LOWERCASE = "launch-type-not-lowercase"
    MULTIPLE_ROLES = "multiple-roles"
    INVALID_ROLE = "invalid-role"
    UNRECOGNIZED_SCOPE = "unrecognized-scope"
    TOO_MANY_SCOPES = "too-many-scopes"
    SCOPE_STRING_TOO_LONG = "scope-string-too-long"
    # --- parse / negotiation warnings ---
    NON_SPACE_SEPARATOR = "non-space-separator"
    EXPERIMENTAL_CONSTRAINT = "experimental-constraint"
    WILDCARD_WITH_CONSTRAINT = "wildcard-with-constraint"
    FHIRUSER_WITHOUT_OPENID = "fhiruser-without-openid"
    # --- negotiation drops ---
    NOT_ALLOWED_FOR_CLIENT = "not-allowed-for-client"
    NOT_SUPPORTED_BY_SERVER = "not-supported-by-server"
    PERMISSIONS_REDUCED_BY_CLIENT_POLICY = "permissions-reduced-by-client-policy"
    PERMISSIONS_REDUCED_BY_SERVER = "permissions-reduced-by-server"
    CONSTRAINTS_NARROWED = "constraints-narrowed"
    WILDCARD_NARROWED = "wildcard-narrowed"
    CONSENT_DENIED = "consent-denied"
    SUPERSEDED = "superseded"
    INVALID_IN_REQUEST = "invalid-in-request"


@dataclass(frozen=True, slots=True)
class ScopeIssue:
    """A problem found with one scope token.

    Attributes:
        token: The raw token the issue relates to. For whole-string issues such as length
            limits, this is an empty string.
        code: The machine-readable reason.
        severity: Whether the token was rejected (``ERROR``) or accepted with a ``WARNING``.
        message: A human-readable explanation. It never contains secrets.
    """

    token: str
    code: ReasonCode
    severity: IssueSeverity
    message: str


class ScopeError(FracmError, ValueError):
    """Base class for all scope errors."""


class ScopeSyntaxError(ScopeError):
    """A single scope token could not be parsed."""

    def __init__(self, issue: ScopeIssue) -> None:
        super().__init__(f"{issue.code}: {issue.message}")
        self.issue = issue


class InvalidScopeError(ScopeError):
    """A request was rejected under the strict negotiation policy.

    This maps to the OAuth 2.0 ``invalid_scope`` error (RFC 6749 §4.1.2.1, §5.2).
    """

    def __init__(self, issues: tuple[ScopeIssue, ...], dropped: tuple[Drop, ...]) -> None:
        codes = ", ".join(sorted({str(i.code) for i in issues} | {str(d.code) for d in dropped}))
        super().__init__(f"invalid_scope: {codes}")
        self.issues = issues
        self.dropped = dropped


class ScopeNotSubsetError(ScopeError):
    """A refresh request asked for scopes outside the original grant (``invalid_scope``)."""

    def __init__(self, excess: tuple[Scope, ...]) -> None:
        super().__init__("invalid_scope: requested scope exceeds the original grant")
        self.excess = excess
