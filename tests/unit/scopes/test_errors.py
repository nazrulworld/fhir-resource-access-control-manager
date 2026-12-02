from __future__ import annotations

from fracm.scopes import (
    InvalidScopeError,
    IssueSeverity,
    Permission,
    ReasonCode,
    ResourceScope,
    ScopeContext,
    ScopeError,
    ScopeIssue,
    ScopeNotSubsetError,
    ScopeSyntaxError,
)
from fracm.scopes.negotiation import Drop

# Pinned: ReasonCode values are a public, stable contract (data-model.md).
EXPECTED_CODES = {
    "invalid-characters",
    "unknown-context",
    "missing-resource-type",
    "unknown-resource-type",
    "invalid-permissions",
    "permissions-out-of-order",
    "duplicate-permissions",
    "empty-permissions",
    "invalid-constraint",
    "invalid-launch-scope",
    "launch-type-not-lowercase",
    "multiple-roles",
    "invalid-role",
    "unrecognized-scope",
    "too-many-scopes",
    "scope-string-too-long",
    "non-space-separator",
    "experimental-constraint",
    "wildcard-with-constraint",
    "fhiruser-without-openid",
    "not-allowed-for-client",
    "not-supported-by-server",
    "permissions-reduced-by-client-policy",
    "permissions-reduced-by-server",
    "constraints-narrowed",
    "wildcard-narrowed",
    "consent-denied",
    "superseded",
    "invalid-in-request",
}


def test_reason_codes_are_pinned() -> None:
    assert {c.value for c in ReasonCode} == EXPECTED_CODES


def test_severity_values() -> None:
    assert {s.value for s in IssueSeverity} == {"error", "warning"}


def test_exception_hierarchy_and_payloads() -> None:
    issue = ScopeIssue("x", ReasonCode.UNRECOGNIZED_SCOPE, IssueSeverity.ERROR, "msg")
    syntax = ScopeSyntaxError(issue)
    assert isinstance(syntax, ScopeError)
    assert isinstance(syntax, ValueError)
    assert syntax.issue is issue
    assert "unrecognized-scope" in str(syntax)

    drop = Drop("y", ReasonCode.INVALID_IN_REQUEST)
    invalid = InvalidScopeError((issue,), (drop,))
    assert invalid.issues == (issue,)
    assert invalid.dropped == (drop,)
    assert str(invalid) == "invalid_scope: invalid-in-request, unrecognized-scope"

    excess = (ResourceScope(ScopeContext.PATIENT, "Observation", Permission.C),)
    not_subset = ScopeNotSubsetError(excess)
    assert isinstance(not_subset, ScopeError)
    assert not_subset.excess == excess
    assert str(not_subset).startswith("invalid_scope")
