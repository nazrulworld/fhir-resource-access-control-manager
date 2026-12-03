# Implementation Plan: App State

**Branch**: `006-app-state` | **Date**: 2026-12-03 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/006-app-state/spec.md`

## Summary

`fracm.appstate` (experimental) implements SMART App Launch v2.2.0 "Persisting App State":
a hosted FHIR `Basic` endpoint at its own address (advertised through `associated_endpoints`),
with create, search by code and subject, and `If-Match`-guarded update and delete. Every request
is authenticated with feature 005's token validators and authorised twice: the app must be
**trusted** with the state code in the request's context (an admin-set list on the client, or by
default codes whose system matches the app's single verified origin, never global), and the
token's `Basic` scopes must allow the interaction (feature 001 `check_access`, granular
`?code=` scopes included). Refusals decided from the request are a fixed 403; by-id requests for
missing or unreachable records are 412, so nothing leaks. Records live in a replaceable
`AppStateStore` (memory and PostgreSQL shipped) with atomic version checks, a per-subject record
cap and a cleanup run that removes state no app is trusted with after a 30-day grace period.
Approach: [research.md](research.md) R1–R13.

## Technical Context

| Field | Value |
|---|---|
| Language/Version | Python ≥ 3.11 (CI 3.11–3.14) |
| Primary Dependencies | Existing only: FastAPI, pydantic, SQLAlchemy/asyncpg, Alembic; features 001 (`check_access`), 002 (discovery, client registry), 004/005 (token validators, OperationOutcome, RFC 6750 challenges). **No new dependencies** |
| Storage | New table `fracm_app_state`, `fracm_app_state_orphan`, and column `fracm_client.app_state_trust` (migration `0006_app_state`); in-memory store for tests and demos; integrator stores via the `AppStateStore` Protocol |
| Testing | pytest + anyio; unit tests per module (rules, trust, decisions, service); store contract tests on memory and PostgreSQL (testcontainers) incl. concurrency; e2e with `smart_server`; conformance matrix; traceability catalogue `app_state.toml`; leakage test; benchmark |
| Target Platform | Linux/macOS ASGI deployments (FastAPI) |
| Project Type | Library: framework-free subpackage + FastAPI router + DB repository |
| Performance Goals | p95 < 50 ms per interaction with 100 000 stored records on PostgreSQL (SC-005) |
| Constraints | Fail closed (no trust → 403; unreachable AS → 503; no store configured → ConfigurationError). Bodies ≤ 256 KB default. Stored content returned unmodified. No extension values, subject ids or tokens in logs/events/errors. Experimental marking everywhere |
| Scale/Scope | ~7 modules (~1.5k lines), one migration, client-registry and discovery additions, a guard setting (`excluded_paths`) |

No NEEDS CLARIFICATION items remain (spec clarifications Q1–Q6; research R1–R13).

## Constitution Check

*GATE: checked before Phase 0 and re-checked after Phase 1.*

| Principle | Gate | Pre | Post |
|---|---|---|---|
| I. Spec conformance | New catalogue `tests/conformance/app_state.toml` with every SHALL of app-state.html that applies to servers (`SMART-APPSTATE-*`), linked in CI (SC-006). Experimental: settings, router, classes, README and CHANGELOG say so (FR-019). Stricter readings documented: no read by id, missing `If-Match` → 412, user tokens without patient refused for patient state, normative text over contradictory examples | ✅ | ✅ |
| II. Library, not application | `fracm.appstate` domain modules import neither FastAPI nor SQLAlchemy (architecture test); store, validator and event listeners are Protocols; router composable; settings explicit; no global state | ✅ | ✅ |
| III. Test-first, 100% coverage | Negative tests for each rejection path (data-model §2 steps, §5 decisions, 412 cases, cap); PostgreSQL contract tests; e2e flow; 100% gate | ✅ | ✅ |
| IV. Strict typing | Frozen dataclasses / Pydantic settings; `JsonValue` for resource bodies; no `Any` on public signatures | ✅ | ✅ |
| V. Secure by default | Fail-closed trust (no default for multi-origin apps, never global by default); admin-only trust field; fixed 403/412 answers that do not reveal existence; header-only tokens; size limits before parsing; values never logged | ✅ | ✅ |
| VI. Documented Python | Google-style docstrings citing app-state.html sections; README section | ✅ | ✅ |
| VII. SemVer & public API | Additive: new subpackage, optional settings (disabled by default), new client field with default, new guard setting with default; migration shipped; CHANGELOG | ✅ | ✅ |
| Tech constraints | `fhir.resources` deliberately not used for `Basic` bodies (Complexity Tracking) | ⚠️ justified | ⚠️ justified |
| Workflow gates | ruff, mypy, pyright, pytest 100%, Alembic check, traceability | ✅ | ✅ |

## Project Structure

### Documentation (this feature)

```text
specs/006-app-state/
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── contracts/
│   ├── http-behaviour.md
│   └── python-api.md
├── checklists/requirements.md
└── tasks.md            # /speckit-tasks
```

### Source Code (repository root)

```text
src/fracm/
├── appstate/                    # NEW (experimental)
│   ├── __init__.py              # exports, experimental notice
│   ├── model.py                 # StateCode, AppStateRecord, TrustContext, StateCodeTrust
│   ├── rules.py                 # body and query validation (data-model §2)
│   ├── trust.py                 # effective_trust, origin default
│   ├── access.py                # context, trust and scope decision (data-model §5)
│   ├── events.py                # AppStateEvent, listeners
│   ├── store.py                 # AppStateStore Protocol
│   ├── memory.py                # InMemoryAppStateStore
│   ├── service.py               # AppStateService (create/search/update/delete/cleanup)
│   └── router.py                # app_state_router (FastAPI)
├── config/settings.py           # AppStateSettings; GuardEndpoint.excluded_paths
├── clients/{model,service,validation,metadata}.py   # app_state_trust (admin-only)
├── admin/schemas.py             # app_state_trust in admin create/update
├── discovery/document.py        # smart-app-state + associated endpoint
├── guard/{decision,asgi}.py     # honour excluded_paths
├── db/tables.py, db/repositories/{clients,app_state}.py
├── db/migrations/versions/0006_app_state.py
└── server.py                    # smart_server(app_state_store=...), SmartServer.app_state

tests/
├── unit/appstate/               # model, rules, trust, access, service, router, events
├── contract/test_app_state_store.py   # memory + PostgreSQL, concurrency
├── conformance/app_state.toml, test_app_state_conformance.py
├── e2e/test_app_state.py
├── security/test_app_state_leakage.py
└── benchmarks/test_app_state_perf.py
```

**Structure Decision**: one new subpackage in the existing single-project layout, following
`fracm.guard` (domain modules framework-free) and `fracm.resource_servers` (store + migration).

## Complexity Tracking

| Violation | Why Needed | Simpler Alternative Rejected Because |
|-----------|------------|-------------------------------------|
| `Basic` bodies validated with the standard library, not `fhir.resources` (Technology constraints: FHIR via `fhir.resources`) | The page allows a much narrower shape than FHIR `Basic` (one coding, absolute subject, text extensions only) and requires stored content to be returned unmodified (SC-003) | `fhir.resources.Basic` accepts and normalises elements the page forbids and re-serialises content, so stored values would not round-trip exactly; validating with it and then again by hand doubles the rules |
| Record cap counted outside the insert transaction | Counting under a lock across stores (including integrator stores) is not expressible in the Protocol | A strict quota would require serialising all creates per subject; the cap is a safety limit, and overshoot is bounded by concurrent requests (documented, R9) |
