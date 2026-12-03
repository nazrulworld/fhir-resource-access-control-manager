---

description: "Task list for 005-resource-server-guard"
---

# Tasks: Resource-Server Guard

**Input**: Design documents from `specs/005-resource-server-guard/`

**Prerequisites**: plan.md, spec.md (5 stories, 7 clarifications), research.md (R1–R13),
data-model.md, contracts/http-behaviour.md, contracts/python-api.md, quickstart.md

**Tests**: REQUIRED (Constitution III: test-first, 100% line and branch coverage; SC-007
traceability). In each story phase, write the tests first. They MUST fail before the
implementation.

**Organization**:

| Story | Topic | Priority |
|---|---|---|
| US1 | Only valid tokens for this FHIR server reach FHIR data (MVP) | P1 |
| US2 | Scopes decide what each request may do | P2 |
| US3 | Patient-context tokens only see their patient | P3 |
| US4 | Granular scopes narrow results | P4 |
| US5 | The FHIR server knows who is calling | P5 |

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependency on unfinished tasks).
- **[Story]**: US1–US5. Paths are relative to the repository root.

## Conventions for every task

- Follow `contracts/` exactly. Every public object gets a Google-style docstring citing
  scopes-and-launch-context.html, RFC 6750 or the FHIR RESTful API section it implements.
- `fracm.guard` MUST NOT import fastapi, starlette or sqlalchemy (the middleware is raw ASGI).
- **Fail closed** everywhere (research R4, R9, R10): an unknown case refuses, never allows.
- Error bodies are the fixed `OperationOutcome`s of contracts/http-behaviour.md; they never contain
  token values, never name the failed check, never reveal whether a resource exists.
- Tokens, their digests and `jti`s never appear in logs, events, exception messages or `repr`s.
- Tie conformance tests to statements with `@pytest.mark.smart("<ID>")` (decorators only; the
  traceability tool does not read `pytest.param` marks).
- Tests share fixtures from `tests/support/guard.py`: settings and tokens per scope set (T011),
  and `guarded_app(...)` = `GuardMiddleware` over the reference FHIR server (T017).

---

## Phase 1: Setup

- [X] T001 Add `GuardEndpoint` (`base_url: str` normalised with `normalize_base_url`,
  `fhir_version: FhirVersion`) and `GuardSettings` to `src/fracm/config/settings.py` exactly as
  data-model.md §1: `issuer`; `endpoints` "≥ 1; each `base_url` normalised and unique";
  `validation: Literal["in-process", "introspection", "local-jwt"]` (required, no default);
  `introspection_endpoint` and `resource_server_credential: SecretStr` "required for
  `introspection`"; `jwks_uri` "required for `local-jwt` unless an in-process key provider is
  given" (enforced by `LocalJwtValidator`, not the model); `introspection_cache_seconds`
  "0 ≤ x ≤ 60" default 0; `leeway_seconds` "0 ≤ x ≤ 60" default 0; `timeout_seconds`
  "0 < x ≤ 30" default 2.0; `max_body_bytes` "≥ 1 KiB" default 10 MiB; `allow_query_token`,
  `allow_form_token` default False. URL rules reuse `_url_problem` (https, or http loopback with
  `allow_http_loopback`). Export from `src/fracm/config/__init__.py`. Tests in
  `tests/unit/config/test_guard_settings.py` for every bound and cross-field rule.
- [X] T002 [P] Create `tools/gen_compartments.py`: download
  `https://hl7.org/fhir/R4/compartmentdefinition-patient.json` and
  `https://hl7.org/fhir/R5/compartmentdefinition-patient.json`, keep `resource[].code` with a
  non-empty `param` list (`{def}` kept for `Patient`), and write
  `src/fracm/fhir/compartments.py` with `patient_compartment(version: FhirVersion) ->
  Mapping[str, tuple[str, ...]]` (R4 → 4.0.1 data, R5 → 5.0.0 data; read-only
  `MappingProxyType`), a header with both URLs and the download date, and `__all__`. `--check`
  regenerates into memory and exits 1 on any difference. Run it, commit the generated file, export
  `patient_compartment` from `src/fracm/fhir/__init__.py`, and add
  `tests/unit/fhir/test_compartments.py` (Observation → includes `subject` and `performer`;
  Patient → `{def}`; Medication and Practitioner absent; R4 and R5 differ where HL7 differs).
- [X] T003 [P] Create `tests/conformance/guard.toml` (`feature = "005-resource-server-guard"`)
  with statements `SMART-GUARD-01…` (scopes-and-launch-context.html for resource servers: scope
  grants per interaction and context; v1 equivalence; `patient/` limited to the patient in
  context; granular scopes limit to matching resources; wildcards; `user/` needs user rights;
  `system/` not patient-limited; launch context from the token) and `RFC6750-01…` (§2.1 header
  presentation; §2.2/§2.3 form/query only if allowed; §3 `WWW-Authenticate` with realm; §3.1
  `invalid_token` 401, `insufficient_scope` 403 with `scope`, `invalid_request` 400; no error code
  without credentials). Add `tests/conformance/test_guard_conformance.py` with
  `test_catalogue_is_well_formed()` (pattern of `test_backend_services_conformance.py`).
- [X] T004 [P] Add `"guard"` to the pure-package list in `tests/architecture/test_layering.py`
  and add a test that no module under `src/fracm/guard` imports `starlette` or `fastapi`.

---

## Phase 2: Foundational (blocks every story)

- [X] T005 [P] Create `src/fracm/guard/context.py` per data-model.md §4–§5: `PatientMembership`,
  `SearchConstraint`, `RequiredConstraint` (closed union), `EnforcementCapabilities`
  (`patient_membership: bool = False`, `search_constraints: bool = False`), `AccessContext` with
  `acknowledge(constraint)` (raises `ValueError` for a constraint not in `required`) and
  `unacknowledged`, `GuardNotRun`, `access_context(scope)` reading `scope["fracm.guard"]`
  (raises `GuardNotRun` when absent). Tests in `tests/unit/guard/test_context.py`.
- [X] T006 [P] Create `src/fracm/guard/errors.py` (research R5): `IssueCode`, `ReasonCode`
  (data-model.md §6 values), `operation_outcome(code, diagnostics) -> bytes`
  (`application/fhir+json`), `bearer_challenge(realm, *, error=None, scope=None) -> str`
  (RFC 6750 §3 quoting), and one fixed diagnostics text per status of
  contracts/http-behaviour.md. Tests in `tests/unit/guard/test_errors.py`, including that no
  diagnostics text contains a placeholder for token content.
- [X] T007 [P] Create `src/fracm/guard/events.py` (research R12, data-model.md §8):
  `GuardEventType`, `GuardEvent` (frozen), `GuardEventListener` Protocol, `dispatch` reusing the
  isolation pattern of `fracm.authz.events.dispatch` (listener errors logged, never raised).
  Tests in `tests/unit/guard/test_events.py`.
- [X] T008 [P] Write `tests/unit/guard/test_request.py` first: one test per row of the research R3
  table (R4 and R5), `POST _search` form merging, `Patient/[id]/[type]` compartment searches,
  conditional create (`If-None-Exist`), conditional update/patch/delete, `$op` at three levels,
  batch and transaction from `Bundle.type` (and a non-Bundle body → malformed), public paths,
  unknown resource type, `..` segments, empty segments, percent-encoding, trailing slashes, a path
  outside every endpoint (not handled).
- [X] T009 Implement `src/fracm/guard/request.py`: `FhirRequest` (data-model.md §2),
  `MalformedRequest`, `parse_fhir_request(method, path, query, *, endpoint, form=None, body=None)`
  using `fracm.fhir.is_resource_type` for the endpoint's version. T008 passes.
- [X] T010 [P] Create `src/fracm/guard/policies.py` (research R10): `PolicyDecision`
  (`allowed: bool`, `required: tuple[RequiredConstraint, ...] = ()`), Protocols
  `OperationPolicy`, `UserAccessPolicy`, `SharedResourcePolicy`, and defaults
  `RefuseAll` (operations, batches, transactions, system-level, `user/`) and `AllowAll`
  (shared resources). Tests in `tests/unit/guard/test_policies.py`.
- [X] T011 [P] Create `tests/support/guard.py`: `guard_settings(**overrides)` (one R4 endpoint
  `https://ehr.example.org/r4`, issuer `https://auth.example.org`), a `TokenFactory` that issues
  real tokens through `TokenService` for a given scope string, patient, encounter, `fhirUser`
  and client (public app and backend service). (The `guarded_app` helper needs
  `GuardMiddleware` and is added in T017.)
- [X] T012 [P] Write `tests/unit/guard/test_reference_server.py` first: the reference server
  stores resources in memory; supports read, vread, search (token, reference and `_id`
  parameters, `_include`), create, update, patch (JSON Patch), delete; applies
  `PatientMembership` and `SearchConstraint` from the access context and acknowledges them;
  answers 404 `OperationOutcome` for a by-id target that violates a constraint, identical to a
  missing resource (FR-013).
- [X] T013 Implement `src/fracm/guard/testing/server.py` (`ReferenceFhirServer`, raw ASGI,
  `EnforcementCapabilities(True, True)`) and `src/fracm/guard/testing/__init__.py`; compartment
  membership via `patient_compartment`. T012 passes.

**Checkpoint**: request parsing, context types, errors, events, policies and the reference server
are green.

---

## Phase 3: User Story 1 - Only valid tokens reach FHIR data (Priority: P1) 🎯 MVP

**Goal**: the middleware validates bearer tokens and refuses everything else before the FHIR
server runs.

**Independent test**: no / malformed / expired / revoked / foreign-audience / disabled-client
tokens → 401; valid token reaches the reference server; AS down → 503; public paths open.

### Tests (write first)

- [X] T014 [P] [US1] `tests/unit/guard/test_validation.py`: for `InProcessValidator` (active,
  expired, revoked, disabled client, unknown, `aud` ≠ requested base), `IntrospectionValidator`
  (`httpx.MockTransport`: active; inactive; `aud` mismatch; 5xx, timeout, malformed JSON →
  `AuthorizationServerUnavailable`; Bearer credential sent; cache 0 → every call introspects;
  cache 30 → reused until 30 s or token `exp`, whichever first; inactive answers never cached),
  `LocalJwtValidator` (RS256 `at+jwt`, wrong `typ`, unknown `kid` refetched once, `iss`, `aud`,
  `exp` with leeway 0 and 30, missing `scope`, `fhirContext` empty), and that no exception
  message contains the token.
- [X] T015 [P] [US1] `tests/e2e/test_guard_tokens.py` over `guarded_app`: every 401 row of
  contracts/http-behaviour.md with exact `WWW-Authenticate` values; header-only by default, query
  and form tokens accepted only when enabled, several presentations → 400 `invalid_request`;
  `metadata` and `.well-known/smart-configuration` reachable without a token; AS unreachable →
  503 with `Retry-After: 5`; two endpoints (`/r4`, `/r5`): a token issued for `/r4` is refused
  on `/r5` with `invalid_token`, and paths outside both endpoints pass through untouched
  (FR-019); `@pytest.mark.smart` tags for RFC6750 statements.

### Implementation

- [X] T016 [US1] Implement `src/fracm/guard/validation.py`: `ValidatedToken` (data-model.md §3),
  `TokenRejected`, `AuthorizationServerUnavailable`, `TokenValidator` Protocol,
  `InProcessValidator` (feature 004 `TokenInspector`; launch context from the record),
  `IntrospectionValidator` (httpx, `timeout_seconds`, Bearer `resource_server_credential`, cache
  keyed by SHA-256 of the token with lifetime `min(introspection_cache_seconds, exp - now)`),
  `LocalJwtValidator` (in-process `KeyProvider` or remote `jwks_uri` through
  `fracm.jose.JwksFetcher`). T014 passes.
- [X] T017 [US1] Create `src/fracm/guard/decision.py` with `Guard` and `GuardDecision`
  (`Allow`, `Refuse`) handling token extraction (FR-001), validation, audience = matched base
  (FR-019) and public paths; and `src/fracm/guard/asgi.py` with `GuardMiddleware` (matches the
  configured base paths, passes other paths through untouched, writes refusals as
  `OperationOutcome` responses, stores `AccessContext` in `scope["fracm.guard"]`). `Guard`
  accepts `request_parser: RequestParser = parse_fhir_request` (FR-020); define the
  `RequestParser` Protocol in `src/fracm/guard/request.py`. Export the public names from
  `src/fracm/guard/__init__.py`. Then add `guarded_app(*, settings=None, capabilities=
  EnforcementCapabilities(True, True), **guard_options)` to `tests/support/guard.py`, returning
  `GuardMiddleware(ReferenceFhirServer(...))` with an `InProcessValidator`. T015 passes for token
  cases.

**Checkpoint**: US1 complete: the guard is a working token gate.

---

## Phase 4: User Story 2 - Scopes decide each request (Priority: P2)

**Goal**: interactions, resource types and contexts are decided from scopes and policies.

**Independent test**: tokens with different scope sets against every interaction; outcomes match
the IG; `insufficient_scope` names a permitting scope.

### Tests (write first)

- [X] T018 [P] [US2] `tests/unit/guard/test_decision.py`: table of (scopes × interaction ×
  resource type × context) → allow / 403 for v2 and v1 scopes (`patient/Observation.rs`,
  `patient/Observation.read`, `system/*.rs`, `user/Observation.cruds`, wildcards); the 403
  `scope` attribute is a canonical v2 scope that would allow the request; operations, batch,
  transaction, system search/history → `OperationPolicy` (default refuse); `user/`-only
  decisions → `UserAccessPolicy` (default refuse, clarification 2); a policy's `required`
  constraints are carried into the context; a custom `request_parser` replaces the default
  mapping (FR-020).
- [X] T019 [P] [US2] Extend `tests/conformance/test_guard_conformance.py` with one
  `@pytest.mark.smart` test per `SMART-GUARD-*` scope statement, run end to end over
  `guarded_app`.

### Implementation

- [X] T020 [US2] Extend `Guard.decide` in `src/fracm/guard/decision.py`: context selection
  (`patient/` when the token has a patient-level grant covering the request, else `user/`, else
  `system/`), `fracm.scopes.check_access`, `NOT_DETERMINABLE` → `OperationPolicy`, `user/`
  → `UserAccessPolicy`, 403 with `bearer_challenge(..., error="insufficient_scope",
  scope=<rendered permitting scope>)`. T018 and T019 pass.

**Checkpoint**: US1 and US2 work; the guard enforces scopes but not yet patient isolation.

---

## Phase 5: User Story 3 - Patient-context tokens only see their patient (Priority: P3)

**Goal**: searches narrowed to the context patient; other patients refused; by-id membership and
write bodies enforced.

**Independent test**: patient P1 token through the reference server: P1 data only.

### Tests (write first)

- [X] T021 [P] [US3] `tests/unit/guard/test_patient.py`: `Patient/P1` allowed, `Patient/P2` →
  403 without lookup; `GET Patient` narrowed with `_id=P1`; compartment search without a patient
  parameter gets `patient=P1` (or `<param>=Patient/P1` when `patient` is not a compartment
  parameter of the type); a patient parameter naming P2 → 403; `Patient/P1/Observation` allowed,
  `Patient/P2/Observation` → 403; chained, `_has` and reverse-chained parameters → 403;
  conditional operations → 403; by-id read/vread/history/update/delete → `PatientMembership`
  required; no patient in context → 403; shared types: explicit `patient/Medication.rs` → allowed
  without restriction, `patient/*.rs` → 403, writes → 403, `SharedResourcePolicy` can refuse
  (clarification 3); undeclared `patient_membership` capability → 403 for requests needing it;
  `_include=Observation:performer` without a scope covering `Practitioner` → 403, while an
  allowed `_include`/`_revinclude` carries `PatientMembership` for the included type.
- [X] T022 [P] [US3] `tests/unit/guard/test_writes.py` (research R8): create/update bodies with a
  reference to P2 (relative, absolute same base, absolute other server), contained `Patient`, no
  Patient reference, `Patient` create, `Patient/P1` update with matching and mismatching `id` →
  allowed/403 as specified; JSON Patch touching a patient reference checked; `move`/`copy`/
  `remove` and FHIRPath Patch → `PatientMembership` required or 403 when undeclared; XML bodies →
  required or 403; body over `max_body_bytes` → 413; the body is replayed byte for byte.
- [X] T023 [P] [US3] `tests/unit/guard/test_middleware.py` (acknowledgement part): a handler that
  acknowledges every required constraint → response unchanged; one that forgets → 500
  `OperationOutcome` and a `CONSTRAINT_NOT_APPLIED` event; `access_context` raises `GuardNotRun`
  outside guarded paths.

### Implementation

- [X] T024 [US3] Implement patient narrowing in `src/fracm/guard/narrowing.py` using
  `patient_compartment` (research R6) and wire it into `Guard.decide`; query rewriting returns the
  narrowed query in `Allow`. T021 passes.
- [X] T025 [US3] Implement `src/fracm/guard/writes.py` (research R8) and body buffering/replay in
  `GuardMiddleware` (only for writes under `patient/` scopes; JSON content types only; limit
  `max_body_bytes`). T022 passes.
- [X] T026 [US3] Implement acknowledgement enforcement in `GuardMiddleware` (wrap `send`: on
  `http.response.start`, if `AccessContext.unacknowledged` is non-empty, replace the response with
  500 and emit the event) and capability checks before forwarding. T023 passes.

**Checkpoint**: US3 complete: patient isolation holds through the reference server.

---

## Phase 6: User Story 4 - Granular scopes narrow results (Priority: P4)

**Goal**: searches narrowed to granted values; mixed values reduced; inexpressible constraints
required or refused.

**Independent test**: `patient/Observation.rs?category=laboratory` against the reference server.

### Tests (write first)

- [X] T027 [P] [US4] `tests/unit/guard/test_narrowing.py` (research R7): no category → set to
  `laboratory`; `category=vital-signs` → 403 `insufficient_scope`; `category=laboratory,
  vital-signs` → narrowed to `laboratory` (clarification 5); two alternatives on the same
  parameter → union of values; one alternative with two parameters → both narrowed; alternatives
  over different parameters → `SearchConstraint` required or 403 when undeclared; modifiers
  (`:not`, `:missing`, `:above`) → required or 403; token matching rules (`code` vs
  `system|code`); by-id reads, writes and includes under constrained scopes → `SearchConstraint`.

### Implementation

- [X] T028 [US4] Implement granular narrowing in `src/fracm/guard/narrowing.py` and
  `SearchConstraint` emission in `Guard.decide` (combined with patient narrowing: both apply).
  T027 passes; the US4 scenarios of `test_guard_conformance.py` pass through the reference
  server.

**Checkpoint**: US4 complete.

---

## Phase 7: User Story 5 - The FHIR server knows who is calling (Priority: P5)

**Goal**: full access context, audit events and one-call wiring.

**Independent test**: allowed requests with patient, user and backend tokens expose the right
context; every decision emits one event without token values.

- [X] T029 [P] [US5] Extend `tests/unit/guard/test_middleware.py`: `AccessContext` fields for
  patient (EHR launch with `fhirContext`), user (`fhirUser`) and backend tokens; narrowed request
  visible in `context.request`; one `GuardEvent` per decision with the right type and reason code;
  no events dispatched when no listener is registered.
- [X] T030 [US5] Emit `GuardEvent`s from `Guard.decide` and the middleware (ALLOWED, REFUSED,
  TOKEN_REJECTED, UNAVAILABLE, CONSTRAINT_NOT_APPLIED). T029 passes.
- [X] T031 [US5] Add `SmartServer.guard(endpoints=None, **policies) -> Guard` to
  `src/fracm/server.py` (in-process validation with the server's `TokenInspector`; endpoints
  default to the server's own FHIR endpoints). Test in `tests/unit/test_server.py`.

**Checkpoint**: all stories complete.

---

## Phase 8: Polish & Cross-Cutting

- [X] T032 [P] Implement the conformance kit runner (FR-022): `src/fracm/guard/testing/fixtures.py`
  (two patients with Observations in two categories, a Medication, a Practitioner),
  `scenarios.py` (US3 and US4 scenarios as data), `runner.py` (`Seeder` Protocol, `TokenFactory`
  Protocol, `run_conformance(app, *, seeder, tokens, base_url) -> ConformanceReport`).
- [X] T033 Write `tests/guard_kit/test_kit.py`: the kit passes against `ReferenceFhirServer`; a
  deliberately broken server (ignores `PatientMembership`, or acknowledges without applying, or
  drops `SearchConstraint`) makes the kit report failures (SC-003, SC-004, SC-006).
- [X] T034 [P] `tests/e2e/test_guarded_fhir.py`: `smart_server` + `SmartServer.guard()` +
  reference server: standalone (patient), EHR launch (`fhirContext`), backend (`system/`) tokens
  behave as specified; revocation through `/revoke` refuses the next request (in-process) and the
  next request with `IntrospectionValidator` (cache 0). Add a `postgres`-marked variant of the
  in-process revocation case, using the testcontainers database (Constitution III).
- [X] T035 [P] `tests/benchmarks/test_guard_perf.py` (`benchmark` marker): sequential p95 of guard
  overhead (guarded minus unguarded request) < 5 ms with `InProcessValidator` on the in-memory
  backend and `LocalJwtValidator` (SC-005); no async fixtures (see feature 004 notes).
- [X] T036 [P] `tests/security/test_guard_leakage.py`: run every refusal and allow path with DEBUG
  logging and a recording listener; no token, digest or `jti` in logs, events or response bodies
  (SC-008).
- [X] T037 [P] Docs: README section "Protecting a FHIR server" (embedding, capabilities,
  acknowledgement, the kit), CHANGELOG *Added*, `examples/smart_server.py` with a guarded
  in-memory FHIR endpoint (reference server) under `/fhir`.
- [X] T038 Link every statement in `tests/conformance/guard.toml` to a passing test; regenerate
  `specs/005-resource-server-guard/traceability.md`; `uv run python tools/traceability.py --check`.
- [X] T039 Run every gate of quickstart.md (ruff, ruff format, mypy, pyright, pytest 100%,
  `tools/gen_compartments.py --check`, benchmark, traceability) and append "Implementation Notes"
  to this file.

---

## Dependencies & Execution Order

| Phase | Depends on | Notes |
|---|---|---|
| Setup (T001–T004) | — | All parallel; T002 needs network once |
| Foundational (T005–T013) | Setup | T008 → T009; T012 → T013; T013 needs T005 and T002; T011 holds no middleware-dependent helper (`guarded_app` comes with T017) |
| US1 (T014–T017) | Foundational | MVP |
| US2 (T018–T020) | US1 | `Guard.decide` grows in place |
| US3 (T021–T026) | US2 | needs scope decisions to know the context |
| US4 (T027–T028) | US3 | shares `narrowing.py` with US3 |
| US5 (T029–T031) | US1 (events), US3 (context) | can overlap with US4 |
| Polish (T032–T039) | All stories | T033 after T032 |

```text
Setup → Foundational → US1 (MVP) → US2 → US3 → US4 ─┐
                                    └──────→ US5 ────┴─> Polish
```

`src/fracm/guard/decision.py` is edited by T017, T020, T024, T028, T030 and
`src/fracm/guard/asgi.py` by T017, T025, T026, T030: serialize those tasks.

## Parallel Opportunities

- **Setup**: T001–T004 together.
- **Foundational**: T005, T006, T007, T008, T010, T011, T012 together; then T009 and T013.
- **US1**: T014 ∥ T015; then T016 → T017.
- **US2**: T018 ∥ T019; then T020.
- **US3**: T021 ∥ T022 ∥ T023; then T024 → T025 → T026.
- **Polish**: T032, T034, T035, T036, T037 together.

### Example: User Story 3

```text
Task: "T021 [US3] tests/unit/guard/test_patient.py"
Task: "T022 [US3] tests/unit/guard/test_writes.py"
Task: "T023 [US3] tests/unit/guard/test_middleware.py (acknowledgement)"
# then: T024 → T025 → T026
```

## Implementation Strategy

- **MVP**: Setup, Foundational, **US1**: a token gate that keeps unauthenticated and revoked
  callers away from FHIR data.
- **Incremental delivery**:
  1. US2: scope enforcement (least privilege).
  2. US3: patient isolation (the main privacy guarantee).
  3. US4: granular scopes.
  4. US5: access context, events, one-call wiring.
  5. Polish: conformance kit, e2e, benchmark, leakage, docs, traceability.
- **Notes**: keep the 100% coverage gate green at every checkpoint; commit per task group.


---

## Implementation Notes (T039, 2026-12-03)

**Final validation**

| Check | Result |
|---|---|
| ruff check / ruff format --check | clean |
| mypy --strict / pyright strict | clean (339 source files) |
| pytest (default run, incl. PostgreSQL) | 5376 passed, 100% line and branch coverage; stable across repeated runs |
| `tools/gen_compartments.py --check` | the committed table matches HL7 4.0.1 and 5.0.0 |
| `tools/traceability.py --check` | every statement linked; 005: 16/16 |
| `pytest -m benchmark` | guard overhead p95 0.13-0.16 ms (in-process and local JWT), SC-005 met |
| Conformance kit | passes against the reference server; catches servers that ignore patient membership, drop granular constraints, or apply nothing |

**Resolved limitation**: canonical scope rendering at token issuance used to drop an explicit
shared-type scope subsumed by a patient wildcard (`patient/*.rs patient/Medication.rs` became
`patient/*.rs`), so FR-014 refused Medication reads. Fixed after merge: `canonicalize` now keeps
explicit `patient/` scopes for types outside the Patient compartment
(`fracm.scopes.render.keeps_shared_scope`). Covered by
`tests/unit/guard/test_patient.py::test_explicit_shared_scopes_survive_a_patient_wildcard_at_issuance`.

**Deviations and refinements**

- T002: in R4 the Patient compartment's `Patient` entry lists only `link`; `{def}` exists only in
  R5. The guard handles `Patient` itself (`_id` narrowing, id checks), so nothing depends on it.
- T009: FHIR logical ids and version ids are validated against the FHIR `id` type, so reserved
  segments such as `_history` are never taken for ids.
- `parse_fhir_request` also takes `body` (batch vs transaction) and `headers` (conditional
  create); `Guard.decide` takes an `HttpRequest`. contracts/python-api.md is updated.
- `_include` under `patient/` scopes must name its target type (`Observation:performer:Practitioner`):
  without HL7 SearchParameter target data the guard cannot know what a two-part include reaches,
  so it refuses (fail closed). Under `system/`/`user/` scopes a two-part include needs a wildcard
  read scope.
- Token presentation in the query string or form body when not enabled answers 400
  `invalid_request` (RFC 6750 §3.1); enabled form/query tokens are removed before forwarding.
- The guard buffers the bodies of POST/PUT/PATCH requests to guarded paths (limit
  `max_body_bytes`), not only writes under `patient/` scopes: token-in-form, `_search` forms and
  batch detection need them too. Bodies are forwarded byte for byte unless a token is removed.
- The reference server had two bugs caught by its own tests (a shallow copy let a refused patch
  change stored data; `POST _search` form parameters were ignored). Both are fixed.
- A feature 004 test (`test_every_assertion_rejection_is_invalid_client_and_issues_nothing`) was
  flaky: `int()` truncation could pull a "61 s in the future" assertion under the 60 s tolerance.
  The margin is now 65 s. The same flaky test exists on the 004 branch (PR #1).


## Phase 9: Convergence

- [X] T040 Reconcile FR-016a with the body handling in `src/fracm/guard/asgi.py` and `src/fracm/guard/decision.py`: the guard buffers the bodies of all POST/PUT/PATCH requests to guarded paths (form tokens per FR-001, `POST _search` forms, batch vs transaction detection), not only writes, so amend the FR-016a sentence "Request bodies are read only to check writes (FR-013a)" in `specs/005-resource-server-guard/spec.md` to list these uses, keeping "never parses or filters response bodies" unchanged, per FR-016a (contradicts)
