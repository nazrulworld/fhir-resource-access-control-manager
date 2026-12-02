# Data Model: SMART Scope Parser & Core Scope Model

**Feature**: 001-smart-scope-parser | **Date**: 2026-12-02

These are in-memory value objects. Nothing is persisted. Unless noted otherwise, every object is
immutable, hashable, and built from `@dataclass(frozen=True, slots=True)`.

## Enumerations

| Name | Kind | Members | Notes |
|---|---|---|---|
| `FhirVersion` | StrEnum | `R4`, `R5` | `R4` validates against the R4B list plus the 4.0.1-only names (research R1) |
| `ScopeContext` | StrEnum | `PATIENT="patient"`, `USER="user"`, `SYSTEM="system"` | lowercase, case-sensitive |
| `Permission` | Flag | `C`, `R`, `U`, `D`, `S` | the canonical order is c-r-u-d-s; `NONE` is invalid for a scope |
| `ScopeSyntax` | StrEnum | `V1`, `V2` | |
| `ScopeKind` | StrEnum | `RESOURCE`, `LAUNCH`, `IDENTITY`, `REFRESH`, `CUSTOM`, `UNRECOGNIZED` | FR-002 |
| `IdentityScopeName` | StrEnum | `OPENID`, `FHIR_USER="fhirUser"`, `PROFILE` | |
| `RefreshScopeName` | StrEnum | `OFFLINE="offline_access"`, `ONLINE="online_access"` | |
| `Interaction` | StrEnum | `READ`, `VREAD`, `HISTORY_INSTANCE`, `HISTORY_TYPE`, `HISTORY_SYSTEM`, `SEARCH_TYPE`, `SEARCH_SYSTEM`, `CREATE`, `UPDATE`, `PATCH`, `DELETE`, `OPERATION`, `BATCH`, `TRANSACTION` | FR-011 mapping below |
| `AccessOutcome` | StrEnum | `DENY`, `ALLOW`, `ALLOW_WITH_CONSTRAINTS`, `NOT_DETERMINABLE` | |
| `IssueSeverity` | StrEnum | `ERROR`, `WARNING` | |
| `ReasonCode` | StrEnum | see the table below | stable, machine-readable |
| `NegotiationPolicy` | StrEnum | `LENIENT` (default), `STRICT` | FR-016 |

### Interaction → required permission (FR-011)

| Interaction | Permission |
|---|---|
| CREATE | C |
| READ, VREAD, HISTORY_INSTANCE | R |
| UPDATE, PATCH | U |
| DELETE | D |
| SEARCH_TYPE, SEARCH_SYSTEM, HISTORY_TYPE, HISTORY_SYSTEM | S |
| OPERATION, BATCH, TRANSACTION | none; the result is `NOT_DETERMINABLE` |

`SEARCH_SYSTEM` and `HISTORY_SYSTEM` have no single resource type. They are allowed only by a `*`
scope in the requested context.

### ReasonCode values

| Group | Codes |
|---|---|
| Parse errors | `invalid-characters`, `unknown-context`, `missing-resource-type`, `unknown-resource-type`, `invalid-permissions`, `permissions-out-of-order`, `duplicate-permissions`, `empty-permissions`, `invalid-constraint`, `invalid-launch-scope`, `launch-type-not-lowercase`, `multiple-roles`, `invalid-role`, `unrecognized-scope`, `too-many-scopes`, `scope-string-too-long` |
| Parse warnings | `non-space-separator`, `experimental-constraint`, `wildcard-with-constraint`, `fhiruser-without-openid` |
| Negotiation drops | `not-allowed-for-client`, `not-supported-by-server`, `permissions-reduced-by-client-policy`, `permissions-reduced-by-server`, `constraints-narrowed`, `wildcard-narrowed`, `consent-denied`, `superseded`, `invalid-in-request` |

## Value objects

### Constraint

| Field | Type | Rules |
|---|---|---|
| `name` | `str` | Non-empty, percent-decoded once |
| `value` | `str` | Non-empty, percent-decoded once |
| `experimental` | `bool` | True when the name contains `:` or `.`, or equals `_filter` |

Equality and hashing use (`name`, `value`).

### ResourceScope

| Field | Type | Rules |
|---|---|---|
| `context` | `ScopeContext` | |
| `resource_type` | `str` | `"*"` or a name matching `[A-Z][A-Za-z]*` (always checked). When validation is on, it must also be a valid type for the configured `FhirVersion` |
| `permissions` | `Permission` | non-empty |
| `constraints` | `frozenset[Constraint]` | AND semantics; may be empty |
| `syntax` | `ScopeSyntax` | V1 if it was written as `.read`, `.write` or `.*` |
| `raw` | `str` | the original token, excluded from equality |

Derived properties:
- `is_wildcard`;
- `is_constrained`;
- `experimental`, true if any constraint is experimental;
- `covers(other)`, as defined in research R6;
- `to_v2()` and `to_v1() -> str | None`. `to_v1()` returns `None` when the permissions are not
  exactly `rs`, `cud` or `cruds`, or when the scope has constraints.

### LaunchScope

| Field | Type | Rules |
|---|---|---|
| `context_type` | `str \| None` | `None` means bare `launch` (EHR launch). Otherwise a lowercase type such as `patient`, `encounter` or `imagingstudy` |
| `role` | `str \| None` | At most one. Must be an absolute URI unless it is a role name the IG defines |
| `raw` | `str` | excluded from equality |

### IdentityScope / RefreshScope

| Class | Field | Type |
|---|---|---|
| `IdentityScope` | `name` | `IdentityScopeName` |
| `RefreshScope` | `name` | `RefreshScopeName` |

### CustomScope / UnrecognizedScope

Each has a single `value: str` field. `CustomScope` holds a token that starts with `__` or is an
absolute URI that is not a SMART or OpenID URI form. `UnrecognizedScope` holds any other
syntactically valid token (FR-014b).

### Scope (union)

`Scope: TypeAlias = ResourceScope | LaunchScope | IdentityScope | RefreshScope | CustomScope |
UnrecognizedScope`

### ScopeIssue

| Field | Type |
|---|---|
| `token` | `str` |
| `code` | `ReasonCode` |
| `severity` | `IssueSeverity` |
| `message` | `str` |

### ScopeSet

An immutable collection of valid scopes plus the issues found while parsing.

| Field | Type |
|---|---|
| `scopes` | `frozenset[Scope]` |
| `issues` | `tuple[ScopeIssue, ...]` |
| `requested_syntax` | `ScopeSyntax \| None` | V1 if any resource scope used V1, otherwise V2; `None` if there are no resource scopes |

Operations:
- iteration and `len`;
- `resource_scopes(context=None)`, `launch_scopes()`, `has_identity(name)`, `has_refresh(name)`;
- `errors` and `warnings`, which filter `issues` by severity;
- `covers(other: ScopeSet) -> bool`, the subset check used for refresh (FR-018);
- `union(other)`;
- `canonical() -> ScopeSet`, which merges, de-duplicates and removes subsumed scopes (FR-020);
- `render(*, syntax=None, uri=False) -> str`, which is deterministic (FR-020 to FR-022).

### AccessDecision

| Field | Type | Notes |
|---|---|---|
| `outcome` | `AccessOutcome` | |
| `alternatives` | `tuple[frozenset[Constraint], ...]` | Non-empty only when the outcome is `ALLOW_WITH_CONSTRAINTS`, sorted deterministically |
| `matched` | `tuple[ResourceScope, ...]` | The scopes that justified the decision |

`__bool__` returns `outcome in {ALLOW, ALLOW_WITH_CONSTRAINTS}`.

### Drop

| Field | Type |
|---|---|
| `requested` | `Scope \| str`; a raw `str` is used when the token was invalid |
| `code` | `ReasonCode` |
| `granted_instead` | `tuple[Scope, ...]`; empty when the scope was fully dropped |

### LaunchRequirements

| Field | Type |
|---|---|
| `ehr_launch` | `bool`; bare `launch` was granted |
| `patient` | `bool`; `launch/patient` granted, or any granted `patient/` resource scope |
| `encounter` | `bool`; `launch/encounter` granted |
| `other` | `frozenset[LaunchScope]`; other granted `launch/<type>` scopes |

All `LaunchRequirements` fields are derived from the granted set only (FR-019).
| `id_token` | `bool`; `openid` was granted |
| `fhir_user_claim` | `bool`; both `openid` and `fhirUser` were granted |
| `refresh` | `RefreshScopeName \| None` |

### NegotiationOptions

| Field | Type | Default |
|---|---|---|
| `policy` | `NegotiationPolicy` | `LENIENT` |
| `prefer_offline` | `bool` | `True` |
| `fhir_version` | `FhirVersion` | `R4` |
| `validate_resource_types` | `bool` | `True` |

### NegotiationResult

| Field | Type |
|---|---|
| `granted` | `ScopeSet`; canonical |
| `dropped` | `tuple[Drop, ...]` |
| `requirements` | `LaunchRequirements` |
| `scope_string` | `str`; the value for the token response `scope` |
| `issues` | `tuple[ScopeIssue, ...]`; warnings raised during negotiation, e.g. `fhiruser-without-openid`. Parse issues from the request are included here as well |

### ParseOptions

| Field | Type | Default |
|---|---|---|
| `fhir_version` | `FhirVersion` | `R4` |
| `validate_resource_types` | `bool` | `True` |
| `max_scopes` | `int` | 1000 |
| `max_length` | `int` | 32768 |

## Invariants (property-tested)

1. `parse(render(s)) == s` for every canonical `s`.
2. `render` is idempotent and independent of input order.
3. `covers` is reflexive and transitive.
4. For every negotiation result, `requested ∩ allowed ∩ supported` covers `granted`.
5. `canonical(s)` has no element covered by another element, and it covers exactly the same
   accesses as `s`.
6. If `check_access(S, …)` is ALLOW, then it is ALLOW for every `S' ⊇ S`. This is monotonicity.
