"""An immutable set of parsed scopes plus the issues found while parsing them."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from fracm.scopes.errors import IssueSeverity, ScopeIssue
from fracm.scopes.model import (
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
)

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator

__all__ = ["ScopeSet", "syntax_of"]


def syntax_of(scopes: Iterable[Scope]) -> ScopeSyntax | None:
    """Return the syntax a set of scopes was requested in.

    Returns ``V1`` if any resource scope used v1 syntax, ``V2`` if there are only v2 resource
    scopes, and None if there are no resource scopes at all.
    """
    result: ScopeSyntax | None = None
    for scope in scopes:
        if isinstance(scope, ResourceScope):
            if scope.syntax is ScopeSyntax.V1:
                return ScopeSyntax.V1
            result = ScopeSyntax.V2
    return result


@dataclass(frozen=True, slots=True)
class ScopeSet:
    """An immutable collection of valid scopes.

    Equality compares only ``scopes``. The ``issues`` and ``requested_syntax`` fields are
    diagnostics.

    Attributes:
        scopes: The valid scopes.
        issues: Errors (rejected tokens) and warnings found while parsing.
        requested_syntax: See :func:`syntax_of`.
    """

    scopes: frozenset[Scope] = frozenset()
    issues: tuple[ScopeIssue, ...] = field(default=(), compare=False)
    requested_syntax: ScopeSyntax | None = field(default=None, compare=False)

    @classmethod
    def of(cls, *scopes: Scope) -> ScopeSet:
        """Build a set from scope objects. ``requested_syntax`` is derived automatically."""
        return cls(frozenset(scopes), (), syntax_of(scopes))

    def __iter__(self) -> Iterator[Scope]:
        return iter(self.scopes)

    def __len__(self) -> int:
        return len(self.scopes)

    def __contains__(self, item: object) -> bool:
        return item in self.scopes

    @property
    def errors(self) -> tuple[ScopeIssue, ...]:
        """Return the issues with ``ERROR`` severity (rejected tokens)."""
        return tuple(i for i in self.issues if i.severity is IssueSeverity.ERROR)

    @property
    def warnings(self) -> tuple[ScopeIssue, ...]:
        """Return the issues with ``WARNING`` severity."""
        return tuple(i for i in self.issues if i.severity is IssueSeverity.WARNING)

    def resource_scopes(self, context: ScopeContext | None = None) -> tuple[ResourceScope, ...]:
        """Return the resource scopes, optionally only those for ``context``."""
        return tuple(
            s
            for s in self.scopes
            if isinstance(s, ResourceScope) and (context is None or s.context is context)
        )

    def launch_scopes(self) -> tuple[LaunchScope, ...]:
        """Return the launch-context scopes."""
        return tuple(s for s in self.scopes if isinstance(s, LaunchScope))

    def has_identity(self, name: IdentityScopeName) -> bool:
        """Return whether the identity scope ``name`` is present."""
        return IdentityScope(name) in self.scopes

    def has_refresh(self, name: RefreshScopeName) -> bool:
        """Return whether the refresh scope ``name`` is present."""
        return RefreshScope(name) in self.scopes

    def union(self, other: ScopeSet) -> ScopeSet:
        """Return a set containing the scopes and issues of both sets."""
        scopes = self.scopes | other.scopes
        return ScopeSet(scopes, self.issues + other.issues, syntax_of(scopes))

    def covers_scope(self, scope: Scope) -> bool:
        """Return whether ``scope`` is covered by some scope in this set.

        For a resource scope, permissions are pooled across every scope in this set that applies
        to the same context and type (or ``*``) with no extra constraints. For example,
        ``Observation.r`` and ``Observation.s`` together cover ``Observation.rs`` (scopes combine
        as a union). All other scopes use equality.
        """
        if isinstance(scope, ResourceScope):
            pooled = Permission.NONE
            for own in self.resource_scopes(scope.context):
                if (
                    own.is_wildcard or own.resource_type == scope.resource_type
                ) and own.constraints <= scope.constraints:
                    pooled |= own.permissions
            return (scope.permissions & pooled) == scope.permissions
        return scope in self.scopes

    def covers(self, other: ScopeSet) -> bool:
        """Return whether every scope in ``other`` is covered by this set.

        This is the refresh-time subset check (FR-018).
        """
        return all(self.covers_scope(s) for s in other.scopes)
