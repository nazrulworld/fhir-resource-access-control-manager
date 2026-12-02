# Implementation Plan: SMART Discovery & Client Registry with Dynamic Registration

**Branch**: `002-discovery-client-registry` | **Date**: 2026-12-02 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/002-discovery-client-registry/spec.md`

## Summary

This feature delivers four things:

1. **SMART discovery.** Validated `AuthorizationServerSettings` (one or more FHIR base URLs
   sharing one authorization server) are turned into a conformant `.well-known/smart-configuration`
   document. Each document is pre-serialised, cacheable and CORS-enabled. Inconsistent
   configuration fails at startup, and every problem is listed.
2. **A durable client registry** for public, symmetric and asymmetric (including backend-services)
   clients. It provides strict metadata validation, Argon2id secret storage with rotation,
   optimistic concurrency, lifecycle events, and an administrative API that cannot be mounted
   without an authorizer.
3. **RFC 7591/7592 dynamic registration** with three access models:
   - initial access tokens (the default);
   - opt-in open registration with a restrictive profile;
   - trusted software statements.

   Policy profiles narrow scopes using feature 001's `negotiate`.
4. **Client key resolution** for the coming `private_key_jwt` support. It follows the IG `jku`
   rules, uses an SSRF-safe, cache-aware JWKS fetcher that is pinned to the validated IP, and
   refetches on an unknown `kid`.

The technical approach comes from [research.md](research.md):
- FastAPI routers built on framework-free services;
- repository Protocols with SQLAlchemy 2.1 async (asyncpg) and in-memory implementations,
  verified by one shared contract suite;
- Alembic migrations shipped in the package;
- joserfc for JWK and JWT work;
- httpx with a custom network backend for JWKS fetching.

## Technical Context

| Field | Value |
|---|---|
| Language/Version | Python ≥ 3.11 (CI 3.11–3.14) |
| Primary Dependencies | **New runtime:** fastapi ≥0.165, pydantic ≥2.14, sqlalchemy[asyncio] ≥2.1, asyncpg ≥0.32, alembic ≥1.20, joserfc ≥1.8, cryptography ≥51, httpx ≥0.29,<1. **New test:** testcontainers[postgres] ≥4.15, respx ≥0.23, asgi-lifespan ≥2.1. **New dev:** uvicorn (example only) |
| Storage | PostgreSQL ≥ 14 (tested on 17). Tables `fracm_client`, `fracm_registration_access_token`, `fracm_initial_access_token` |
| Testing | pytest + anyio plugin, hypothesis, respx, testcontainers PostgreSQL, httpx ASGITransport, pytest-benchmark. 100% branch coverage including `fracm.db` |
| Target Platform | Linux and macOS servers. ASGI (uvicorn or hypercorn) |
| Project Type | Library: subpackages plus mountable routers |
| Performance Goals | Discovery p95 < 50 ms at 200 concurrent requests (SC-006). A cached key resolution makes no network call (SC-007) |
| Constraints | Async-only I/O. No secrets in logs, events or reprs (SC-008). Argon2id runs off the event loop. JWKS fetch: https only, no redirects, ≤ 64 KB, 5 s timeout, public IPs only |
| Scale/Scope | About 12 new modules, roughly 3.5k LOC of source. Thousands of clients per deployment, keyset-paginated |

There are no open NEEDS CLARIFICATION items. Research R1–R12 resolves all choices.

## Constitution Check

*GATE: checked before Phase 0 and re-checked after Phase 1.*

| Principle | Gate | Pre | Post |
|---|---|---|---|
| I. Spec conformance | The conformance-page SHALLs (SMART-CONF-*), the registration and JWKS SHALLs of the asymmetric page (SMART-ASYM-*), and the key RFC 7591/7592 MUSTs (RFC7591-*) are catalogued and traced. FR-031 has a traceability gate in CI | ✅ | ✅ |
| II. Library, not application | Services are framework-free. Routers are thin factories. Storage, events, admin auth, key cache and secret hasher are Protocol extension points. No global state: settings are passed explicitly. A layering test enforces the import rules from research R12 | ✅ | ✅ |
| III. Test-first, 100% coverage | Contract suite on memory and PostgreSQL. HTTP end-to-end tests. Negative tests for every `ClientValidationCode`, registration error and SSRF rule | ✅ | ✅ |
| IV. Strict typing | mypy and pyright strict. Pydantic models and frozen dataclasses. No `Any` in public signatures (`JsonValue` is used for JSON) | ✅ | ✅ |
| V. Secure by default | Argon2id secrets. SHA-256 digests for 256-bit tokens. Constant-time compare. IAT is the default registration model and open registration is off. Admin router requires an authorizer. SSRF-pinned fetcher. `no-store` on credential responses. Masked `Secret` type | ✅ | ✅ |
| VI. Modern, documented Python | 3.11 idioms and Google-style docstrings citing IG and RFC sections | ✅ | ✅ |
| VII. SemVer & public API | Python and HTTP contracts in `contracts/`. Stable `ClientValidationCode`. New `fracm.errors.FracmError` base keeps `ScopeError` a `ValueError` (non-breaking). CHANGELOG updated | ✅ | ✅ |
| Tech constraints | FastAPI, SQLAlchemy async with asyncpg, Alembic shipped, PostgreSQL, joserfc on cryptography. Apache-2.0-compatible licenses only: MIT, BSD-3 and Apache-2.0 (see R1) | ✅ | ✅ |
| Workflow gates | ruff, mypy, pyright, pytest 100%, **Alembic check** (`alembic check`: models and migrations in sync, a new CI step), traceability | ✅ | ✅ |

No violations, so the Complexity Tracking table is empty.

## Project Structure

### Documentation (this feature)

```text
specs/002-discovery-client-registry/
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── contracts/
│   ├── http-api.md
│   ├── python-api.md
│   └── client-metadata.md
├── checklists/requirements.md
├── traceability.md          # generated during implementation
└── tasks.md                 # /speckit-tasks
```

### Source Code (repository root)

```text
src/fracm/
├── errors.py                    # FracmError base (new); scopes.ScopeError re-based
├── config/
│   ├── __init__.py
│   ├── capabilities.py          # Capability StrEnum, capability-set rules
│   ├── settings.py              # AuthorizationServerSettings, FhirEndpointSettings, Registration/Policy/TrustedIssuer/JwksFetch settings
│   └── errors.py                # ConfigurationError
├── discovery/
│   ├── __init__.py
│   ├── document.py              # build_smart_configuration (pure)
│   └── router.py                # discovery_router (ETag, CORS, cache headers)
├── jose/
│   ├── __init__.py
│   ├── jwks.py                  # validate_public_jwks
│   ├── cache_control.py         # Cache-Control/Expires → lifetime
│   ├── network.py               # SSRF-safe httpcore network backend (IP pinning)
│   ├── fetcher.py               # JwksFetcher (single-flight, refetch throttle) + KeySetCache Protocol
│   ├── resolver.py              # ClientKeyResolver (IG jku algorithm)
│   └── statements.py            # software statement verification
├── clients/
│   ├── __init__.py
│   ├── model.py                 # enums, Client, ClientDraft, Secret, IssuedSecret, ClientEvent
│   ├── validation.py            # validate_client, redirect-URI rules, ClientValidationCode
│   ├── secrets.py               # SecretHasher Protocol + Argon2idHasher, token digests
│   ├── ports.py                 # repository + SessionProvider + listener Protocols, Page
│   ├── memory.py                # in-memory repositories
│   ├── service.py               # ClientService
│   └── errors.py
├── registration/
│   ├── __init__.py
│   ├── metadata.py              # RFC 7591 metadata ⇄ ClientDraft mapping
│   ├── policy.py                # PolicyProfile application / narrowing
│   ├── service.py               # RegistrationService (+ IAT issue/revoke, RFC 7592)
│   ├── router.py                # /register, /register/{client_id}
│   └── errors.py                # RegistrationError(code)
├── admin/
│   ├── __init__.py
│   ├── schemas.py               # ClientCreate, ClientView, Page schemas
│   └── router.py                # admin_router(authorize=REQUIRED)
├── web/
│   ├── __init__.py
│   └── responses.py             # problem+json, OAuth error JSON, no-store helpers
└── db/
    ├── __init__.py
    ├── __main__.py              # `python -m fracm.db upgrade|check`
    ├── tables.py                # MetaData + Table/mapper definitions (naming convention)
    ├── repositories.py          # Sql*Repository implementations
    ├── session.py               # create_engine, session_provider
    ├── migrate.py               # upgrade()/check() using shipped alembic env
    └── migrations/
        ├── env.py
        ├── script.py.mako
        └── versions/0001_client_registry.py

examples/minimal_server.py       # SC-005 demo (excluded from wheel)

tests/
├── unit/{config,discovery,clients,registration,jose}/
├── contract/                    # repository contract suite (memory + postgres)
├── http/                        # ASGI end-to-end: discovery, admin, registration
├── conformance/                 # statements.toml extended; test_discovery_conformance.py, test_registration_conformance.py
├── security/                    # secret leakage checks (logs, events, reprs, rows)
├── architecture/test_layering.py
└── benchmarks/test_discovery_perf.py
```

**Structure Decision**: Continue the single-library `src/` layout, with one subpackage per
responsibility (research R12). Framework code (FastAPI, SQLAlchemy) is confined to `router.py`
modules, `web` and `db`, so the services stay testable without HTTP or a database.
`tools/traceability.py` is generalised to read every `tests/conformance/*.toml` catalogue and to
write per-feature matrices.

## Phase Summary

- **Phase 0 (done)**: [research.md](research.md), decisions R1–R12.
- **Phase 1 (done)**: [data-model.md](data-model.md), [contracts/](contracts/),
  [quickstart.md](quickstart.md).
- **Phase 2 (next)**: `/speckit-tasks`. The expected order is:
  1. dependencies and the `FracmError` base;
  2. config and the US1 discovery work;
  3. clients domain, validation, ports, memory repositories and the db layer with migrations;
  4. US2: services and the admin router;
  5. US3: registration (IAT, open, statements; RFC 7592);
  6. US4: JWKS fetcher and resolver;
  7. polish: conformance, security tests, benchmark, example, docs and CI (Postgres service plus
     `alembic check`).

## Complexity Tracking

No constitution violations, so there is nothing to justify.
