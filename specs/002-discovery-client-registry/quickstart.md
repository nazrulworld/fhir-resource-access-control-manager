# Quickstart & Validation Guide: Discovery & Client Registry

## Prerequisites

- uv 0.13 or later and Python 3.11 or later.
- Docker for the PostgreSQL tests. The full gate needs it; testcontainers starts `postgres:17`.

```bash
git switch 002-discovery-client-registry
uv sync --all-groups
```

## Quality gates

```bash
uv run ruff check . && uv run ruff format --check .
uv run mypy && uv run pyright
uv run pytest                                  # full suite incl. PostgreSQL contract tests, 100% coverage
uv run pytest -m "not postgres" --no-cov       # fast inner loop without Docker
uv run python tools/traceability.py --check    # SMART-CONF-*, SMART-ASYM-*, RFC7591-* catalogued
```

## Scenario checks

| # | Validates | Command | Expected |
|---|---|---|---|
| 1 | US1 / SC-001 | `uv run pytest tests/conformance/test_discovery_conformance.py` | Every conformance SHALL passes |
| 2 | US1 config errors | `uv run pytest tests/unit/config` | Each invalid configuration is rejected with every problem listed |
| 3 | US2 | `uv run pytest tests/http/test_admin_api.py` | CRUD, disable, rotate, 412/428 concurrency |
| 4 | US2 / SC-003 | `uv run pytest tests/unit/clients/test_validation.py` | Every invalid registration is rejected with its `ClientValidationCode` |
| 5 | US3 / SC-004 | `uv run pytest tests/http/test_registration_api.py` | RFC 7591/7592 lifecycle; IAT, open and software-statement models |
| 6 | US4 / SC-007 | `uv run pytest tests/unit/jose` | Cache, jku, refetch, SSRF rejection |
| 7 | Repos | `uv run pytest tests/contract -m postgres` | The contract suite passes on PostgreSQL |
| 8 | SC-006 | `uv run pytest -m benchmark --benchmark-only tests/benchmarks/test_discovery_perf.py` | p95 < 50 ms at 200 concurrent requests |
| 9 | SC-008 | `uv run pytest tests/security` | No secret appears in logs, events, reprs or stored rows |

## Manual smoke test (SC-005)

`examples/minimal_server.py` (added by this feature) wires the following:
- `AuthorizationServerSettings` with one R4 endpoint;
- `discovery_router`;
- `admin_router` with a static-token authorizer for the demo;
- `registration_router`;
- the SQL repositories.

```bash
docker run -d --name fracm-pg -e POSTGRES_PASSWORD=fracm -p 5432:5432 postgres:17
export FRACM_DATABASE_URL=postgresql+asyncpg://postgres:fracm@localhost:5432/postgres
uv run python -m fracm.db upgrade                       # apply shipped migrations
uv run uvicorn examples.minimal_server:app --port 8000

curl -s localhost:8000/fhir/.well-known/smart-configuration | jq .
curl -s -X POST localhost:8000/admin/clients -H 'Authorization: Bearer demo-admin' \
     -H 'Content-Type: application/json' \
     -d '{"client_type":"public","redirect_uris":["https://app.example.org/cb"],"scope":"launch/patient patient/*.rs openid fhirUser"}' | jq .
```

Expected results:
- The discovery JSON contains `code_challenge_methods_supported: ["S256"]`.
- The create call returns 201 with a `client_id`.

`uvicorn` is a dev-only dependency used by the example.
