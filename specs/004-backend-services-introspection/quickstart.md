# Quickstart & Validation Guide: Backend Services, Introspection and Revocation

## Prerequisites

- Docker, for the PostgreSQL contract, multi-instance and benchmark suites.
- Features 001–003 merged (this branch builds on them).

```bash
git switch 004-backend-services-introspection
uv sync --all-groups
uv run python -m fracm.db upgrade                         # migrations 0001–0005
```

## Quality gates

```bash
uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run pyright
uv run pytest                                             # 100% coverage, incl. PostgreSQL
uv run python -m fracm.db check                           # alembic check (0005 in sync)
uv run pytest -m benchmark -s tests/benchmarks/test_introspection_perf.py   # request latency
FRACM_BENCH_SC003=1 uv run pytest -m benchmark -s tests/benchmarks/test_introspection_perf.py \
    -k sc003   # SC-003 on a dedicated host: uvicorn workers + multi-process load (FRACM_BENCH_WORKERS,
               # FRACM_BENCH_CLIENTS tune the process counts)
uv run python tools/traceability.py --check               # SMART-BACKEND, SMART-INTROSPECT, RFC7662, RFC7009, RFC8707
```

## Scenario checks

| # | Validates | Command | Expected |
|---|---|---|---|
| 1 | US1, SC-001 | `uv run pytest tests/e2e/test_backend_services.py tests/e2e/test_authlib_interop.py -k backend` | Inline-JWKS and `jwks_uri` clients get a ≤300 s token with no refresh/ID token; Authlib `AsyncOAuth2Client` (`PrivateKeyJWT`, `client_credentials`) gets a token; the token verifies against `/jwks` |
| 2 | US1 errors, SC-002 | `uv run pytest tests/unit/token_endpoint/test_client_credentials.py` | Every audience, scope and assertion rejection returns the code in [contracts/http-api.md](contracts/http-api.md) and issues nothing |
| 3 | US2, SC-005 | `uv run pytest tests/unit/tokens/test_inspection.py tests/e2e/test_introspection.py` | Tokens from standalone, EHR, refresh and backend flows introspect as issued; every inactive reason yields identical bytes; unauthenticated callers and ordinary clients get 401 |
| 4 | US3, SC-006 | `uv run pytest tests/e2e/test_revocation.py` | Refresh revocation ends the family; access revocation ends one token; foreign/unknown/repeat give identical empty 200s |
| 5 | US3-7/8, SC-008a | `uv run pytest tests/http/test_admin_grants.py tests/http/test_admin_resource_servers.py` | Bulk revocation counts grants, removes consent, requires the admin authorizer; credential rotation grace works |
| 6 | US4 | `uv run pytest tests/conformance/test_discovery_conformance.py -k "backend or introspection or revocation"` | Fields present exactly when enabled |
| 7 | SC-004, edge "replay across instances" | `uv run pytest tests/e2e/test_multi_instance.py -m postgres -k "revocation or assertion"` | Revocation on instance A is visible on B immediately; one assertion succeeds once across both |
| 8 | SC-008 | `uv run pytest tests/security/test_lifecycle_leakage.py` | No token, assertion, credential or digest in logs, events or rows |

## Manual smoke test

`examples/smart_server.py` enables backend services, introspection and revocation and prints a
resource-server credential at startup (demo only).

```bash
export FRACM_MASTER_KEY=$(python -c "import os,base64;print(base64.b64encode(os.urandom(32)).decode())")
uv run uvicorn examples.smart_server:app --port 8000
```

1. Register a backend client with an inline JWKS through `POST /admin/clients`
   (`grant_types: ["client_credentials"]`, `scope: "system/Observation.rs"`).
2. Obtain a token with any SMART backend client (for example the Authlib snippet in
   `tests/e2e/test_authlib_interop.py`).
3. Introspect it:
   `curl -u "$RS_ID:$RS_CREDENTIAL" -d "token=$TOKEN" http://localhost:8000/introspect` →
   `"active": true`.
4. Revoke it:
   `curl -d "token=$TOKEN" -d "client_assertion_type=…" -d "client_assertion=…" http://localhost:8000/revoke`
   → 200, and step 3 now returns `{"active":false}`.
