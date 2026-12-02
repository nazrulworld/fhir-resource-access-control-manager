# Research: SMART Scope Parser & Core Scope Model

**Feature**: 001-smart-scope-parser | **Date**: 2026-12-02

These decisions resolve every open item in the plan's Technical Context. They are based on SMART App
Launch v2.2.0 (scopes-and-launch-context, app-launch), RFC 6749 §3.3, and PyPI package metadata
checked on 2026-12-02.

## R1. Where do the valid FHIR resource-type names come from?

- **Decision**: Ship static `frozenset[str]` tables of concrete resource type names in
  `fracm.fhir.registry`, one per supported FHIR version. A dev script
  (`tools/gen_resource_types.py`) generates the tables from `fhir.resources` 8.4.x:
  - R5 models: 162 `Resource` subclasses found.
  - `fhir.resources.R4B` models: 143 `Resource` subclasses found.

  Both counts were measured on 2026-12-02 and still include abstract types. The generator removes
  the abstract types `Resource`, `DomainResource`, `CanonicalResource` and `MetadataResource`, along
  with any other non-instantiable bases. A test checks the tables against the installed `fhir.resources`, so drift is caught in
  CI.
- **R4 nuance**: The SMART IG targets FHIR 4.0.1. `fhir.resources` 8.x ships only R4B (4.3.0)
  models for the R4 line, and R4B renamed or merged some 4.0.1 types (e.g. the
  `MedicinalProduct*` family became `MedicinalProductDefinition` and related types). When the
  configured version is `R4`, validation therefore accepts the **union of the R4B table and the
  4.0.1-only names**. The 4.0.1-only names are hand-listed from the FHIR 4.0.1 resource list and
  cited in the module docstring. This means a valid R4 app is never rejected.
- **Rationale**: Importing `fhir.resources` (Pydantic models, roughly 300 modules) only to check a
  type name would add hundreds of milliseconds of import time to a pure-logic module. It would also
  break FR-024 (standalone, lightweight). Static tables cost about 0 ms and are fully typed.
- **Alternatives considered**:
  - Call `fhir.resources.get_fhir_model_class()` at runtime: rejected for import cost, and because
    it raises on non-resource datatypes inconsistently.
  - Do not validate at all: rejected because the spec requires validation by default (FR-007).

## R2. How should the scope domain objects be represented?

- **Decision**: Use `@dataclass(frozen=True, slots=True)` value objects for the scope domain.
  Permissions are an `enum.Flag` (`C | R | U | D | S`). Contexts, interactions, reason codes and
  scope kinds are `StrEnum`s. The scope union is a closed alias,
  `Scope: TypeAlias = ResourceScope | LaunchScope | …`, so it can be narrowed with `match`.
  `TypeAlias` is used because the `type` statement needs Python 3.12 and the minimum is 3.11.
- **Rationale**: Immutability and hashability are required (FR-023 and set semantics). Slotted
  dataclasses are about 5–10× cheaper to build than Pydantic models, which matters for SC-004.
  `enum.Flag` makes the permission arithmetic (intersection, subset) correct by construction.
  Pydantic stays at the HTTP edge in later features. Adapters can serialise these objects when
  needed.
- **Alternatives considered**:
  - Pydantic v2 frozen models: slower, and they pull Pydantic into pure logic.
  - `NamedTuple`: no `slots` customisation, awkward inheritance, and it compares equal to plain
    tuples.
  - `attrs`: an extra dependency with no benefit over the standard library.

## R3. Which parsing technique should be used?

- **Decision**: Hand-written tokenizer plus anchored, precompiled regular expressions for each
  scope family, applied in a fixed classification order:
  1. URI-prefix normalisation
  2. RFC 6749 charset check
  3. resource scope (v2, then v1)
  4. launch scope
  5. identity scope
  6. refresh scope
  7. custom extension
  8. unrecognised

  Structural errors produce a specific `ReasonCode` instead of a generic "no match". To do this,
  the parser runs a permissive "shape" match first (`<ctx>/<type>.<perm>[?query]`) and then
  validates each part.
- **Rationale**: The grammar is small and regular. Parser generators (Lark, pyparsing) would add a
  dependency and import cost, and they give worse error messages for this case.
- **Alternatives considered**: Lark grammar (rejected because of the dependency, and because it is
  overkill); a single monolithic regex (rejected because it cannot report which part is wrong).

## R4. How should granular query constraints be parsed and compared?

- **Decision**: Split on `&`, then on the first `=`. Percent-decode the name and the value exactly
  once with `urllib.parse.unquote` (`errors="strict"`). Invalid UTF-8 is reported as
  `invalid-constraint`. A `+` is kept literally, not treated as a space, because the scope is not
  form-encoded at this layer. Constraints within a single scope are an **AND**, held as an unordered,
  de-duplicated set and rendered in sorted order. Several constrained scopes for the same (context, type, permission) are an **OR**.
  A constraint is flagged `experimental` when the name contains `:` (modifier) or `.` (chaining), or
  equals `_filter`.
- **Rationale**: This follows the IG's examples (`category=<system>|<code>`). Decoding exactly once
  defends against double-decoding bypasses (spec Assumptions). Comparing as written avoids guessing
  FHIR search semantics, which belong to the guard feature.
- **Alternatives considered**: Use `parse_qsl` (rejected because it turns `+` into a space and
  silently drops blank values); normalise values case-insensitively (rejected because token
  matching in FHIR search is case-sensitive for codes).

## R5. How should the access decision represent constraints?

- **Decision**: `check_access()` returns an `AccessDecision` that has:
  - `outcome: AccessOutcome` (`DENY`, `ALLOW`, `ALLOW_WITH_CONSTRAINTS`, `NOT_DETERMINABLE`);
  - `alternatives: tuple[tuple[Constraint, ...], ...]`, an OR of ANDs;
  - `matched: tuple[ResourceScope, ...]`.

  Any applicable **unconstrained** scope gives a plain `ALLOW` (FR-012 subsumption). Operations
  (`$name`) and batch/transaction interactions return `NOT_DETERMINABLE`.
- **Rationale**: This maps directly onto spec Story 2. The guard (a later feature) can turn the
  alternatives into search-parameter injection or result filtering without parsing scopes again.

## R6. How should negotiation semantics be implemented?

- **Decision**: Negotiation is implemented as a pipeline of pure steps, each recording `Drop` or
  `Reduction` records with reason codes:
  1. Parse the request.
  2. Apply the policy (lenient or strict) to invalid tokens (FR-016).
  3. For each requested resource scope, intersect it with the client-allowed set: permissions are
     intersected, constraints are narrowed, and the wildcard rule from FR-014a applies.
  4. Intersect with the server-supported set.
  5. Apply the consent filter, a caller-supplied `Callable[[Scope], bool]` or a set of approved
     scopes.
  6. Pass non-resource scopes through only if they are allowed and supported (FR-014b). Launch,
     identity and refresh scopes are checked for membership.
  7. Resolve `online_access` vs `offline_access` (offline wins by default; this is configurable).
  8. Compute the launch and ID-token requirements (FR-019).
  9. Render (FR-017: v1 rendering when the request was v1).

  The refresh-time subset check is a separate function, `is_subset(requested, granted)`, built on
  the same coverage relation.
- **Coverage relation** (used by intersection, subset and canonicalisation): scope A *covers*
  scope B when all of the following hold:
  - the contexts are equal;
  - A's type is `*` or equals B's type;
  - A's permissions are a superset of B's;
  - A's constraint set is empty or a subset of B's constraint set. Fewer AND-constraints means
    broader.
- **Rationale**: A single relation that is easy to test with properties (reflexive and
  transitive), and that backs FR-012, FR-014, FR-018 and FR-020.

## R7. Should the pure module do logging and observability?

- **Decision**: No logging in `fracm.scopes`. All diagnostics are returned as data: `ScopeIssue`
  objects with severity `error` or `warning`, plus `Drop` records. Later HTTP features decide what
  to log, so raw scope strings, which may hold patient-identifying constraint values, are never
  logged without the integrator's control (Constitution V).
- **Rationale**: This resolves the "Observability" item left Outstanding by `/speckit-clarify`. The
  library returns data and applications decide what to log.

## R8. What testing approach and tools should be used?

- **Decision**:
  - pytest 9.x.
  - **hypothesis 6.x**: property tests for the round-trip and idempotence (SC-005), the coverage
    relation laws, and the safety of negotiation (granted ⊆ requested ∩ allowed ∩ supported).
  - **pytest-benchmark 5.x**: SC-004, run on demand and excluded from the coverage run.
  - **coverage.py** with branch coverage set to `fail_under = 100`.
  - A **conformance traceability** test module: every IG statement gets an id such as
    `SMART-SCOPES-xx` in `tests/conformance/test_scopes_ig.py`, and a generated matrix lives in
    `specs/001-smart-scope-parser/traceability.md` (SC-007).
  - A decision-table test of at least 200 rows, parametrised from a compact table (SC-003).
- **Alternatives considered**: `tox`/`nox` (rejected in favour of `uv run` plus a CI matrix, which
  is simpler); `pytest-cov` (kept, as a thin wrapper over coverage).

## R9. What project scaffolding does this first feature need?

- **Decision**: This feature sets up the minimum repository skeleton that the constitution's
  quality gates need:
  - `pyproject.toml`: hatchling + hatch-vcs, the name `fhir-resource-access-control-manager`, the
    package `fracm`, `requires-python >=3.11`, Apache-2.0.
  - Tool configuration for ruff, mypy (strict), pyright (strict), pytest and coverage.
  - `uv` for local environments (`uv sync`, `uv run`). `uv` 0.13 is installed locally.
  - `.github/workflows/ci.yml` running the lint, type and test matrix on Python 3.11–3.14.
  - `LICENSE`, `README.md`, `CHANGELOG.md`.

  **Runtime dependencies for this feature: none.** FastAPI, SQLAlchemy, joserfc and fhir.resources
  are added by the features that need them. `fhir.resources` is a dev/test dependency here, used
  only by the drift test.

  The PyPI publishing workflow (trusted publishing) is deferred to the packaging feature, which
  also needs the git repository and the PyPI project to exist.
- **Versions (PyPI, 2026-12-02)**:

  | Tool | Version |
  |---|---|
  | hatchling | 1.33.0 |
  | hatch-vcs | 0.5.0 |
  | ruff | 0.17.6 |
  | mypy | 2.4.1 |
  | pyright | 1.1.414 |
  | pytest | 9.2.0 |
  | hypothesis | 6.170.27 |
  | pytest-benchmark | 5.3.1 |
  | fhir.resources | 8.4.0 |

  Use lower bounds (`>=`), not pins, in `pyproject.toml`, and a `uv.lock` for reproducible dev
  environments.

## R10. How should `online_access` / `offline_access` and identity dependencies be handled?

- **Decision**:
  - When both refresh scopes are requested, grant `offline_access` and drop `online_access` with
    reason `superseded`. `NegotiationOptions.prefer_offline=False` inverts this.
  - `fhirUser` without `openid` is granted if allowed, but it is flagged with the warning
    `fhiruser-without-openid`, and `id_token_requested` stays `False`.
  - `profile` is treated as an identity scope.
