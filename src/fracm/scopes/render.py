"""Canonicalize and render scope sets deterministically (FR-017, FR-020 to FR-022).

Example:
    >>> from fracm.scopes import parse_scopes, render_scopes
    >>> render_scopes(parse_scopes("patient/Observation.s patient/Observation.r openid"))
    'openid patient/Observation.rs'
"""

from __future__ import annotations

from collections import defaultdict
from functools import cache
from typing import Final

from fracm.fhir import FhirVersion, patient_compartment, resource_types
from fracm.scopes._grammar import OIDC_URI_PREFIX, SMART_URI_PREFIX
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
    ScopeSyntax,
    UnrecognizedScope,
)
from fracm.scopes.scope_set import ScopeSet

__all__ = ["canonicalize", "keeps_shared_scope", "render_scopes", "sort_key"]

_IDENTITY_ORDER: Final = {n: i for i, n in enumerate(IdentityScopeName)}
_REFRESH_ORDER: Final = {n: i for i, n in enumerate(RefreshScopeName)}
_CONTEXT_ORDER: Final = {c: i for i, c in enumerate(ScopeContext)}


def sort_key(scope: Scope) -> tuple[object, ...]:
    """Return the canonical ordering key.

    The order is identity, launch, refresh, resource (by context, then type with ``*`` first,
    then constraints), custom, then unrecognized.
    """
    match scope:
        case IdentityScope(name=name):
            return (0, _IDENTITY_ORDER[name])
        case LaunchScope(context_type=ctype, role=role):
            return (1, ctype is not None, ctype or "", role is not None, role or "")
        case RefreshScope(name=name):
            return (2, _REFRESH_ORDER[name])
        case ResourceScope():
            return (
                3,
                _CONTEXT_ORDER[scope.context],
                not scope.is_wildcard,
                scope.resource_type,
                tuple((c.name, c.value) for c in sorted(scope.constraints)),
                scope.permissions.value,
            )
        case CustomScope(value=value):
            return (4, value)
        case UnrecognizedScope(value=value):  # pragma: no branch - the Scope union is closed
            return (5, value)


@cache
def _shared_types() -> frozenset[str]:
    """Resource types outside the Patient compartment of at least one FHIR version."""
    return frozenset(
        t
        for version in FhirVersion
        for t in resource_types(version)
        if t != "Patient" and not all(t in patient_compartment(v) for v in FhirVersion)
    )


def keeps_shared_scope(absorber: ResourceScope, scope: ResourceScope) -> bool:
    """Return whether ``absorber`` must not absorb ``scope`` although it covers it.

    A ``patient/`` wildcard does not absorb an explicit ``patient/`` scope for a type outside
    the Patient compartment (for example ``patient/Medication.rs`` beside ``patient/*.rs``).
    Under feature 001's access rules the explicit scope is redundant, but the resource-server
    guard reads shared types only with an explicitly named scope (feature 005 FR-014), so it
    must survive canonicalisation and token issuance.
    """
    return (
        absorber.is_wildcard
        and not scope.is_wildcard
        and scope.context is ScopeContext.PATIENT
        and (scope.resource_type in _shared_types() or not _known_type(scope.resource_type))
    )


def _known_type(resource_type: str) -> bool:
    return any(resource_type in resource_types(v) for v in FhirVersion)


def canonicalize(scopes: ScopeSet) -> ScopeSet:
    """Return an equivalent, minimal scope set.

    Duplicates are removed, permissions on the same (context, type, constraints) are merged
    (for example ``r`` + ``s`` becomes ``rs``), and resource scopes covered by another scope are
    dropped, except explicit ``patient/`` scopes for types outside the Patient compartment
    (see :func:`keeps_shared_scope`). ``issues`` and ``requested_syntax`` are kept.
    """
    merged: dict[tuple[ScopeContext, str, frozenset[Constraint]], Permission] = defaultdict(
        lambda: Permission.NONE
    )
    all_v1: dict[tuple[ScopeContext, str, frozenset[Constraint]], bool] = {}
    others: set[Scope] = set()
    for scope in scopes:
        if isinstance(scope, ResourceScope):
            key = (scope.context, scope.resource_type, scope.constraints)
            merged[key] |= scope.permissions
            all_v1[key] = all_v1.get(key, True) and scope.syntax is ScopeSyntax.V1
        else:
            others.add(scope)

    resources = [
        ResourceScope(
            ctx,
            rtype,
            perms,
            constraints,
            syntax=ScopeSyntax.V1 if all_v1[(ctx, rtype, constraints)] else ScopeSyntax.V2,
        )
        for (ctx, rtype, constraints), perms in merged.items()
    ]
    minimal = [
        r
        for r in resources
        if not any(o != r and o.covers(r) and not keeps_shared_scope(o, r) for o in resources)
    ]
    return ScopeSet(frozenset([*minimal, *others]), scopes.issues, scopes.requested_syntax)


def _render_one(scope: Scope, syntax: ScopeSyntax, uri: bool) -> str:
    if isinstance(scope, ResourceScope):
        text = (scope.to_v1() if syntax is ScopeSyntax.V1 else None) or scope.to_v2()
        return SMART_URI_PREFIX + text if uri else text
    text = str(scope)
    if uri and isinstance(scope, LaunchScope):
        return SMART_URI_PREFIX + text
    if uri and isinstance(scope, IdentityScope):
        return OIDC_URI_PREFIX + text
    return text


def render_scopes(scopes: ScopeSet, *, syntax: ScopeSyntax | None = None, uri: bool = False) -> str:
    """Render ``scopes`` as a canonical, deterministic, space-separated string.

    Args:
        scopes: The scopes to render. They are canonicalized first.
        syntax: With ``V1``, resource scopes that have an exact v1 equivalent (``rs``,
            ``cud``, ``cruds``, without constraints) are written as ``.read``, ``.write`` or
            ``.*``. ``None`` or ``V2`` writes v2 syntax.
        uri: Write SMART and OpenID scopes in their URI representation.

    Returns:
        The scope string, for example for the token response ``scope`` field.
    """
    effective = syntax or ScopeSyntax.V2
    ordered = sorted(canonicalize(scopes), key=sort_key)
    return " ".join(_render_one(s, effective, uri) for s in ordered)
