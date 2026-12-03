# Implementation Plan: Resource-Server Guard

**Branch**: `005-resource-server-guard` | **Date**: 2026-12-03 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/005-resource-server-guard/spec.md`

## Summary

`fracm.guard` is the enforcement point embedded in an integrator's FHIR application. A raw ASGI
middleware (`GuardMiddleware`) covers each configured FHIR base path:

1. validates the bearer token with one of three strategies: in-process (feature 004
   `TokenInspector`), RFC 7662 introspection (uncached by default, ≤ 60 s opt-in), or local JWT;
2. parses the FHIR REST request into an interaction, type, id and search parameters;
3. decides it with feature 001's `check_access` plus fail-closed policies (operations, batches,
   `user/` access);
4. enforces patient context and granular scopes itself where the request suffices: narrowing
   searches, refusing other patients in URLs and write bodies;
5. hands what needs stored data (by-id membership, constraints on single resources, includes) to
   the FHIR server as **required constraints**. The server must have declared support and must
   acknowledge each one, or the request is refused (before) or the response replaced by 500
   (after).

A conformance kit (reference FHIR server plus scenario runner) lets integrators prove their
enforcement keeps patients isolated (FR-022). The approach is in [research.md](research.md)
(R1–R13).

## Technical Context

| Field | Value |
|---|---|
| Language/Version | Python ≥ 3.11 (CI 3.11–3.14) |
| Primary Dependencies | Existing only: joserfc, httpx, pydantic; features 001–004 (`fracm.scopes`, `fracm.jose`, `fracm.tokens`, `fracm.resource_servers`). **No new dependencies** (R1) |
| Storage | None new. Optional in-memory introspection cache (≤ 60 s). Generated module `fracm.fhir.compartments` (HL7 CompartmentDefinition `patient`, 4.0.1 and 5.0.0) |
| Testing | pytest + anyio; unit tables per module; conformance kit tested against a reference and a deliberately broken server; e2e with `smart_server`; traceability catalogue `guard.toml`; benchmark; leakage test |
| Target Platform | Any ASGI FHIR application (FastAPI, Starlette, others), Linux or macOS |
| Project Type | Library: a framework-free subpackage plus a raw ASGI middleware |
| Performance Goals | Guard overhead p95 < 5 ms per request with local or in-process validation (SC-005); introspection adds one authorization-server round trip unless the opt-in cache is used |
| Constraints | Fail closed everywhere (unreachable authorization server → 503; undeclared constraint → 403; unacknowledged constraint → 500). No response parsing. Request bodies read only for writes, JSON only, ≤ 10 MiB default. No token values in logs, events or bodies |
| Scale/Scope | One new subpackage of ~9 modules (~2.5k lines), a generated compartment module, a generator tool, a conformance kit (~800 lines) |

No NEEDS CLARIFICATION items remain: spec clarifications Q1–Q7 settled scope; the research
decisions R3–R9 settle the technical unknowns (request grammar, compartment data, narrowing
rules, write scanning, the enforcement interface).

## Constitution Check

*GATE: checked before Phase 0 and re-checked after Phase 1.*

| Principle | Gate | Pre | Post |
|---|---|---|---|
| I. Spec conformance | New catalogue `guard.toml`: SMART scopes-and-launch-context rules for resource servers (`SMART-GUARD-*`) and RFC 6750 §2–§3 (`RFC6750-*`), linked in CI (SC-007). Stricter readings documented: wildcards don't reach shared types, `user/` fails closed, undecidable constraints refused | ✅ | ✅ |
| II. Library, not application | Embedded only (clarification); `fracm.guard` framework-free; middleware is raw ASGI; validators, policies and the request mapper are Protocols/replaceable (FR-020); no global state; configuration through `GuardSettings` | ✅ | ✅ |
| III. Test-first, 100% coverage | Negative tests for every refusal path (R5 table), every validator failure, every narrowing and write-scan rule; the kit is itself tested against a broken server | ✅ | ✅ |
| IV. Strict typing | `RequiredConstraint` and `GuardDecision` are closed unions; ASGI types declared as Protocols/TypeAliases; no `Any` on public signatures | ✅ | ✅ |
| V. Secure by default | Fail closed (R4, R9, R10); header-only tokens by default; no caching by default; constant fixed error texts; acknowledgement of constraints; token values never logged | ✅ | ✅ |
| VI. Modern, documented Python | Google-style docstrings citing scopes-and-launch-context.html, RFC 6750 and FHIR RESTful API sections | ✅ | ✅ |
| VII. SemVer & public API | Contracts in `contracts/`; additive only (new subpackage, optional settings, `SmartServer.guard`); CHANGELOG | ✅ | ✅ |
| Tech constraints | No new dependencies; generated data committed with source and date | ✅ | ✅ |
| Workflow gates | ruff, mypy, pyright, pytest 100%, traceability, `gen_compartments --check`, benchmark marker | ✅ | ✅ |

**Note (Principle II)**: the conformance kit ships an in-memory reference FHIR server inside the
library (`fracm.guard.testing`). It is a test fixture for integrators, not a deployable server,
and is documented as such.

No violations, so the Complexity Tracking table is empty.

## Project Structure

### Documentation (this feature)

```text
specs/005-resource-server-guard/
├── plan.md  research.md  data-model.md  quickstart.md
├── contracts/{http-behaviour.md, python-api.md}
├── checklists/requirements.md
└── tasks.md                      # /speckit-tasks
```

### Source Code

```text
src/fracm/
├── config/settings.py            # + GuardSettings, GuardEndpoint (optional, standalone)
├── fhir/compartments.py          # NEW, generated: Patient compartment (4.0.1, 5.0.0)
├── guard/                        # NEW
│   ├── __init__.py
│   ├── request.py                # FhirRequest, parse_fhir_request (R3)
│   ├── validation.py             # TokenValidator, InProcess/Introspection/LocalJwt (R4)
│   ├── narrowing.py              # patient and granular search narrowing (R6, R7)
│   ├── writes.py                 # write-body reference scan, JSON Patch (R8)
│   ├── context.py                # AccessContext, RequiredConstraint, EnforcementCapabilities (R9)
│   ├── policies.py               # Operation/UserAccess/SharedResource policies (R10)
│   ├── decision.py               # Guard, GuardDecision
│   ├── errors.py                 # OperationOutcome bodies, RFC 6750 challenges (R5)
│   ├── events.py                 # GuardEvent (R12)
│   ├── asgi.py                   # GuardMiddleware, access_context
│   └── testing/                  # conformance kit (FR-022)
│       ├── __init__.py  server.py (ReferenceFhirServer)  scenarios.py  runner.py  fixtures.py
└── server.py                     # + SmartServer.guard(...)

tools/gen_compartments.py         # download HL7 CompartmentDefinitions, generate, --check

tests/
├── unit/guard/                   # request, validation, decision, patient, narrowing, writes,
│                                 #   context, middleware, policies, errors
├── guard_kit/                    # kit vs reference server and vs broken server
├── e2e/test_guarded_fhir.py  test_guard_tokens.py
├── security/test_guard_leakage.py
├── architecture/test_layering.py # + guard
├── conformance/guard.toml + test_guard_conformance.py
└── benchmarks/test_guard_perf.py
```

**Structure decision**: one subpackage `fracm.guard`, the name the constitution reserves, split
by responsibility like features 001–004. The compartment table lives in `fracm.fhir` beside the
resource-type registry, because other features (App State) will need it too. The conformance
kit is a subpackage of the guard, so integrators get it with the library.

## Phase Summary

- **Phase 0 (done)**: [research.md](research.md), decisions R1–R13.
- **Phase 1 (done)**: [data-model.md](data-model.md), [contracts/](contracts/),
  [quickstart.md](quickstart.md).
- **Phase 2 (next)**: `/speckit-tasks`. The expected order is:
  1. setup: `GuardSettings`, compartment generator and table, catalogue;
  2. foundational: request parser, context types, errors, events, validators;
  3. US1: token validation in the middleware, public paths, 401/503;
  4. US2: scope decisions, policies, 403 `insufficient_scope`;
  5. US3: patient narrowing, by-id membership, write scanning;
  6. US4: granular narrowing and required search constraints;
  7. US5: access context, acknowledgement, events, `SmartServer.guard`;
  8. polish: conformance kit, e2e, benchmark, leakage, docs.

## Complexity Tracking

No constitution violations, so there is nothing to justify.
