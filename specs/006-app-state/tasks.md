---

description: "Task list for 006-app-state"
---

# Tasks: App State

**Input**: Design documents from `specs/006-app-state/`

**Prerequisites**: plan.md, spec.md (5 stories, 6 clarifications), research.md (R1–R13),
data-model.md, contracts/http-behaviour.md, contracts/python-api.md, quickstart.md

**Tests**: REQUIRED (Constitution III: test-first, 100% line and branch coverage; SC-006
traceability). In each story phase, write the tests first. They MUST fail before the
implementation.

**Organization**:

| Story | Topic | Priority |
|---|---|---|
| US1 | An app keeps a user's preferences in the EHR (MVP) | P1 |
| US2 | Each app reaches only the state it is trusted with | P1 |
| US3 | The capability is discoverable | P2 |
| US4 | Malformed or oversized state is rejected | P2 |
| US5 | Integrators keep control of the store | P3 |

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependency on unfinished tasks).
- **[Story]**: US1–US5. Paths are relative to the repository root.

## Conventions for every task

- Follow `contracts/` exactly. Every public object gets a Google-style docstring that says
  **experimental** and cites the app-state.html section it implements (FR-019).
- `fracm.appstate` domain modules (`model`, `rules`, `trust`, `access`, `events`, `store`,
  `memory`, `service`) MUST NOT import fastapi, starlette or sqlalchemy; only `router.py` imports
  FastAPI.
- **Fail closed**: an unknown case refuses. Refusals decided from the request are the fixed 403
  `app-state-forbidden`; by-id requests for missing, deleted or unreachable records are 412
  (FR-015). Bodies never reveal whether state exists.
- Extension values, subject ids, tokens, digests and `jti`s never appear in logs, events,
  exception messages, error bodies or `repr`s (SC-007).
- Tie conformance tests to statements with `@pytest.mark.smart("<ID>")` decorators.
- Shared fixtures live in `tests/support/app_state.py` (T010).

---

## Phase 1: Setup

- [X] T001 Add `AppStateSettings` to `src/fracm/config/settings.py` exactly as data-model.md §4:
  `enabled: bool = False`; `url: str | None = None` ("absolute URL of the App State base when
  mounted at its own address; None = mounted under the FHIR base"; https or http loopback via
  `_url_problem`); `fhir_base_urls: tuple[str, ...] = ()` ("() = all server endpoints"; "each must
  be a configured endpoint", checked in `AuthorizationServerSettings`); `max_body_bytes: int =
  262_144` ("≥ 262 144"); `max_records_per_subject: int = 100` ("≥ 1"); `max_global_records: int =
  100` ("≥ 1"); `subject_types: frozenset[str]` default {Patient, Practitioner, PractitionerRole,
  RelatedPerson, Person} ("must include the five"); `extension_value_types: frozenset[str] =
  {"valueString"}` ("must include valueString"); `retention_grace: timedelta = 30 days` ("≥ 0").
  Add `AuthorizationServerSettings.app_state: AppStateSettings = AppStateSettings()` and
  `effective_capabilities` adding `smart-app-state` for served endpoints when enabled; listing
  `smart-app-state` in any endpoint's `capabilities` while `app_state.enabled` is False →
  `ConfigurationError` (the capability is only ever added automatically, FR-001). Docstrings
  say experimental. Export from `src/fracm/config/__init__.py`. Tests in
  `tests/unit/config/test_app_state_settings.py` for every bound and cross-field rule.
- [X] T002 [P] Add `excluded_paths: tuple[str, ...] = ()` to `GuardEndpoint` in
  `src/fracm/config/settings.py` (research R10: relative to the base, no leading slash, no `..`);
  make `Guard.decide` return None (pass through) for a request whose path under the base starts
  with an excluded segment, in `src/fracm/guard/decision.py`. Tests in
  `tests/unit/config/test_guard_settings.py` and `tests/unit/guard/test_middleware.py` (excluded
  `Basic` passes through untouched; `Basic` not excluded is still guarded).
- [X] T002a [P] Extend the feature 005 validators in `src/fracm/guard/validation.py` (research
  R3, contracts/python-api.md): `validate(token, *, audience=None, audiences=())`, exactly one of
  them; `audience=` stays a one-element shorthand. `InProcessValidator` checks `record.aud in
  audiences`; `IntrospectionValidator` makes one call (cache key unchanged) and checks
  `aud ∩ audiences`; `LocalJwtValidator` checks the `aud` claim against `audiences`; the matched
  audience is returned in `ValidatedToken.audience`. Tests in
  `tests/unit/guard/test_validation.py` for every validator: match, no match, several audiences,
  both or neither argument → `ValueError`.
- [X] T003 [P] Create `tests/conformance/app_state.toml` (`feature = "006-app-state"`) with
  statements `SMART-APPSTATE-01…` for every server-side SHALL of app-state.html: capability
  advertised; `associated_endpoints` for a distinct location; the five interactions supported;
  exactly one coding; absolute subject on the primary FHIR server; the five subject types;
  `valueString`-only extensions; create rejects `id`/`meta.versionId`; 256 KB create limit;
  create returns `ETag` and persists subject, code and top-level extensions; update/delete need
  `If-Match`, 412 on stale versions and on subject/code changes; update `id` matches the URL;
  later requests for a deleted id fail as precondition failures; every request needs an access
  token from the EHR's authorization server; only authorized apps perform the interactions;
  codes associated only with trusted apps; at least one record per code and per (code, subject).
  Add `tests/conformance/test_app_state_conformance.py` with `test_catalogue_is_well_formed()`
  (pattern of `test_guard_conformance.py`).
- [X] T004 [P] Add `"appstate"` to the layering rules in `tests/architecture/test_layering.py`:
  no module under `src/fracm/appstate` except `router.py` imports fastapi, starlette or sqlalchemy;
  and every name in `fracm.appstate.__all__` has a docstring containing "experimental" (FR-019).

---

## Phase 2: Foundational (blocks every story)

- [X] T005 [P] Create `src/fracm/appstate/model.py` per data-model.md §1–§3: `StateCode`
  (`system` "absolute URI, non-empty, no `|`", `code` "non-empty, no `|`", `parse("system|code")`
  raising `ValueError`, `__str__`), `TrustContext` (`patient`, `user`, `global`), `StateCodeTrust`
  (`system: str | None` "exact absolute URI; None when `system_origin` is set", `system_origin:
  str | None` "origin `scheme://host[:port]` … matches every `system` with exactly that origin;
  exactly one of `system` / `system_origin` is set", `code: str | None` "None = every code",
  `contexts` "non-empty subset", `matches(code, context)` per data-model.md §3; tests include
  `https://a.example.org.evil.com` not matching origin `https://a.example.org`), `AppStateRecord` (`id` "FHIR id `[A-Za-z0-9\-.]{1,64}`", `version`
  "starts at 1", `code`, `subject` "absolute reference; None = global", `resource`,
  `last_updated`; `etag` → `W/"<version>"`). Tests in `tests/unit/appstate/test_model.py`.
- [X] T006 [P] Create `src/fracm/appstate/store.py` (`AppStateStore` Protocol, contracts/python-api.md)
  and `src/fracm/appstate/memory.py` (`InMemoryAppStateStore`, compare-and-set under one
  `anyio.Lock`, research R7). Write `tests/contract/test_app_state_store.py` first: create/search
  (exact code and subject; `subject=None` returns only global records; sorted by id), get,
  update/delete with right and stale `expected_version`, update/delete of a missing id → False,
  `count(subject, trust)` with exact and origin-mode trust (including the
  `https://a.example.org.evil.com|x` non-match, data-model.md §6), `codes`, `delete_code`, orphan
  marks; and a concurrency test where N
  updates at the same version run together and exactly one returns True (SC-002). Parametrise over
  the memory store now (PostgreSQL added in T008).
- [X] T007 [P] Add `app_state_trust: tuple[StateCodeTrust, ...] = ()` to `Client` in
  `src/fracm/clients/model.py` (admin-only, like `pre_authorized`): accepted by
  `ClientService.create/update` from the administrative API (`src/fracm/clients/service.py`,
  `src/fracm/admin/schemas.py`); rejected with `invalid_client_metadata` in RFC 7591
  registration and self-update (`src/fracm/clients/validation.py`, `metadata.py`); stored by the
  memory client repository. Tests in `tests/unit/clients/` for the admin path and both rejection
  paths.
- [X] T008 Add migration `src/fracm/db/migrations/versions/0006_app_state.py` and tables in
  `src/fracm/db/tables.py` per data-model.md §8: `fracm_client.app_state_trust` JSON NOT NULL
  default `[]`; `fracm_app_state` (`id` varchar(64) PK, `code_system` text, `code_value` text,
  `subject` text NULL, `version` int, `resource` JSON/JSONB, `last_updated` timestamptz; index
  `(code_system, code_value, subject)`); `fracm_app_state_orphan` (PK `(code_system,
  code_value)`, `orphaned_since` timestamptz). `count` filters origin-mode trust with
  `code_system = :origin OR code_system LIKE :origin || '/%'` (escaped) and re-checks with
  `StateCodeTrust.matches`. Persist `app_state_trust` in
  `src/fracm/db/repositories/clients.py`. Implement `SqlAppStateStore(engine)` in
  `src/fracm/db/repositories/app_state.py` with `UPDATE/DELETE … WHERE id = :id AND version =
  :expected`. Extend T006's contract tests to PostgreSQL (`tests/support/postgres.py`) and the
  client repository contract tests to the new field; the Alembic check stays clean.
- [X] T009 [P] Create `src/fracm/appstate/trust.py` (`effective_trust(client)`, research R5,
  data-model.md §3): non-empty `app_state_trust` → exactly that; empty → if all redirect URIs (or
  `jwks_uri` for backend services without redirect URIs) share one origin `O` (scheme, host,
  port, default ports normalised), return `StateCodeTrust(system=None, system_origin=O,
  code=None, contexts={patient, user})`, never `global`; several origins or none → nothing. Tests in
  `tests/unit/appstate/test_trust.py` (one origin, two origins, port differences, backend service,
  explicit trust replaces the default, default never grants global).
- [X] T010 [P] Create `src/fracm/appstate/events.py` (data-model.md §7: `AppStateEventType`,
  frozen `AppStateEvent`, `AppStateEventListener`, `dispatch` isolating listener errors like
  `fracm.guard.events.dispatch`) with tests in `tests/unit/appstate/test_events.py`; and
  `tests/support/app_state.py`: `app_state_settings(**overrides)` (App State at
  `https://ehr.example.org/appstate` for FHIR base `https://ehr.example.org/r4`), clients `app-a`
  (redirect origin `https://a.example.org`), `app-b` (`https://b.example.org`) and `admin-app`
  (explicit global trust for `https://a.example.org|hospital-config`), and a token factory issuing
  real tokens through `TokenService` for a scope string, patient and `fhirUser`.
- [X] T011 Create `src/fracm/appstate/access.py` (data-model.md §5) and write
  `tests/unit/appstate/test_access.py` first: context from subject (None → global;
  `{aud}/Patient/{launch.patient}` → patient; absolute `fhirUser` → user; relative `fhirUser` made
  absolute against `aud`; anything else → refuse; a patient app whose `fhirUser` is that Patient →
  patient); trust check per context; scope check with `check_access(..., "Basic")` in `patient/`
  (patient subject) or `user/` (user subject and global) context, accepting constraint
  alternatives only when one is exactly `{code=<system|code>}`; v1 scopes (`patient/Basic.write`)
  map as feature 001 says. Every refusal returns the same reason `app-state-forbidden`.

**Checkpoint**: settings, model, both stores (memory and PostgreSQL), trust, access decisions and
events are green.

---

## Phase 3: User Story 1 - An app keeps a user's preferences in the EHR (Priority: P1) 🎯 MVP

**Goal**: create, search, update and delete state for the app's own user with correct versions.

**Independent Test**: quickstart §2: the round trip with a `user/Basic.cruds` token for
`Practitioner/b`.

### Tests (write first)

- [X] T012 [P] [US1] Write `tests/unit/appstate/test_service.py` round-trip tests: create → 201,
  `ETag: W/"1"`, `Location: {appstate}/Basic/{id}/_history/1`, stored `id`/`meta.versionId`/
  `meta.lastUpdated`, extensions returned exactly (SC-003); search by code+subject → searchset
  Bundle with `total`, `fullUrl`, `search.mode=match`; `subject:missing=true` → global only;
  update with `If-Match: W/"1"` and `"1"` → 200 `W/"2"`; stale, absent or malformed `If-Match`
  → 412; delete → 204, later search empty, later update/delete by the id → 412.
- [X] T013 [P] [US1] Write `tests/unit/appstate/test_router.py`: HTTP mapping of
  contracts/http-behaviour.md: `application/fhir+json`, `Cache-Control: no-store`; 401 with
  `WWW-Authenticate: Bearer realm="appstate"` without a token and `error="invalid_token"` for a
  bad token or a token whose audience is not in `fhir_base_urls`; 503 with `Retry-After` when the
  validator raises `AuthorizationServerUnavailable`; `GET /Basic/{id}`, `PATCH`, history →
  405; other paths → 404; `POST /Basic/_search` → 405.
- [X] T014 [P] [US1] Write `tests/e2e/test_app_state.py`: `smart_server` with App State enabled
  and `InMemoryAppStateStore`; a standalone launch for a practitioner with `user/Basic.cruds`;
  quickstart §2 steps 2–5 over HTTP; revoking the token makes the next request 401.

### Implementation

- [X] T015 [US1] Implement `src/fracm/appstate/service.py`: `AppStateService` with `create`,
  `search`, `update`, `delete` returning `AppStateResult` (contracts/python-api.md), token
  validation in one call `validate(token, audiences=fhir_base_urls)` (research R3, T002a), access through `access.py`, ETag/`If-Match` handling
  (`W/"n"` and `"n"` accepted), version increment, `meta.lastUpdated` from the clock, events per
  data-model.md §7. T012 passes.
- [X] T016 [US1] Implement `src/fracm/appstate/router.py` (`app_state_router(service)`, path
  derived from `settings.url`, or the FHIR base path when `url` is None) and `src/fracm/appstate/__init__.py` (exports, experimental notice). T013
  passes.
- [X] T017 [US1] Wire into `src/fracm/server.py`: `smart_server(..., app_state_store=None)`
  builds `SmartServer.app_state` (validator: `InProcessValidator(inspector)`) and appends the
  router when `settings.app_state.enabled`; enabled without a store → `ConfigurationError`
  ("no silent in-memory default"). Tests in `tests/unit/test_server.py`. T014 passes.

**Checkpoint**: US1 works end to end for user-subject state.

---

## Phase 4: User Story 2 - Each app reaches only the state it is trusted with (Priority: P1)

**Goal**: trust and scopes decide every request; refusals reveal nothing.

**Independent Test**: quickstart §3: the conformance matrix.

### Tests (write first)

- [X] T018 [P] [US2] Write the matrix in `tests/conformance/test_app_state_conformance.py`:
  apps `app-a`/`app-b`/`admin-app` × own/foreign code × patient/user/global subject ×
  matching/other subject × scope present/absent/narrowed (`patient/Basic.s?code=…`) × each
  interaction. Expected: allowed only when context, trust and scope all allow; 403 bodies
  byte-identical whether or not records exist (seed both ways); update/delete by the id of an
  unreachable record → 412 and the record unchanged; patient state with a user token without
  patient context → 403; `.s`-only token creating → 403 with `insufficient_scope` and a `scope`
  naming `patient/Basic.c?code=…` or `user/Basic.c?code=…`. Link statements with
  `@pytest.mark.smart`.
- [X] T019 [P] [US2] Write `tests/security/test_app_state_leakage.py`: across the matrix, no log
  record, event, error body or `repr` contains a token, an extension value, or a subject id
  (SC-007).

### Implementation

- [X] T020 [US2] Complete the refusal paths in `src/fracm/appstate/service.py`: decide from the
  request before any store call (search: query code+subject; create/update: body code+subject);
  after lookup for update/delete, an unreachable stored record is answered exactly like a missing
  one (412, FR-015); `insufficient_scope` challenge naming a permitting granular scope; `REFUSED`
  events with the fixed reason. T018 and T019 pass.

**Checkpoint**: US1 + US2 = the capability is safe to enable.

---

## Phase 5: User Story 3 - The capability is discoverable (Priority: P2)

**Goal**: `smart-app-state` and the associated endpoint appear in discovery when enabled.

**Independent Test**: quickstart §4.

- [X] T021 [P] [US3] Write tests in `tests/unit/discovery/test_app_state_discovery.py`: enabled
  with `url` → `capabilities` contains `smart-app-state` and `associated_endpoints` contains
  `{"url": <url>, "capabilities": ["smart-app-state"]}` for each FHIR base in `fhir_base_urls`
  (and not for others); enabled with `url=None` → capability only; disabled → neither;
  configured `associated_endpoints` are kept; `smart_app_state_endpoint` never emitted. Link to
  `SMART-APPSTATE-01/02`.
- [X] T022 [US3] Implement in `src/fracm/discovery/document.py` (and settings helpers in
  `src/fracm/config/settings.py`). T021 passes; the discovery JSON-schema test still passes.

---

## Phase 6: User Story 4 - Malformed or oversized state is rejected (Priority: P2)

**Goal**: only the shape the page allows is stored.

**Independent Test**: quickstart §5 (size and shape).

- [X] T023 [P] [US4] Write `tests/unit/appstate/test_rules.py`, one test per step of
  data-model.md §2 in order (first failure wins): body > `max_body_bytes` → 413; not JSON / not
  an object / `resourceType != "Basic"` → 400; top-level keys outside {`resourceType`, `id`,
  `meta`, `code`, `subject`, `extension`} → 400; create with `id` or `meta.versionId` → 400;
  update `id` ≠ URL id → 412; `code.coding` not exactly one Coding with string `system` and `code`
  → 400; `subject` not `{"reference": <absolute URL>}` on the token's FHIR base, or of an
  unsupported type → 400; extensions not `{url: absolute URI, valueString: str}` (unless allowed
  by `extension_value_types`) → 400; update changing stored code or subject → 412. Query rules:
  not exactly one `code`, not exactly one of `subject` / `subject:missing=true`, other parameters,
  `subject:missing=false`, `code` without `|` → 400. Assert each step's fixed diagnostics text
  from contracts/http-behaviour.md and that no submitted value appears in any error body.
- [X] T024 [US4] Implement `src/fracm/appstate/rules.py` and call it from `service.py` and
  `router.py` (body read capped at `max_body_bytes` before parsing). T023 passes; T012 still
  passes.

---

## Phase 7: User Story 5 - Integrators keep control of the store (Priority: P3)

**Goal**: limits, cap and retention under the integrator's control; replaceable store.

**Independent Test**: quickstart §5 (cap and cleanup) and §6.

- [X] T025 [P] [US5] Write cap tests in `tests/unit/appstate/test_service.py`: with
  `max_records_per_subject=100`, the 101st create for `Patient/a` → 422 `business-rule` and
  nothing stored, a create for `Patient/c` succeeds; global cap likewise; counts include only
  codes the app trusts in that context; a cap of 1 still allows one record per code and
  (code, subject).
- [X] T026 [P] [US5] Write cleanup tests in `tests/unit/appstate/test_cleanup.py`: codes trusted
  by an active or disabled client are untouched; after the only trusting client is deleted, the
  first `cleanup()` marks the code, a run within `retention_grace` keeps records, a run after it
  deletes records and mark; trust restored within the period clears the mark; grace 0 deletes on
  the first run; `CleanupReport` counts.
- [X] T027 [US5] Implement the cap (FR-016a) and `cleanup()` (FR-016, research R9) in
  `src/fracm/appstate/service.py`, listing clients through `ClientService`; trust is evaluated
  only through `effective_trust` and `StateCodeTrust.matches` (exact and origin modes,
  data-model.md §3, §6). T025 and T026 pass.
- [X] T028 [P] [US5] Write `tests/unit/appstate/test_custom_store.py`: a minimal integrator
  store implementing `AppStateStore` over a dict passes T006's contract suite and serves the
  router (FR-018: rules enforced by fracm regardless of the store).

---

## Phase 8: Polish & Cross-Cutting

- [X] T029 [P] Add `tests/benchmarks/test_app_state_perf.py` (`benchmark` marker): 100 000 records
  in PostgreSQL; p95 of create, search, update and delete through `AppStateService` < 50 ms
  (SC-005); print the numbers.
- [X] T030 [P] Example: enable App State in `examples/smart_server.py` with
  `InMemoryAppStateStore` at `/appstate`; extend `tests/e2e/test_smart_example.py` to check the
  discovery entries and one create/search.
- [X] T031 [P] Docs: README section "App State (experimental)" (enabling, store choice,
  trust administration, the origin default, mounting under a guarded FHIR base with
  `excluded_paths`, scheduling `cleanup()` daily, limits; CORS: integrators add their CORS
  middleware on the App State path for browser apps); CHANGELOG *Added* entry marked
  experimental; update the "planned" note in README.
- [X] T032 Regenerate traceability (`uv run python tools/traceability.py`) and run `--check`:
  every statement of `app_state.toml` linked (SC-006).
- [X] T033 Run every gate: `ruff check`, `ruff format --check`, `mypy`, `pyright`, `pytest`
  (100% coverage, PostgreSQL included), Alembic check, benchmark, traceability; then append
  "Implementation Notes" to this file (deviations, numbers).

---

## Dependencies & Execution Order

- Setup (T001–T004, incl. T002a) → Foundational (T005–T011) → stories. T015 needs T002a.
- US1 (T012–T017) first: the MVP. US2 (T018–T020) needs US1's service. US3 (T021–T022) needs
  only T001. US4 (T023–T024) needs T015. US5 (T025–T028) needs T015 and T007.
- Polish after the stories it touches (T029 after T008/T015; T030 after T017 and T022).

## Parallel Opportunities

- Setup: T002, T002a, T003, T004 together after T001 starts (different files).
- Foundational: T005, T006, T007, T009, T010 together; T008 after T006 and T007; T011 after
  T005, T009, T010.
- US1 tests T012–T014 together; US3 can run alongside US2 and US4.

### Example: User Story 2

```text
T018 conformance matrix  ┐
T019 leakage test        ┘ in parallel → T020 refusal paths
```

## Implementation Strategy

1. MVP = Setup + Foundational + US1: user-subject state round trip, end to end.
2. Add US2 before enabling anywhere real: isolation is what makes the capability safe.
3. US3 and US4 next (discovery, shape rules), then US5 (cap, retention, custom stores).
4. Polish: benchmark, example, docs, traceability, gates.


---

## Implementation Notes (T033, 2026-12-04)

**Final validation**

| Check | Result |
|---|---|
| ruff check / ruff format --check | clean |
| mypy --strict / pyright strict | clean (370 source files) |
| pytest (default run, incl. PostgreSQL) | 5646 passed, 100% line and branch coverage, on Python 3.13 and 3.11 |
| Alembic check | `0006_app_state` matches the tables; downgrade/upgrade round trip passes |
| `tools/traceability.py --check` | every statement linked; 006: 16/16 |
| `pytest -m benchmark` | App State p95 with 100 000 records on PostgreSQL: create 4.2 ms, search 3.7 ms, update 2.9 ms, delete 2.9 ms (SC-005: < 50 ms) |

**Deviations and refinements**

- T001: the rule "listing `smart-app-state` by hand without enabling App State is a
  configuration error" (analysis finding G1) was **dropped**. Feature 002 deliberately supports
  deployments whose App State runs on another server and advertise the capability themselves
  (`with_optional_fields` fixture, SMART-CONF-12). fracm now adds the capability automatically
  for the bases it serves and leaves hand-listed capabilities alone.
- `AppStateStore.count` takes the `TrustContext` (the trust entries to apply depend on it);
  contracts/python-api.md is updated.
- T002a: the introspection cache now stores every audience a token was issued for, so a cached
  answer serves later requests for any of them without another call, and a request for an
  audience the token lacks is refused from cache (as before).
- Retention is per code in any context: a code stays while any registered app is trusted with
  it for patient, user or global state (for example `https://a.example.org|hospital-config`
  stays while `app-a`'s origin default covers it, even if the only app trusted for global state
  is removed).
- Update/delete order: token, body shape, access decision from the request (403), `If-Match`,
  stored record; a stored record whose code or subject differ from a reachable body, or that is
  unreachable on delete, is the same 412 as a missing one (FR-015).
- The example server uses `SqlAppStateStore` (it already runs on PostgreSQL) rather than the
  in-memory store named in quickstart §7.
- Missing `If-Match` is 412 (not 428), per the page; `If-Match` accepts `W/"n"` and `"n"` only.


## Phase 9: Convergence

- [X] T034 Make every refusal after authentication emit a complete audit event in `src/fracm/appstate/service.py`: the 412 precondition failures of update and delete (`_precondition()`), the 422 record-cap refusal and the 400 query-rule refusal of search currently dispatch an event without `client_id`, `user` and (where known) `code`, `subject_type` and `context`; build those events from the authenticated caller and the request's code/subject (never the subject id, extension values or tokens), and extend `tests/unit/appstate/test_service.py` (or a new `tests/unit/appstate/test_events_coverage.py`) to assert, for each refusal path, an event of type `refused` with client, user, interaction, code and a fixed reason, per FR-017 (partial)
- [X] T035 Reconcile FR-001 in `specs/006-app-state/spec.md` with the implemented and documented behaviour (Implementation Notes, T001 deviation): "When disabled, neither appears" holds for what fracm adds itself, but a deployment whose App State runs on another server may still list `smart-app-state` and its own `associated_endpoints` entry by hand (feature 002, SMART-CONF-12); amend the sentence to say so, per FR-001 (contradicts)
