# Contract: `fracm.scopes` Public API

This is the stable surface, exported from `fracm.scopes.__all__`. Every name is fully typed and
has no I/O. The types it uses are defined in [data-model.md](../data-model.md).

```python
# ---- parsing (Story 1) ----
def parse_scopes(value: str, /, *, options: ParseOptions = ParseOptions()) -> ScopeSet: ...
def parse_scope(token: str, /, *, options: ParseOptions = ParseOptions()) -> Scope:
    """Parse a single token. Raises ScopeSyntaxError (with .issue: ScopeIssue) if invalid."""


# ---- access decisions (Story 2) ----
def check_access(
    granted: ScopeSet,
    *,
    context: ScopeContext,
    interaction: Interaction,
    resource_type: str | None,  # None only for system-level search/history
) -> AccessDecision: ...


# ---- negotiation (Story 3) ----
def negotiate(
    requested: str | ScopeSet,
    *,
    allowed: ScopeSet,  # client registration
    supported: ScopeSet | None = None,  # server; None = no server-level limit
    consent: Callable[[Scope], bool] | ScopeSet | None = None,
    options: NegotiationOptions = NegotiationOptions(),
) -> NegotiationResult:
    """Raises InvalidScopeError(issues, dropped) under NegotiationPolicy.STRICT."""


def check_refresh_scope(requested: str | ScopeSet, *, original: ScopeSet) -> ScopeSet:
    """Return the narrowed grant. Raises ScopeNotSubsetError when `requested` exceeds `original`.
    An empty or absent `requested` returns `original` (FR-018)."""


# ---- rendering (Story 4) ----
def canonicalize(scopes: ScopeSet) -> ScopeSet: ...
def render_scopes(
    scopes: ScopeSet, *, syntax: ScopeSyntax | None = None, uri: bool = False
) -> str: ...
```

## Exceptions

All of these live in `fracm.scopes.errors` and are re-exported:

| Exception | Base | Payload |
|---|---|---|
| `ScopeError` | `ValueError` | |
| `ScopeSyntaxError` | `ScopeError` | `.issue: ScopeIssue` |
| `InvalidScopeError` | `ScopeError` | `.issues: tuple[ScopeIssue, ...]`, `.dropped: tuple[Drop, ...]`. Maps to OAuth `invalid_scope` |
| `ScopeNotSubsetError` | `ScopeError` | `.excess: tuple[Scope, ...]`. Maps to OAuth `invalid_scope` at refresh |

## Supporting module

`fracm.fhir.registry`:

```python
def resource_types(version: FhirVersion) -> frozenset[str]: ...
def is_resource_type(name: str, version: FhirVersion) -> bool: ...
```

## Compatibility promise

- Names in `__all__` follow SemVer (Constitution VII).
- `ReasonCode` values are a public, stable contract. New codes may be added in MINOR releases.
  Existing codes are never renamed except in a MAJOR release.
