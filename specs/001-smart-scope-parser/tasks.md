---

description: "Task list for 001-smart-scope-parser"
---

# Tasks: SMART Scope Parser & Core Scope Model

**Input**: Design documents from `specs/001-smart-scope-parser/`

**Prerequisites**: plan.md, spec.md, research.md, data-model.md, contracts/, quickstart.md

**Tests**: REQUIRED. Constitution III (test-first, 100% branch coverage) and spec FR-025/SC-007 call for
them. In each story phase, the test tasks come first and MUST fail before the implementation tasks
are done.

**Organization**: Tasks are grouped by user story so that each story can be implemented and tested
on its own.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependency on an incomplete task)
- **[Story]**: The user story the task belongs to (US1–US4)
- Paths are relative to the repository root. The layout is a single project with `src/` and
  `tests/`.

## Conventions for every task

- Every public object needs a Google-style docstring that cites the IG section it implements
  (Constitution VI).
- Code must pass `uv run mypy` (strict) and `uv run pyright` (strict). `Any` must not appear in
  public signatures.
- Value objects use `@dataclass(frozen=True, slots=True)`.
- `fracm.scopes` and `fracm.fhir` must not import fastapi, sqlalchemy, pydantic, or fhir.resources
  at runtime (FR-024).
- Conformance tests carry the marker `@pytest.mark.smart("SMART-SCOPES-NN")` so that
  `tools/traceability.py` can collect them.

---

## Phase 1: Setup (Shared Infrastructure)

**Purpose**: Repository skeleton and the quality gates the constitution requires (research R9).

- [X] T001 Initialize a git repository at the repo root (`git init -b main`). Add a `.gitignore`
  for Python, uv, `.idea/`, `.venv/`, coverage, `.hypothesis/` and `.benchmarks/`. This must be
  done before hatch-vcs can derive versions.
- [X] T002 Create `pyproject.toml` with:
  - `[build-system]`: hatchling ≥1.33 plus hatch-vcs ≥0.5.
  - `[project]`: name `fhir-resource-access-control-manager`, `requires-python = ">=3.11"`, license
    `Apache-2.0`, `dynamic = ["version"]`, classifiers for Python 3.11–3.14 and
    `Typing :: Typed`, and no runtime dependencies.
  - `[tool.hatch.version] source = "vcs"`.
  - `[tool.hatch.build.hooks.vcs] version-file = "src/fracm/_version.py"`.
  - `[tool.hatch.build.targets.wheel] packages = ["src/fracm"]`.
  - `[dependency-groups]`:
    - `dev`: ruff ≥0.17, mypy ≥2.4, pyright ≥1.1.414.
    - `test`: pytest ≥9.2, pytest-cov, hypothesis ≥6.170, pytest-benchmark ≥5.3,
      fhir.resources ≥8.4,<9.
- [X] T003 [P] Add tool configuration to `pyproject.toml`:
  - `[tool.ruff]`: `target-version="py311"`, line-length 100, and the rule sets E, F, W, I, UP, B,
    SIM, RUF, D (google convention), ANN, S, PT, PL, TC.
  - `[tool.mypy]`: `strict = true`, `files = ["src", "tests", "tools"]`.
  - `[tool.pyright]`: `typeCheckingMode = "strict"`, `pythonVersion = "3.11"`.
- [X] T004 [P] Add test configuration to `pyproject.toml`:
  - `[tool.pytest.ini_options]`: `testpaths=["tests"]`, `addopts="--cov=fracm --cov-branch
    --cov-report=term-missing -m 'not benchmark'"`, markers `benchmark` and `smart(id)`,
    `xfail_strict=true`.
  - `[tool.coverage.report]`: `fail_under = 100`, `show_missing = true`, and `exclude_also` for
    `if TYPE_CHECKING:` and `@overload`.
  - `[tool.coverage.run]`: `omit = ["src/fracm/_version.py"]`.
- [X] T005 [P] Create the package skeleton:
  - `src/fracm/__init__.py`: a module docstring describing fracm, and `__version__` imported from
    `fracm._version`.
  - An empty marker file `src/fracm/py.typed`.
  - Add `src/fracm/_version.py` to `.gitignore`.
- [X] T006 [P] Create `LICENSE` (Apache-2.0 full text), `README.md` (project purpose, install,
  link to the SMART App Launch IG v2.2.0, a scopes usage snippet from quickstart.md), and
  `CHANGELOG.md` (Keep a Changelog, with an `Unreleased` section).
- [X] T007 [P] Create `.github/workflows/ci.yml`:
  - Triggers: push and pull_request.
  - Job `lint`: `uv run ruff check`, `ruff format --check`, `mypy`, `pyright`.
  - Job `test`: matrix Python 3.11, 3.12, 3.13, 3.14 on ubuntu-latest, running `uv run pytest`,
    which enforces the coverage gate.
  - Use `astral-sh/setup-uv`, and set `fetch-depth: 0` so hatch-vcs can see tags.
  - Permissions: `contents: read`.
- [X] T008 Run `uv sync --all-groups` to produce `uv.lock`. Verify that `uv run python -c "import
  fracm; print(fracm.__version__)"` works and that `uv build` produces a wheel and an sdist.
- [X] T009 [P] Create `tests/conftest.py`:
  - Register a Hypothesis profile `ci` (`deadline=None`, `max_examples=300`) and a `dev` profile,
    and select one from `HYPOTHESIS_PROFILE`.
  - Add a `smart` marker helper.
- [X] T010 [P] Create `tools/traceability.py`. It must:
  - Collect `@pytest.mark.smart("SMART-SCOPES-NN")` markers by statically parsing the tests with
    `ast`.
  - Read the statement catalogue from `tests/conformance/statements.toml`.
  - Write `specs/001-smart-scope-parser/traceability.md`.
  - Support `--check`, which exits non-zero if any catalogued statement has no test (SC-007).
  - Be fully typed and include a `main()` function.

**Checkpoint**: `uv run pytest` runs (no tests yet), and lint and type checks pass on the empty
package.

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: FHIR version support, the shared value objects, the error types, and the coverage
relation. Every story depends on these.

**⚠️ CRITICAL**: No user story work can begin until this phase is complete.

### Tests (write first)

- [X] T011 [P] Write `tests/unit/fhir/test_resource_types.py`:
  - `is_resource_type("Observation", R4)` is True.
  - `is_resource_type("observation", R4)` is False (case-sensitive).
  - `is_resource_type("DomainResource", R5)` and `is_resource_type("Resource", R5)` are False
    (abstract types).
  - `is_resource_type("MedicinalProduct", R4)` is True (4.0.1-only name).
  - `is_resource_type("MedicinalProduct", R5)` is False.
  - `is_resource_type("ActorDefinition", R5)` is True.
  - `is_resource_type("ActorDefinition", R4)` is False.
  - `resource_types()` returns a `frozenset`.
- [X] T012 [P] Write `tests/unit/fhir/test_resource_types_drift.py`. It enumerates concrete
  `Resource` subclasses in `fhir.resources` (R5) and `fhir.resources.R4B` (excluding `Resource`,
  `DomainResource`, `CanonicalResource`, `MetadataResource`). It asserts that they equal `_R5` and
  `_R4B` respectively, that `_R4_0_1_ONLY` is disjoint from `_R4B`, and that `_R4 == _R4B |
  _R4_0_1_ONLY`. It is skipped with a clear reason if fhir.resources is
  not installed.
- [X] T013 [P] Write `tests/unit/scopes/test_model.py`:
  - `Permission` flag arithmetic (`R|S`, subset via `&`).
  - `Permission.from_letters("rs")` and `to_letters()` round-trip in c-r-u-d-s order.
  - `Constraint.experimental` is True for the names `code:in`, `patient.birthdate` and `_filter`,
    and False for `category`.
  - The `ResourceScope` property `raw` is excluded from equality and hashing.
  - `ResourceScope.to_v1()` returns `.read` for `rs`, `.write` for `cud`, `.*` for `cruds`, and
    `None` for `r` or for any constrained scope.
  - Every value object is frozen (assigning to it raises `FrozenInstanceError`) and hashable.
- [X] T014 [P] Write `tests/unit/scopes/test_errors.py`:
  - The `ReasonCode` string values exactly match the data-model.md ReasonCode table (pin every
    value, since they are a public contract).
  - The exception hierarchy is `ScopeError(ValueError)` →
    `ScopeSyntaxError | InvalidScopeError | ScopeNotSubsetError`, and each exception carries the
    payloads listed in contracts/public-api.md.
- [X] T015 [P] Write `tests/unit/scopes/test_coverage.py` for `ResourceScope.covers` (research R6):
  - Contexts must be equal.
  - `*` covers any type, but a specific type does not cover `*`.
  - Permission superset is required.
  - An unconstrained scope covers a constrained one, and `{a}` covers `{a,b}` but not the reverse.
  - Different constraint values do not cover each other.
  - The relation is reflexive.

### Implementation

- [X] T016 [P] Implement `src/fracm/fhir/versions.py` with `class FhirVersion(StrEnum)` and
  members `R4 = "R4"` and `R5 = "R5"`. Each member has a docstring noting that R4 validation
  accepts the R4B (4.3.0) names plus the 4.0.1-only names (research R1).
- [X] T017 Create `tools/gen_resource_types.py`, a typed script. It imports fhir.resources (R5) and
  `fhir.resources.R4B`, collects the concrete Resource subclass names excluding the abstract bases,
  and adds a hand-maintained `R4_0_1_ONLY` tuple. That tuple lists the FHIR 4.0.1 resource names
  that are absent from R4B (e.g. `MedicinalProduct`, `MedicinalProductAuthorization`,
  `MedicinalProductContraindication`, `MedicinalProductIndication`,
  `MedicinalProductIngredient`, `MedicinalProductInteraction`, `MedicinalProductManufactured`,
  `MedicinalProductPackaged`, `MedicinalProductPharmaceutical`,
  `MedicinalProductUndesirableEffect`, `EffectEvidenceSynthesis`, `RiskEvidenceSynthesis`,
  `SubstanceNucleicAcid`, `SubstancePolymer`, `SubstanceProtein`,
  `SubstanceReferenceInformation`, `SubstanceSourceMaterial`, `SubstanceSpecification`). Verify
  this list against https://hl7.org/fhir/R4/resourcelist.html before committing. The script writes
  `src/fracm/fhir/registry.py` with a "GENERATED — do not edit" header and sorted literals.
- [X] T018 Run `uv run python tools/gen_resource_types.py` to generate
  `src/fracm/fhir/registry.py`. It contains:
  - `_R4B: frozenset[str]` (generated);
  - `_R4_0_1_ONLY: frozenset[str]` (from the hand-maintained tuple);
  - `_R4 = _R4B | _R4_0_1_ONLY`;
  - `_R5: frozenset[str]` (generated);
  - `resource_types(version: FhirVersion) -> frozenset[str]`;
  - `is_resource_type(name: str, version: FhirVersion) -> bool`.
- [X] T019 Create `src/fracm/fhir/__init__.py`, exporting `FhirVersion`, `resource_types` and
  `is_resource_type` in `__all__`.
- [X] T020 [P] Implement `src/fracm/scopes/errors.py`:
  - `class IssueSeverity(StrEnum)` with `ERROR` and `WARNING`.
  - `class ReasonCode(StrEnum)` with exactly the values in data-model.md:
    - parse errors: `invalid-characters`, `unknown-context`, `missing-resource-type`,
      `unknown-resource-type`, `invalid-permissions`, `permissions-out-of-order`,
      `duplicate-permissions`, `empty-permissions`, `invalid-constraint`,
      `invalid-launch-scope`, `launch-type-not-lowercase`, `multiple-roles`, `invalid-role`,
      `unrecognized-scope`, `too-many-scopes`, `scope-string-too-long`;
    - parse warnings: `non-space-separator`, `experimental-constraint`,
      `wildcard-with-constraint`, `fhiruser-without-openid`;
    - negotiation: `not-allowed-for-client`, `not-supported-by-server`,
      `permissions-reduced-by-client-policy`, `permissions-reduced-by-server`,
      `constraints-narrowed`, `wildcard-narrowed`, `consent-denied`, `superseded`,
      `invalid-in-request`.
  - A frozen `ScopeIssue(token: str, code: ReasonCode, severity: IssueSeverity, message: str)`.
  - Exceptions: `ScopeError(ValueError)`, `ScopeSyntaxError(issue)`,
    `InvalidScopeError(issues, dropped)`, `ScopeNotSubsetError(excess)`.

    Use `Drop` and `Scope` only as forward references under `TYPE_CHECKING` to avoid import
    cycles.
- [X] T021 Implement `src/fracm/scopes/model.py`:
  - Enums: `ScopeContext(StrEnum)` (patient, user, system), `ScopeSyntax(StrEnum)` (V1, V2),
    `ScopeKind(StrEnum)`, `IdentityScopeName(StrEnum)` (`openid`, `fhirUser`, `profile`),
    `RefreshScopeName(StrEnum)` (`offline_access`, `online_access`).
  - `class Permission(Flag)`: C, R, U, D, S, with `from_letters()` and `to_letters()` in
    canonical c-r-u-d-s order. Treat `NONE` as invalid for a scope.
  - `Constraint`:
    - fields `name: str` and `value: str`, both "non-empty, percent-decoded once";
    - an `experimental` property that is True when the name contains `:` or `.`, or equals
      `_filter`.
  - `ResourceScope`:
    - fields: `context`, `resource_type` (`"*"` or a type name), `permissions` (non-empty),
      `constraints: frozenset[Constraint]` (AND semantics), and `syntax`;
    - `raw: str` declared with `field(compare=False, hash=False)`;
    - `__post_init__` validation;
    - `is_wildcard`, `is_constrained`, `experimental`;
    - `covers(other)` per research R6;
    - `to_v2()`, `to_v1() -> str | None`.
  - `LaunchScope`: `context_type: str | None`, `role: str | None`, and `raw` (excluded from
    comparison).
  - `IdentityScope(name)`, `RefreshScope(name)`, `CustomScope(value)`,
    `UnrecognizedScope(value)`.
  - `Scope: TypeAlias` union of all of the above.

  This makes T013 and T015 pass.
- [X] T022 Implement `src/fracm/scopes/scope_set.py` with a frozen `ScopeSet`:
  - `scopes: frozenset[Scope]`, `issues: tuple[ScopeIssue, ...]`, `requested_syntax`.
  - `__iter__`, `__len__`, `__contains__`.
  - `resource_scopes(context=None)`, `launch_scopes()`, `has_identity(name)`,
    `has_refresh(name)`, and the `errors` and `warnings` properties.
  - `union(other)`.
  - `covers(other)`: every scope in `other` is covered by some scope in `self`. Non-resource scopes
    use equality.
  - A classmethod `of(*scopes)` for tests.

  Add unit tests in `tests/unit/scopes/test_scope_set.py` before implementing.
- [X] T023 Create `src/fracm/scopes/__init__.py` with a module docstring and an `__all__` that is
  filled in as each story lands. It initially exports the model, errors and ScopeSet names.

**Checkpoint**: The foundation tests pass at 100% coverage of the foundational modules, and the
user story phases can start.

---

## Phase 3: User Story 1 - Parse and validate a scope string (Priority: P1) 🎯 MVP

**Goal**: Turn any raw `scope` string into a typed `ScopeSet` with per-token reason codes
(FR-001–FR-009).

**Independent Test**: `uv run pytest tests/unit/scopes/test_parser.py
tests/unit/scopes/test_parser_errors.py tests/conformance -k US1`. Every IG example classifies
correctly and every invalid edge case returns its documented `ReasonCode`.

### Tests for User Story 1 (write first, must fail)

- [X] T024 [P] [US1] Create `tests/conformance/statements.toml`, a catalogue of every
  scope-related SHALL, SHOULD and MAY statement and example on the IG scopes page, with ids
  `SMART-SCOPES-01`… plus a short quote and the section anchor. Include at least:
  - v2 grammar and the cruds order;
  - v1→v2 mapping;
  - write does not imply read;
  - `*` covers future types;
  - granular `?param=value`;
  - experimental modifiers, chaining and `_filter`;
  - launch, `launch/patient`, `launch/encounter`, `launch/<type>` lowercase, and `role` (one per
    scope, URI unless IG-defined);
  - openid and fhirUser;
  - offline_access and online_access;
  - extension scopes (`__` or URI);
  - URI representation prefixes;
  - patient scopes require patient context;
  - SHOULD return v1 when v1 is requested;
  - the scope response is authoritative.
- [X] T025 [P] [US1] Write `tests/conformance/test_scopes_ig.py` (parsing part). It has one test
  per catalogued parsing statement or example, each marked `@pytest.mark.smart("SMART-SCOPES-NN")`.
  The cases include spec Story 1 acceptance scenarios 1–8 verbatim, for example:
  - `launch/patient patient/Observation.rs openid fhirUser offline_access` gives five scopes
    classified as LAUNCH, RESOURCE(patient, Observation, R|S), IDENTITY openid, IDENTITY fhirUser,
    and REFRESH offline.
  - `http://smarthealthit.org/fhir/scopes/patient/*.r` is equal to `patient/*.r`.
- [X] T026 [P] [US1] Write `tests/unit/scopes/test_parser.py` covering the positive parses:
  - every in-order permission subsequence (all 31 non-empty subsets of cruds);
  - v1 `.read`, `.write` and `.*` with `syntax=V1`;
  - wildcard;
  - constraints that contain `|` and `:`;
  - percent-encoded constraint values decoded once (`%257C` → `%7C`, not `|`);
  - a literal `+` that is preserved;
  - repeated parameter names kept as an AND;
  - launch with an absolute-URI role;
  - `__custom` and `https://` custom scopes;
  - the OIDC URI form `http://openid.net/specs/openid-connect-core-1_0#openid` is equal to
    `openid`;
  - `profile` is an identity scope;
  - `email` is an `UnrecognizedScope`;
  - empty or whitespace-only input gives an empty ScopeSet;
  - tabs and newlines give a `non-space-separator` warning;
  - `requested_syntax` is V1 if any resource scope is V1.
- [X] T027 [P] [US1] Write `tests/unit/scopes/test_parser_errors.py`, parametrised over every spec
  Edge Case:

  | Input | ReasonCode |
  |---|---|
  | `Patient/Observation.rs` | unknown-context |
  | `patient/observation.rs` | unknown-resource-type (also with `validate_resource_types=False`, because the shape `[A-Z][A-Za-z]*` is always checked) |
  | `patient/Obs3rvation.rs` | unknown-resource-type (shape, validation off) |
  | `patient/Foo.rs` | unknown-resource-type (validation on) / valid (`validate_resource_types=False`) |
  | `patient/.rs` | missing-resource-type |
  | `patient/Observation.` | empty-permissions |
  | `patient/Observation.dus` and `.sr` | permissions-out-of-order |
  | `.rrs` | duplicate-permissions |
  | `.x` | invalid-permissions |
  | `patient/Observation.rs?` | invalid-constraint |
  | `?category=` | invalid-constraint |
  | `?=x` | invalid-constraint |
  | `?category=%ZZ` and invalid UTF-8 | invalid-constraint |
  | `launch/Patient` | launch-type-not-lowercase |
  | `launch/relatedperson?role=a&role=b` | multiple-roles |
  | `launch/patient?foo=bar` | invalid-launch-scope |
  | `launch/relatedperson?role=friend` | invalid-role (not IG-defined, not a URI) |
  | a token containing `"` or `\` or a control char | invalid-characters |
  | more than `max_scopes` tokens | too-many-scopes |
  | longer than `max_length` | scope-string-too-long |

  Also assert:
  - `patient/*.rs?category=x` gives the warning `wildcard-with-constraint`;
  - `?code:in=…` gives the warning `experimental-constraint`;
  - one invalid token does not prevent the others from parsing (FR-006);
  - `parse_scope()` raises `ScopeSyntaxError` with `.issue.code` set.

### Implementation for User Story 1

- [X] T028 [US1] Implement `src/fracm/scopes/_grammar.py` (private). It contains precompiled
  anchored regexes:
  - `NQCHAR_TOKEN = r"[\x21\x23-\x5B\x5D-\x7E]+"`;
  - `RESOURCE_SHAPE = r"(?P<ctx>[^/]+)/(?P<type>[^.?]*)\.(?P<perm>[^?]*)(?:\?(?P<query>.*))?"`;
  - `V2_PERMS` (in-order subsequence check implemented as a function, not a regex);
  - `V1_PERMS = {"read","write","*"}`;
  - `LAUNCH = r"launch(?:/(?P<type>[^?]+)(?:\?(?P<query>.*))?)?"`;
  - `LAUNCH_TYPE = r"[a-z][a-z0-9]*"`;
  - `RESOURCE_TYPE_SHAPE = r"\*|[A-Z][A-Za-z]*"`, always enforced, even when
    `validate_resource_types=False`;
  - `PARAM_NAME = r"[A-Za-z0-9_.:-]+"`;
  - the URI prefix constants `SMART_URI_PREFIX = "http://smarthealthit.org/fhir/scopes/"` and
    `OIDC_URI_PREFIX = "http://openid.net/specs/openid-connect-core-1_0#"`;
  - an absolute-URI check via `urllib.parse.urlsplit` (scheme and netloc, or a `urn:` scheme);
  - `IG_DEFINED_ROLES: frozenset[str]`, empty for v2.2.0, with a comment explaining it.

  Follow the grammar in contracts/scope-grammar.md exactly.
- [X] T029 [US1] Implement `src/fracm/scopes/parser.py`:
  - A frozen `ParseOptions(fhir_version=FhirVersion.R4, validate_resource_types=True,
    max_scopes=1000, max_length=32768)`.
  - `parse_scope(token, /, *, options)` uses the classification order from research R3: URI
    normalisation → charset → resource (v2, then v1) → launch → identity → refresh → custom →
    unrecognised. It raises `ScopeSyntaxError`.
  - `parse_scopes(value, /, *, options)`:
    - Checks length and count limits first. When a limit is hit, it returns a ScopeSet holding only
      that issue.
    - Splits on any whitespace, but emits `non-space-separator` if a non-space separator appeared.
    - Collects issues without stopping.
    - Sets `requested_syntax`.
    - Emits the warnings `wildcard-with-constraint` and `experimental-constraint`.
  - Constraint parsing: split on `&`, then on the first `=`, then `urllib.parse.unquote(...,
    errors="strict")` exactly once. Catch `UnicodeDecodeError` and report it as
    `invalid-constraint`.
  - Make T025–T027 pass.
- [X] T030 [US1] Export `ParseOptions`, `parse_scope` and `parse_scopes` (plus all model and error
  names) from `src/fracm/scopes/__init__.py` `__all__`.

**Checkpoint**: US1 is fully functional and could ship as an MVP parser.

---

## Phase 4: User Story 2 - Decide whether a granted scope set permits a FHIR operation (Priority: P2)

**Goal**: `check_access()` returns DENY, ALLOW, ALLOW_WITH_CONSTRAINTS or NOT_DETERMINABLE
(FR-010–FR-013).

**Independent Test**: `uv run pytest tests/unit/scopes/test_access.py
tests/unit/scopes/test_access_table.py`. The decision table has at least 200 rows and every one
passes (SC-003).

### Tests for User Story 2 (write first, must fail)

- [X] T031 [P] [US2] Write `tests/unit/scopes/test_access.py` with spec Story 2 acceptance
  scenarios 1–8 verbatim, plus:
  - `SEARCH_SYSTEM` with `resource_type=None` is ALLOW only when a `*` scope with `s` exists in
    that context;
  - OPERATION, BATCH and TRANSACTION give NOT_DETERMINABLE;
  - `resource_type=None` for a type-level interaction raises `ValueError`;
  - `alternatives` is deterministically sorted;
  - `matched` lists the justifying scopes;
  - `bool(decision)` is correct.

  Mark the relevant tests `@pytest.mark.smart(...)` for write-not-read, wildcard-future-types and
  context separation.
- [X] T032 [P] [US2] Write `tests/unit/scopes/test_access_table.py`. Generate the table with
  `itertools.product` over:
  - contexts {patient, user, system};
  - interactions (all 14);
  - granted permission letters {c, r, u, d, s, rs, cud, cruds};
  - type {exact, wildcard, other-type};
  - constraint {none, one, two-alternatives, mixed-with-unconstrained}.

  Compute the expected value with an independent oracle written in the test from the FR-011 table
  (do not reuse the implementation). Assert at least 200 rows.

### Implementation for User Story 2

- [X] T033 [US2] Implement `src/fracm/scopes/access.py`:
  - `class Interaction(StrEnum)` with the 14 members from data-model.md.
  - A private `_REQUIRED: Mapping[Interaction, Permission | None]` implementing the FR-011 table:

    | Interactions | Permission |
    |---|---|
    | CREATE | C |
    | READ, VREAD, HISTORY_INSTANCE | R |
    | UPDATE, PATCH | U |
    | DELETE | D |
    | SEARCH_TYPE, SEARCH_SYSTEM, HISTORY_TYPE, HISTORY_SYSTEM | S |
    | OPERATION, BATCH, TRANSACTION | None |

  - `class AccessOutcome(StrEnum)`.
  - A frozen `AccessDecision(outcome, alternatives: tuple[frozenset[Constraint], ...], matched:
    tuple[ResourceScope, ...])` with `__bool__`.
  - `check_access(granted, *, context, interaction, resource_type)`:
    1. Filter to resource scopes in the same context whose type is `*` or equal to
       `resource_type`, and that hold the required permission.
    2. If any of them is unconstrained, return ALLOW.
    3. Else, if any are constrained, return ALLOW_WITH_CONSTRAINTS with alternatives that are
       de-duplicated, with supersets removed, and sorted.
    4. Else return DENY.

  Make T031 and T032 pass.
- [X] T034 [US2] Export `Interaction`, `AccessOutcome`, `AccessDecision` and `check_access` from
  `src/fracm/scopes/__init__.py`.

**Checkpoint**: US1 and US2 both work on their own.

---

## Phase 5: User Story 3 - Negotiate the granted scope set (Priority: P3)

**Goal**: `negotiate()` and `check_refresh_scope()` per FR-014–FR-019, including the clarified
FR-014a (wildcard narrowing), FR-014b (unrecognised scopes) and FR-016 (lenient default, strict
optional). Negotiation needs deterministic canonical rendering, so this phase also builds the core
of `render.py` (canonicalisation plus v1/v2 rendering). US4 later adds URI rendering and the
round-trip properties.

**Independent Test**: `uv run pytest tests/unit/scopes/test_negotiation.py
tests/unit/scopes/test_render_core.py`.

### Tests for User Story 3 (write first, must fail)

- [X] T035 [P] [US3] Write `tests/unit/scopes/test_render_core.py` with spec Story 4 scenarios 1–3
  (merge `r`+`s`→`rs`, subsumption by `*`, order independence).
  - Canonical ordering: identity, then launch, then refresh, then resource (sorted by context in
    patient, user, system order, then type with `*` first, then constraints), then custom, then
    unrecognised.
  - v1 rendering: `rs` renders as `.read` when `syntax=V1`, and a constrained scope stays v2.
- [X] T036 [P] [US3] Write `tests/unit/scopes/test_negotiation.py`:
  - Spec Story 3 acceptance scenarios 1–7 verbatim. Scenario 7 is the wildcard narrowing:
    requested `patient/*.rs`, allowed `patient/Observation.rs patient/Condition.r`, granted
    `patient/Condition.r patient/Observation.rs` with the drop code `wildcard-narrowed`.
  - Supported-set intersection (`not-supported-by-server`, `permissions-reduced-by-server`).
  - Consent as a callable and as a ScopeSet (`consent-denied`).
  - FR-014b: `email` is granted only when it is in both allowed and supported, and otherwise
    dropped as `invalid-in-request`.
  - Strict policy raises `InvalidScopeError` with the issues and drops.
  - `online_access` together with `offline_access` grants offline and drops online as
    `superseded`; `prefer_offline=False` inverts this.
  - `fhirUser` without `openid` produces a `ScopeIssue` with code `fhiruser-without-openid` and
    severity WARNING in `result.issues`, and `requirements.fhir_user_claim` is False.
  - `LaunchRequirements`:
    - `patient` is True for any granted `patient/` scope, even without `launch/patient`;
    - a requested `launch/patient` that the client is not allowed is dropped and does not set
      `patient`, because requirements come from the granted set only (FR-019);
    - `ehr_launch` is True for bare `launch`;
    - `other` lists `launch/imagingstudy`.
  - `scope_string` equals `render_scopes(granted, syntax=requested_syntax)`.
  - An empty request gives `scope_string == ""`.
  - Refresh:
    - `check_refresh_scope` with a subset returns the narrowed set;
    - with a superset it raises `ScopeNotSubsetError` with `.excess`;
    - an empty request returns the original (FR-018).

  Mark the relevant tests `@pytest.mark.smart(...)`.

### Implementation for User Story 3

- [X] T037 [US3] Implement the core of `src/fracm/scopes/render.py`:
  - `canonicalize(scopes) -> ScopeSet`: de-duplicate, merge permissions for the same
    (context, type, constraints), and drop any scope covered by another.
  - `render_scopes(scopes, *, syntax=None, uri=False) -> str`: produces the deterministic order
    from T035. `syntax=V1` uses `to_v1()` when it is not None. Constraint rendering
    percent-encodes only `&`, `%`, space and non-NQCHAR characters, so that parse(render(x)) is
    equal to x.

    For `uri=True`, raise `NotImplementedError("URI rendering lands in US4")` behind a
    `# pragma: no cover` comment that is removed in T042.

  Make T035 pass.
- [X] T038 [US3] Implement `src/fracm/scopes/negotiation.py`:
  - `NegotiationPolicy(StrEnum)`.
  - A frozen `NegotiationOptions(policy=LENIENT, prefer_offline=True, fhir_version=R4,
    validate_resource_types=True)`.
  - A frozen `Drop(requested: Scope | str, code: ReasonCode, granted_instead: tuple[Scope, ...])`.
  - A frozen `LaunchRequirements(ehr_launch, patient, encounter, other, id_token,
    fhir_user_claim, refresh)`.
  - A frozen `NegotiationResult(granted, dropped, requirements, scope_string, issues)`, where
    `issues` holds the parse issues from the request plus negotiation warnings.
  - `negotiate(requested, *, allowed, supported=None, consent=None, options)` follows the research
    R6 pipeline:
    - resource-scope intersection: permissions intersected; constraints narrowed (take the
      constrained side's constraints when one side is unconstrained; drop when both are
      constrained with different values);
    - the FR-014a wildcard rule: keep `*` only when the allowed set has `*` for that context,
      otherwise expand to the explicit allowed types, each with intersected permissions;
    - the FR-014b rule for unrecognised scopes;
    - the FR-016 policies;
    - the online/offline resolution;
    - `LaunchRequirements` (FR-019);
    - canonical granted set plus `scope_string` (FR-017).
  - `check_refresh_scope(requested, *, original)` (FR-018).

  Make T036 pass.
- [X] T039 [US3] Export `negotiate`, `check_refresh_scope`, `NegotiationOptions`,
  `NegotiationPolicy`, `NegotiationResult`, `Drop`, `LaunchRequirements`, `canonicalize` and
  `render_scopes` from `src/fracm/scopes/__init__.py`.

**Checkpoint**: US1, US2 and US3 all work, and the authorization server feature can build on
negotiation.

---

## Phase 6: User Story 4 - Canonicalize and render scope sets (Priority: P4)

**Goal**: URI rendering (FR-022), plus the property-based guarantees for round-trip, idempotence
and size (FR-020, FR-021, SC-005).

**Independent Test**: `uv run pytest tests/unit/scopes/test_render_uri.py tests/property`.

### Tests for User Story 4 (write first, must fail)

- [X] T040 [P] [US4] Write `tests/unit/scopes/test_render_uri.py`:
  - Spec Story 4 scenario 4: `patient/*.r openid` renders as
    `http://openid.net/specs/openid-connect-core-1_0#openid
    http://smarthealthit.org/fhir/scopes/patient/*.r` in canonical order.
  - Launch scopes use the SMART prefix.
  - Custom and unrecognised scopes are rendered verbatim.
  - URI output parses back to an equal set.
- [X] T041 [P] [US4] Write the Hypothesis strategies in `tests/property/strategies.py`:
  - `resource_scopes()`: contexts, a sample of real types from `resource_types(R4)` plus `*`,
    non-empty permission flags, 0–3 constraints with values drawn from NQCHAR including `|`, `:`,
    `%` and `&`;
  - `launch_scopes()`, `identity_scopes()`, `refresh_scopes()`, `custom_scopes()`;
  - `scope_sets()`.

  Then write `tests/property/test_invariants.py` covering data-model.md invariants 1–6:
  1. Round-trip: `parse(render(s)) == canonicalize(s)`, for both v2 and URI forms.
  2. Render is idempotent and does not depend on order (shuffle the input).
  3. `covers` is reflexive and transitive.
  4. Negotiation safety: the granted set is covered by requested ∩ allowed ∩ supported.
  5. Canonical minimality, and equal access with a sampled `check_access` probe.
  6. `check_access` is monotone.
  7. SC-005: `len(render_scopes(canonicalize(s))) <= len(render_noncanonical(tokens))`.

  Define `render_noncanonical(tokens: Sequence[str]) -> str` in `tests/property/strategies.py` as
  `" ".join(tokens)`: the generated raw tokens in their original order, with no merging or
  de-duplication. Generate `s` by parsing that same string.

### Implementation for User Story 4

- [X] T042 [US4] Extend `render_scopes(..., uri=True)` in `src/fracm/scopes/render.py`:
  - resource and launch scopes get the `SMART_URI_PREFIX`;
  - identity scopes get the `OIDC_URI_PREFIX`;
  - refresh, custom and unrecognised scopes are rendered verbatim.

  Remove the T037 `NotImplementedError` stub and pragma. Fix any round-trip defects the
  properties in T041 find.

**Checkpoint**: All four stories are complete.

---

## Phase 7: Polish & Cross-Cutting Concerns

- [X] T043 [P] Write `tests/benchmarks/test_scope_perf.py`, marked `benchmark` (SC-004):
  - 20-scope parse plus canonicalize: assert a mean under 1 ms.
  - 1,000-scope, ~32 KB string parse: assert a mean under 50 ms.

  Run with `uv run pytest -m benchmark --benchmark-only`.
- [X] T044 [P] Finish the conformance mapping: make sure every entry in
  `tests/conformance/statements.toml` has at least one `@pytest.mark.smart` test across the unit
  and conformance suites. Run `uv run python tools/traceability.py` to generate
  `specs/001-smart-scope-parser/traceability.md`, then confirm `--check` passes (SC-007). Add a
  `traceability --check` step to `.github/workflows/ci.yml`.
- [X] T045 [P] Add an import-isolation test in `tests/unit/test_no_heavy_imports.py`:
  - Run a subprocess `python -X importtime -c "import fracm.scopes"`.
  - Assert that `fastapi`, `sqlalchemy`, `pydantic` and `fhir` do not appear in `sys.modules` after
    the import (FR-024).
  - Assert that the import time is under 50 ms.
- [X] T046 [P] Write the public API documentation: module docstrings with examples (doctest-able)
  in `src/fracm/scopes/__init__.py`, and add `--doctest-modules` for `src/fracm/scopes` to the
  pytest addopts. Update the README scopes section to match quickstart.md.
- [X] T047 Update `CHANGELOG.md` under `Unreleased`: Added — `fracm.scopes` (parse, access,
  negotiate, render) and `fracm.fhir` (FhirVersion, resource types).
- [X] T048 Run the full quickstart.md validation:
  - `uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run pyright &&
    uv run pytest`;
  - the quickstart smoke-test script;
  - `uv build`.

  Every check must pass with 100% branch coverage. Record the results in the PR description.

---

## Dependencies & Execution Order

### Phase dependencies

- **Setup (Phase 1)**: No dependencies. T001 must run first, because hatch-vcs needs git. T008
  runs after T002–T007.
- **Foundational (Phase 2)**: Depends on Setup and blocks all stories. T016 → T017 → T018 → T019.
  T020 → T021 → T022 → T023.
- **US1 (Phase 3)**: Depends on Foundational.
- **US2 (Phase 4)**: Depends on Foundational. Its tests build `ScopeSet`s with `ScopeSet.of(...)`,
  so it can start in parallel with US1. Its conformance cases that parse strings depend on T029.
- **US3 (Phase 5)**: Depends on US1 (it parses the requested strings) and on Foundational.
- **US4 (Phase 6)**: Depends on US3's `render.py` core (T037) and on US1 (round-trip parsing).
- **Polish (Phase 7)**: Depends on all stories.

### Story dependency graph

```text
Setup → Foundational ─┬─> US1 (P1, MVP) ─┬─> US3 (P3) ──> US4 (P4) ──> Polish
                      └─> US2 (P2) ───────┘
```

### Within each story

The tests come first and must fail. Then implement in this order: model → grammar → logic →
exports. The story is complete when its checkpoint passes.

## Parallel Opportunities

- Setup: T003–T007, T009 and T010 run in parallel after T002.
- Foundational tests: T011–T015 run in parallel. T016 and T020 run in parallel.
- US1 tests: T024–T027 run in parallel.
- US2 tests: T031 and T032 run in parallel. US2 as a whole can run alongside US1.
- US3 tests: T035 and T036 run in parallel.
- US4 tests: T040 and T041 run in parallel.
- Polish: T043–T046 run in parallel.

### Example: User Story 1

```text
Task: "T025 [US1] conformance parsing tests in tests/conformance/test_scopes_ig.py"
Task: "T026 [US1] positive parser tests in tests/unit/scopes/test_parser.py"
Task: "T027 [US1] parser error tests in tests/unit/scopes/test_parser_errors.py"
# then sequentially: T028 → T029 → T030
```

### Example: User Story 2 (alongside US1)

```text
Task: "T031 [US2] tests/unit/scopes/test_access.py"
Task: "T032 [US2] tests/unit/scopes/test_access_table.py"
# then: T033 → T034
```

## Implementation Strategy

### MVP first (User Story 1 only)

1. Phase 1 Setup, then Phase 2 Foundational.
2. Phase 3 (US1). Validate with the US1 independent test. This gives a usable, typed SMART scope
   parser.

### Incremental delivery

1. Setup + Foundational + US1: the parser (MVP).
2. Add US2: access decisions, ready for the future guard feature.
3. Add US3: negotiation, ready for the authorization server feature.
4. Add US4: URI rendering and the property guarantees.
5. Polish: benchmarks, traceability, docs, CHANGELOG.

## Notes

- [P] means different files and no dependency on an incomplete task.
- Every task keeps the 100% branch coverage gate green when its phase ends. Do not lower
  `fail_under`.
- Commit after each task or logical group. Each commit message references the task ids.

## Implementation Notes (2026-12-02)

These are the places where the implementation differs from the task text above:

- **Registry module renamed.** `fracm/fhir/resource_types.py` became `fracm/fhir/registry.py`,
  because the old module name was hidden by the `resource_types()` function that `fracm.fhir`
  exports. The public API is unchanged: `fracm.fhir.resource_types()` and `is_resource_type()`.
- **T037/T042: URI rendering built in T037.** It was implemented directly in T037, so the
  `NotImplementedError` stub and its pragma were never added. This also resolves analysis
  finding C2.
- **`ResourceScope.syntax` excluded from equality.** It is presentation-only and no longer used
  for equality or hashing, because `.read` and `.rs` are equivalent (SMART-SCOPES-11).
  `ScopeSet.covers()` pools permissions across scopes, so `Observation.r` together with
  `Observation.s` covers `Observation.rs` (SMART-SCOPES-07).
- **T043: benchmark input.** The large benchmark uses 1,000 scopes in about 31 KB, which is
  within the default `max_length`.
- **Measured results:**
  - 4,315 tests pass with 100% line and branch coverage on Python 3.15 and 3.11.
  - SC-004: a typical request averages 0.13 ms; the 1,000-scope request averages 5.1 ms.
  - Traceability: 24/24 statements linked to tests.
