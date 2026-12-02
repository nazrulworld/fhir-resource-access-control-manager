"""SMART App Launch scopes: parsing, access decisions, negotiation and rendering.

This package is pure Python. It does no I/O and no logging, and needs no web framework or
database.

Example:
    >>> from fracm.scopes import parse_scopes
    >>> granted = parse_scopes("patient/Observation.rs openid")
    >>> len(granted)
    2
"""

from fracm.scopes.access import AccessDecision, AccessOutcome, Interaction, check_access
from fracm.scopes.errors import (
    InvalidScopeError,
    IssueSeverity,
    ReasonCode,
    ScopeError,
    ScopeIssue,
    ScopeNotSubsetError,
    ScopeSyntaxError,
)
from fracm.scopes.model import (
    Constraint,
    CustomScope,
    IdentityScope,
    IdentityScopeName,
    LaunchScope,
    Permission,
    RefreshScope,
    RefreshScopeName,
    ResourceScope,
    Scope,
    ScopeContext,
    ScopeKind,
    ScopeSyntax,
    UnrecognizedScope,
)
from fracm.scopes.negotiation import (
    Consent,
    Drop,
    LaunchRequirements,
    NegotiationOptions,
    NegotiationPolicy,
    NegotiationResult,
    check_refresh_scope,
    negotiate,
)
from fracm.scopes.parser import ParseOptions, parse_scope, parse_scopes
from fracm.scopes.render import canonicalize, render_scopes
from fracm.scopes.scope_set import ScopeSet

__all__ = [
    "AccessDecision",
    "AccessOutcome",
    "Consent",
    "Constraint",
    "CustomScope",
    "Drop",
    "IdentityScope",
    "IdentityScopeName",
    "Interaction",
    "InvalidScopeError",
    "IssueSeverity",
    "LaunchRequirements",
    "LaunchScope",
    "NegotiationOptions",
    "NegotiationPolicy",
    "NegotiationResult",
    "ParseOptions",
    "Permission",
    "ReasonCode",
    "RefreshScope",
    "RefreshScopeName",
    "ResourceScope",
    "Scope",
    "ScopeContext",
    "ScopeError",
    "ScopeIssue",
    "ScopeKind",
    "ScopeNotSubsetError",
    "ScopeSet",
    "ScopeSyntax",
    "ScopeSyntaxError",
    "UnrecognizedScope",
    "canonicalize",
    "check_access",
    "check_refresh_scope",
    "negotiate",
    "parse_scope",
    "parse_scopes",
    "render_scopes",
]
