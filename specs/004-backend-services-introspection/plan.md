# Implementation Plan: Backend Services, Token Introspection and Revocation

**Branch**: `004-backend-services-introspection` | **Date**: 2026-12-03 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/004-backend-services-introspection/spec.md`

## Summary

This feature completes the token lifecycle of the SMART authorization server:

- the `client_credentials` grant at the existing `/token` endpoint for backend services,
  authenticated only by `private_key_jwt` (reusing the feature 003 verifier, `jti` table and
  JWKS fetcher), with RFC 8707 `resource`/`aud` audience selection, `system/`-only scope
  negotiation, and ≤ 300 s access tokens with no refresh or ID token;
- an RFC 7662 introspection endpoint callable only by **registered resource servers** with
  fracm-issued opaque credentials (Basic or Bearer, SHA-256 verifiers, rotation grace), each
  bound to the FHIR base URLs it serves, returning byte-identical `{"active":false}` for every
  inactive reason;
- an RFC 7009 revocation endpoint using the token endpoint's client authentication, where
  revoking a refresh token ends the whole grant and foreign or unknown tokens are silent no-ops;
- administrative grant listing and bulk revocation (by user, client, or single grant) that also
  removes remembered consent;
- discovery fields and one-call wiring that appear exactly when the features are configured.

A shared `TokenInspector` in `fracm.tokens` decides "is this our token, and is it active" for
both endpoints (and for the later guard). It verifies our JWTs against published keys and reads
the token record and the client status in one query. Revocation is database-backed and never
cached, so it takes effect on every instance at once.

The technical approach is in [research.md](research.md) (R1–R14).

## Technical Context

| Field | Value |
|---|---|
| Language/Version | Python ≥ 3.11 (CI 3.11–3.14) |
| Primary Dependencies | Existing only: FastAPI, Pydantic, SQLAlchemy/asyncpg, Alembic, joserfc, cryptography, httpx, python-multipart. Test: Authlib (interop, already present). **No new dependencies** (R1) |
| Storage | PostgreSQL. Migration `0005_token_lifecycle`: table `fracm_resource_server`; indexes on `access_token(user_id)`, `access_token(client_id)`, `refresh_family(user_id)`, `refresh_family(client_id)`, `consent(client_id)`. Additive only |
| Testing | pytest + anyio; unit, contract (memory and PostgreSQL), HTTP admin tests, ASGI end-to-end flows, Authlib interop, two-instance test, conformance traceability, introspection benchmark, leakage security test |
| Target Platform | ASGI servers on Linux or macOS; multiple instances behind a load balancer |
| Project Type | Library: subpackages, mountable routers, Protocol hooks |
| Performance Goals | Introspection p95 < 50 ms at 200 concurrent requests (SC-003): two indexed queries (credential digest, token record joined with client status), cached verification key set, no Argon2 on the hot path |
| Constraints | Backend tokens ≤ 300 s (settings ceiling). No secrets accepted for `client_credentials`. Inactive and revocation responses indistinguishable (SC-005, SC-006). No token, assertion, credential or digest in logs, events or rows (SC-008). `Cache-Control: no-store` everywhere |
| Scale/Scope | 3 new subpackages (`resource_servers`, `introspection`, `revocation`), 2 new modules (`tokens/inspection.py`, `token_endpoint/client_credentials.py`), 2 admin route modules, 1 migration; roughly 2–2.5k lines of source |

There are no open NEEDS CLARIFICATION items. The spec's clarification session settled caller
authorization, bulk revocation, secrets for backend services, audience selection and
introspection scoping. The remaining design choices (credential hashing, the meaning of `exp`
for refresh tokens, the event shape for inactive introspections) are decided in R8, R9 and R12.

## Constitution Check

*GATE: checked before Phase 0 and re-checked after Phase 1.*

| Principle | Gate | Pre | Post |
|---|---|---|---|
| I. Spec conformance | New catalogue `backend_services.toml`: SMART-BACKEND-\* (backend-services.html), SMART-INTROSPECT-\* (token-introspection.html), RFC7662-\*, RFC7009-\*, RFC8707-\* for the parts implemented; enforced by `tools/traceability.py --check` (SC-007). Stricter readings documented: no secrets for backend services, `invalid_target` for disallowed audiences, introspection limited to bound audiences | ✅ | ✅ |
| II. Library, not application | `TokenInspector`, `ClientCredentialsGrant`, `ResourceServerService`, `IntrospectionService`, `RevocationService`, `GrantAdministration` are framework-free; routers are thin; `ResourceServerAuthenticator` is a Protocol; every endpoint is mountable independently (FR-021); admin routes are opt-in keyword arguments | ✅ | ✅ |
| III. Test-first, 100% coverage | Negative tests for every assertion, audience and scope rejection; every inactive reason; every revocation no-op path; resource-server credential states; contract suite on both backends; two-instance test | ✅ | ✅ |
| IV. Strict typing | mypy strict and pyright strict; `InspectedToken` is a closed union matched exhaustively; no `Any` on public signatures | ✅ | ✅ |
| V. Secure by default | Backend tokens ≤ 300 s by settings ceiling; `private_key_jwt` only (defence-in-depth check in the grant); `jti` replay table shared across instances; resource-server credentials 256-bit, stored as SHA-256 digests, compared in constant time; introspection authenticates before reading the body; byte-identical inactive responses; revocation never reveals existence; no secrets in logs/events | ✅ | ✅ |
| VI. Modern, documented Python | Google-style docstrings citing backend-services.html, token-introspection.html, RFC 7662, RFC 7009, RFC 8707 sections | ✅ | ✅ |
| VII. SemVer & public API | Contracts in `contracts/`; all additions optional (new kwargs, new names, new enum members); migration additive; CHANGELOG *Added* entry | ✅ | ✅ |
| Tech constraints | No new dependencies | ✅ | ✅ |
| Workflow gates | ruff, mypy, pyright, pytest 100%, `alembic check`, traceability, benchmark marker | ✅ | ✅ |

**Deviation note (Principle V, "client secrets … stored only as hashes")**: resource-server
credentials are hashed with SHA-256 rather than Argon2id. This is compliant (a hash is stored)
and justified in R9: the value is 256-bit random, so a slow hash adds no security but would
break SC-003. Registration access tokens in feature 002 use the same approach.

No violations, so the Complexity Tracking table is empty.

## Project Structure

### Documentation (this feature)

```text
specs/004-backend-services-introspection/
├── plan.md  research.md  data-model.md  quickstart.md
├── contracts/{http-api.md, python-api.md}
├── checklists/requirements.md
└── tasks.md                      # /speckit-tasks
```

### Source Code

```text
src/fracm/
├── config/settings.py            # + TokenSettings.backend_access_token_lifetime; issuer required
│                                 #   with introspection/revocation endpoints
├── web/forms.py                  # NEW: shared form parsing (moved from token_endpoint/router.py)
├── storage/
│   ├── ports.py                  # + ResourceServerRepository, inspect/revoke/list methods
│   ├── records.py                # + ResourceServerRecord
│   └── memory.py                 # + in-memory implementations
├── tokens/
│   ├── inspection.py             # NEW: TokenInspector, InspectedAccessToken/RefreshToken
│   └── service.py                # + issue_for_client, revoke_access_token, revoke_grant
├── token_endpoint/
│   ├── client_credentials.py     # NEW: ClientCredentialsGrant (audience, scopes)
│   ├── grants.py                 # + client_credentials dispatch
│   └── router.py                 # uses fracm.web.forms
├── resource_servers/             # NEW
│   ├── __init__.py  model.py  credentials.py  errors.py  service.py
├── introspection/                # NEW
│   ├── __init__.py  result.py  service.py  router.py
├── revocation/                   # NEW
│   ├── __init__.py  service.py (RevocationService)  grants.py (GrantAdministration, GrantView,
│   │                GrantFilter)  errors.py  router.py
├── admin/
│   ├── router.py                 # + optional resource_servers=, grants=
│   ├── resource_servers.py       # NEW routes
│   ├── grants.py                 # NEW routes
│   └── schemas.py                # + views
├── authz/events.py               # + TOKEN_INTROSPECTED, TOKEN_REVOKED, GRANTS_REVOKED
├── server.py                     # + wiring (R13)
└── db/
    ├── tables.py                 # + fracm_resource_server, indexes
    ├── repositories/{tokens.py, authz.py, resource_servers.py (NEW), uow.py}
    └── migrations/versions/0005_token_lifecycle.py

examples/smart_server.py          # backend services + introspection + revocation enabled

tests/
├── unit/{tokens/test_inspection.py, token_endpoint/test_client_credentials.py,
│         resource_servers/, introspection/, revocation/}
├── contract/                     # + resource-server and lifecycle repository suites
├── http/{test_admin_resource_servers.py, test_admin_grants.py}
├── e2e/{test_backend_services.py, test_introspection.py, test_revocation.py}
│                                 # + Authlib backend case, multi-instance revocation/assertion
├── security/test_lifecycle_leakage.py
├── architecture/test_layering.py # + introspection, revocation, resource_servers as pure packages
├── conformance/backend_services.toml + test_backend_services_conformance.py
└── benchmarks/test_introspection_perf.py
```

**Structure decision**: follow the one-responsibility-per-subpackage layering of features
001–003. Token-level logic (`TokenInspector`, backend issuance, single-token and family
revocation) extends `fracm.tokens` so the later guard can reuse it without HTTP. Each endpoint
gets its own subpackage because the callers, authentication and mounting are independent
(FR-021). Resource servers are a separate registry, not a client type, so no client credential
can ever authenticate an introspection call (R9).

## Phase Summary

- **Phase 0 (done)**: [research.md](research.md), decisions R1–R14.
- **Phase 1 (done)**: [data-model.md](data-model.md), [contracts/](contracts/),
  [quickstart.md](quickstart.md).
- **Phase 2 (next)**: `/speckit-tasks`. The expected order is:
  1. setup: settings field and validation, `fracm.web.forms` extraction, event types;
  2. foundational: storage ports + memory backend, `ResourceServerRecord`, tables, migration
     0005, repositories, contract suites; `TokenInspector`;
  3. US1: `ClientCredentialsGrant`, `issue_for_client`, grant dispatch, Authlib interop;
  4. US2: resource-server registry and admin routes, `IntrospectionService`, router;
  5. US3: `RevocationService`, router, `GrantAdministration` and admin routes;
  6. US4: discovery tests and `smart_server` wiring;
  7. polish: multi-instance, leakage test, benchmark, conformance catalogue, example, docs,
     CHANGELOG.

## Complexity Tracking

No constitution violations, so there is nothing to justify.
