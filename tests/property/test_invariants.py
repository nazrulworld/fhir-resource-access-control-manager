"""Property-based tests for the invariants in data-model.md (FR-020, FR-021, SC-005)."""

from __future__ import annotations

from hypothesis import given
from hypothesis import strategies as st

from fracm.scopes import (
    Interaction,
    ResourceScope,
    Scope,
    ScopeContext,
    ScopeSet,
    ScopeSyntax,
    canonicalize,
    check_access,
    negotiate,
    parse_scopes,
    render_scopes,
)
from fracm.scopes.render import keeps_shared_scope
from tests.property.strategies import (
    TYPES,
    render_noncanonical,
    resource_scopes,
    scope_lists,
    scope_sets,
)

PROBE_INTERACTIONS = [
    Interaction.CREATE,
    Interaction.READ,
    Interaction.UPDATE,
    Interaction.DELETE,
    Interaction.SEARCH_TYPE,
]


@given(scope_sets, st.booleans())
def test_round_trip(scopes: ScopeSet, uri: bool) -> None:
    """Invariant 1: parse(render(s)) == canonicalize(s), for v2 and URI forms."""
    rendered = render_scopes(scopes, uri=uri)
    reparsed = parse_scopes(rendered)
    assert not reparsed.errors
    assert reparsed == canonicalize(scopes)


@given(scope_sets)
def test_v1_render_round_trips(scopes: ScopeSet) -> None:
    reparsed = parse_scopes(render_scopes(scopes, syntax=ScopeSyntax.V1))
    assert reparsed == canonicalize(scopes)


@given(scope_lists, st.randoms())
def test_render_is_idempotent_and_order_independent(items: list[Scope], rng: object) -> None:
    """Invariant 2."""
    first = render_scopes(ScopeSet.of(*items))
    shuffled = list(items)
    getattr(rng, "shuffle")(shuffled)  # noqa: B009
    assert render_scopes(ScopeSet.of(*shuffled)) == first
    assert render_scopes(parse_scopes(first)) == first


@given(resource_scopes(), resource_scopes(), resource_scopes())
def test_covers_is_reflexive_and_transitive(
    a: ResourceScope, b: ResourceScope, c: ResourceScope
) -> None:
    """Invariant 3."""
    assert a.covers(a)
    if a.covers(b) and b.covers(c):
        assert a.covers(c)


@given(scope_sets, scope_sets, scope_sets)
def test_negotiation_never_exceeds_inputs(
    requested: ScopeSet, allowed: ScopeSet, supported: ScopeSet
) -> None:
    """Invariant 4: requested, allowed and supported each cover the granted set."""
    granted = negotiate(requested, allowed=allowed, supported=supported).granted
    for bound in (requested, allowed, supported):
        assert bound.covers(granted)


def _access_profile(scopes: ScopeSet) -> list[bool]:
    return [
        bool(check_access(scopes, context=ctx, interaction=interaction, resource_type=rtype))
        for ctx in ScopeContext
        for interaction in PROBE_INTERACTIONS
        for rtype in [*TYPES[:-1], "Unlisted"]
    ]


@given(scope_sets)
def test_canonical_is_minimal_and_equivalent(scopes: ScopeSet) -> None:
    """Invariant 5."""
    canonical = canonicalize(scopes)
    resources = canonical.resource_scopes()
    for r in resources:
        absorbing = [o for o in resources if o != r and o.covers(r)]
        # The only covered scopes kept are explicit patient/ scopes for shared types, which
        # a patient wildcard does not reach under the guard's rules (feature 005 FR-014).
        assert all(keeps_shared_scope(o, r) for o in absorbing)
    assert _access_profile(canonical) == _access_profile(scopes)
    assert canonical.covers(scopes)
    assert scopes.covers(canonical)


@given(scope_sets, scope_sets)
def test_check_access_is_monotone(base: ScopeSet, extra: ScopeSet) -> None:
    """Invariant 6: adding scopes never turns an allow into a deny."""
    bigger = base.union(extra)
    for before, after in zip(_access_profile(base), _access_profile(bigger), strict=True):
        assert after or not before


@given(scope_lists)
def test_canonical_rendering_is_never_longer(items: list[Scope]) -> None:
    """SC-005."""
    tokens = [str(s) for s in items]
    parsed = parse_scopes(render_noncanonical(tokens))
    assert len(render_scopes(parsed)) <= len(render_noncanonical(tokens))
