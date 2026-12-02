"""Hypothesis strategies that generate valid SMART scope tokens and scope sets."""

from __future__ import annotations

from typing import TYPE_CHECKING

from hypothesis import strategies as st

from fracm.fhir import FhirVersion, resource_types
from fracm.scopes import (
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
    ScopeSet,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

TYPES = [*sorted(resource_types(FhirVersion.R4))[:12], "*"]
NQCHAR = "".join(chr(c) for c in range(0x21, 0x7F) if chr(c) not in '"\\')

permissions = st.integers(min_value=1, max_value=31).map(Permission)
names = st.sampled_from(["category", "code", "status", "code:in", "subject.name", "_filter"])
values = st.text(alphabet=NQCHAR + " é", min_size=1, max_size=12)
constraints = st.builds(Constraint, names, values)


@st.composite
def resource_scopes(draw: st.DrawFn) -> ResourceScope:
    return ResourceScope(
        draw(st.sampled_from(list(ScopeContext))),
        draw(st.sampled_from(TYPES)),
        draw(permissions),
        frozenset(draw(st.lists(constraints, max_size=3))),
    )


launch_scopes = st.one_of(
    st.just(LaunchScope()),
    st.builds(LaunchScope, st.sampled_from(["patient", "encounter", "imagingstudy"])),
    st.builds(
        LaunchScope,
        st.just("relatedperson"),
        st.sampled_from(["https://example.org/roles/friend", "urn:example:neighbor"]),
    ),
)
identity_scopes = st.builds(IdentityScope, st.sampled_from(list(IdentityScopeName)))
refresh_scopes = st.builds(RefreshScope, st.sampled_from(list(RefreshScopeName)))
custom_scopes = st.builds(
    CustomScope,
    st.sampled_from(["__profilePhoto.manage", "https://example.com/scope-name", "__a"]),
)

scopes: st.SearchStrategy[Scope] = st.one_of(
    resource_scopes(), launch_scopes, identity_scopes, refresh_scopes, custom_scopes
)


def render_noncanonical(tokens: Sequence[str]) -> str:
    """Join tokens in their original order with no merging or de-duplication (SC-005)."""
    return " ".join(tokens)


scope_lists = st.lists(scopes, max_size=12)
scope_sets = scope_lists.map(lambda items: ScopeSet.of(*items))
