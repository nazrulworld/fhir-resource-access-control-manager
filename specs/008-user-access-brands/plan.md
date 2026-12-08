# Implementation Plan: User-Access Brands

**Branch**: `008-user-access-brands` | **Date**: 2026-12-04 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/008-user-access-brands/spec.md`

## Summary

`fracm.brands` implements SMART App Launch v2.2.0 "User-access Brands and Endpoints" for
publishers. Brands, their portals and endpoints, and each served FHIR endpoint's discovery link
live in a replaceable, revisioned `BrandStore`. fracm ships memory and PostgreSQL stores, and
settings seed the store only while it is empty.

Administrators manage the data through new admin API routes. Every change is validated, as a
whole snapshot, against the IG's rules and profile invariants before it is committed with
compare-and-set on the store revision.

A `BrandPublisher` renders each bundle once per change into canonical FHIR R4 JSON (plus gzip)
with a content-hash weak ETag. It swaps snapshots only when they are valid, so invalid data
never reaches readers. It serves the bundles publicly at `{brands.base_url}/{id}.json` with CORS
and 304 support.

Discovery reads the same snapshot, so `user_access_brand_bundle` and
`user_access_brand_identifier` always agree with the bundle. Statically configured external
bundles keep working unchanged. Approach: [research.md](research.md) R1–R14.

## Technical Context

| Field | Value |
|---|---|
| Language/Version | Python ≥ 3.11 (CI 3.11–3.14) |
| Primary Dependencies | Existing only: FastAPI, pydantic, SQLAlchemy/asyncpg, Alembic, anyio. It reuses feature 002 (settings, discovery), the admin router (authorizer, problem responses, If-Match helpers) and `fracm.web`. Standard-library `gzip`, `hashlib`, `json`. **No new runtime dependencies**. `fhir.resources` (dev group) validates output in tests only |
| Storage | Migration `0008_user_access_brands`: `fracm_brand_state`, `fracm_brand_bundle`, `fracm_brand`, `fracm_brand_endpoint`, `fracm_brand_link`. In-memory store for tests and demos. Integrator stores via the `BrandStore` Protocol |
| Testing | pytest + anyio: unit tests per module (codec, rules: one negative test per rule code, render, publisher, service, router); store contract tests on memory and PostgreSQL (testcontainers) including concurrent commits; HTTP tests for admin and public routes; e2e with `smart_server`; conformance catalogue `brands.toml` plus profile checks via `fhir.resources.R4B` plus the IG example-2 golden test; benchmark; doctests in the new guide |
| Target Platform | Linux/macOS ASGI deployments (FastAPI) |
| Project Type | Library: framework-free domain modules, a FastAPI router, admin routes and a DB repository |
| Performance Goals | 1,000 brands + 1,000 endpoints: p95 < 1 s for a full GET and < 100 ms for a 304 (SC-006). In practice both are byte copies of a pre-rendered snapshot. Publication of such a store in < 2 s |
| Constraints | Public and unauthenticated by design. Never publish an invalid snapshot (without a valid one, bundles answer 503 and discovery omits brand fields). Deterministic bytes. No brand values in logs or events (codes and paths only). Admin writes need `If-Match` |
| Scale/Scope | ~9 modules (~2k lines), one migration, settings, discovery, admin and server additions, a docs guide and an example |

No NEEDS CLARIFICATION items remain (spec clarifications Q1–Q3; research R1–R14).

## Constitution Check

*GATE: checked before Phase 0 and re-checked after Phase 1.*

| Principle | Gate | Pre | Post |
|---|---|---|---|
| I. Spec conformance | New catalogue `tests/conformance/brands.toml` (`SMART-BRANDS-01…22`) covers every brands.html SHALL, SHALL NOT and SHOULD for publishers and servers, plus the profile invariants, each linked to tests (SC-003). Stricter readings are documented in research R3/R8 and `docs/conformance/deviations.md`: `Bundle.meta.lastUpdated` always set; a served endpoint must appear in its linked bundle; category codes, not labels; `urn:ietf:rfc:3986` without the stray space. The page is STU, not experimental, so there is no experimental marking | ✅ | ✅ |
| II. Library, not application | `fracm.brands.{model,codec,rules,render,errors,events,store,memory,publisher,service}` import neither FastAPI nor SQLAlchemy; only `fracm.brands.router` imports FastAPI (layering test extended, T004). Store and event listeners are Protocols. Routers are composable; a bundle at a custom URL is mounted explicitly. Explicit `BrandSettings`; no global state | ✅ | ✅ |
| III. Test-first, 100% coverage | A negative test per rule code (data-model §3) and per admin error. PostgreSQL contract tests including concurrent commits. Failure-injection tests for the keep-last-snapshot path. e2e flow. 100% gate | ✅ | ✅ |
| IV. Strict typing | Frozen dataclasses; `JsonValue` for FHIR output; discriminated `BrandChange` union; no `Any` on public signatures | ✅ | ✅ |
| V. Secure by default | Public bundle with `Allow-Origin: *` and never `Allow-Credentials`; credentials ignored. Admin routes behind the mandatory authorizer with `If-Match`. Every URL is https (loopback only with `allow_http_loopback`). `data:` logos limited to `image/svg+xml` and `image/png`. Size caps on admin bodies (256 KB) and strings. Nothing about brands is advertised without a valid snapshot. No values logged | ✅ | ✅ |
| VI. Documented Python | Google-style docstrings citing brands.html sections. New `docs/guides/brands.md` with a runnable doctest example (FR-033); discovery guide updated; settings reference generated | ✅ | ✅ |
| VII. SemVer & public API | Additive only: new subpackage, `brands` settings (disabled by default), optional keyword arguments on `discovery_router`, `build_smart_configuration`, `admin_router` and `smart_server`; migration shipped; CHANGELOG entry | ✅ | ✅ |
| Tech constraints | `fhir.resources` deliberately not used at run time (Complexity Tracking) | ⚠️ justified | ⚠️ justified |
| Workflow gates | ruff, mypy --strict, pyright, pytest 100%, Alembic check, traceability, docs build | ✅ | ✅ |

## Project Structure

### Documentation (this feature)

```text
specs/008-user-access-brands/
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── contracts/
│   ├── python-api.md
│   ├── http-behaviour.md
│   └── admin-api.md
├── checklists/requirements.md
├── traceability.md       # generated by tools/traceability.py
└── tasks.md              # /speckit-tasks
```

### Source Code (repository root)

```text
src/fracm/
├── brands/                         # NEW
│   ├── __init__.py                 # exports (contracts/python-api.md)
│   ├── model.py                    # entities, value objects, enums (pure)
│   ├── codec.py                    # admin/seed JSON <-> model (pure)
│   ├── rules.py                    # validate(), published_view() (pure; data-model §3)
│   ├── render.py                   # FHIR R4 Bundle rendering, canonical bytes (pure)
│   ├── errors.py
│   ├── events.py                   # events + listener Protocol
│   ├── store.py                    # BrandStore Protocol + BrandChange union
│   ├── memory.py                   # InMemoryBrandStore
│   ├── publisher.py                # BrandPublisher, PublishedSnapshot
│   ├── service.py                  # BrandService (admin ops, seeding)
│   └── router.py                   # brand_bundle_router, brand_bundle_route
├── web/http_cache.py               # NEW: ETag matching + CORS helpers lifted from discovery
├── config/settings.py              # BrandSettings, BrandSeed; AuthorizationServerSettings.brands
├── discovery/{document,router}.py  # brand_link / brands publisher
├── admin/brands.py                 # NEW: add_brand_routes
├── admin/router.py, admin/schemas.py
├── db/tables.py, db/repositories/brands.py      # SqlBrandStore
├── db/migrations/versions/0008_user_access_brands.py
└── server.py                       # smart_server(brand_store=...), startup + refresh loop

tests/
├── unit/brands/                    # test_model, test_codec, test_rules, test_render,
│                                   # test_publisher, test_service, test_router
├── unit/discovery/test_brand_links.py
├── unit/config/test_brand_settings.py
├── http/test_admin_brands.py
├── contract/test_brand_store.py    # memory + PostgreSQL, concurrency
├── conformance/brands.toml, test_brands_conformance.py,
│   fixtures/brands/{Bundle-example2.json, example2_seed.json}
├── e2e/test_brands.py
├── architecture/test_layering.py   # + fracm.brands pure modules
└── benchmarks/test_brands_perf.py

docs/guides/brands.md (NEW), docs/guides/discovery.md, docs/conformance/deviations.md,
docs/reference/{settings,endpoints,protocols}.md, examples/brands_server.py (NEW),
README.md, CHANGELOG.md
```

**Structure Decision**: one new subpackage in the existing single-project layout. It follows
`fracm.appstate` (pure domain modules, a replaceable store, a migration) and
`fracm.admin.resource_servers` (admin routes added to the shared admin router).

## Complexity Tracking

| Violation | Why Needed | Simpler Alternative Rejected Because |
|-----------|------------|-------------------------------------|
| FHIR output built with the standard library, not `fhir.resources` (Technology constraints: FHIR via `fhir.resources`) | ETag and timestamp stability across restarts (FR-006, SC-005) need byte-identical, canonical output. The complex-extension and `_value` data-absent shapes are emitted exactly as the IG examples show. `fhir.resources` is not a runtime dependency today (the same choice as App State) | Building through `fhir.resources` models would add a runtime dependency and heavy imports, reorder and re-serialise output, and still need hand-written profile checks. Tests use `fhir.resources.R4B` to validate every rendered bundle, so structural correctness is still checked |
| A whole-snapshot store with a single revision row, rather than per-row concurrency only | Cross-entity rules (unique identifiers, discovery link matching, partOf depth, endpoint references) must hold after concurrent admin writes (FR-028) | Per-row versions let two writes each pass validation and together break a rule; serialisable transactions are not expressible across integrator stores |
