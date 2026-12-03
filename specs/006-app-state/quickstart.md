# Quickstart: validating App State (006, experimental)

Prerequisites: `uv sync`; Docker for the PostgreSQL tests.

## 1. Run the feature's tests

```bash
uv run pytest -q tests/unit/appstate tests/contract/test_app_state_store.py \
  tests/e2e/test_app_state.py tests/conformance/test_app_state_conformance.py
```

Expected: all pass. The contract tests run each store scenario against
`InMemoryAppStateStore` and `SqlAppStateStore` (PostgreSQL through testcontainers).

## 2. End-to-end round trip (User Story 1)

`tests/e2e/test_app_state.py` drives `smart_server` with App State enabled at
`https://ehr.example.org/appstate`:

1. Obtain a token for a practitioner user with `user/Basic.cruds` (standalone launch).
2. `POST /appstate/Basic` with code `https://app.example.org|display-preferences`, subject
   = the user's absolute `fhirUser`, one `valueString` extension → 201, `ETag: W/"1"`.
3. `GET /appstate/Basic?code=…&subject=…` → Bundle with that record, extension unchanged.
4. `PUT /appstate/Basic/{id}` with `If-Match: W/"1"` → 200, `ETag: W/"2"`; again with
   `W/"1"` → 412.
5. `DELETE …` with `If-Match: W/"2"` → 204; search → empty; `PUT` by the id → 412.

## 3. Isolation (User Story 2)

The conformance matrix (`tests/conformance/test_app_state_conformance.py`) covers every
combination of two apps × own/foreign code × patient/user/global subject × matching/other
subject × scope present/absent/narrowed, asserting 403 for unreachable requests (identical bodies
whether or not records exist) and 412 for update/delete of unreachable ids (SC-001, FR-015).

## 4. Discovery (User Story 3)

```bash
uv run pytest -q tests/unit/discovery -k app_state
```

`smart-app-state` in `capabilities` and an `associated_endpoints` entry when enabled; nothing
when disabled.

## 5. Limits and retention (User Stories 4, 5)

```bash
uv run pytest -q tests/unit/appstate -k "size or shape or cap or cleanup"
```

Oversized (> 256 KB) → 413; malformed → 400; code/subject change → 412; 101st record for one
subject → 422; cleanup keeps records within 30 days of the last trusting app's removal and deletes
them after.

## 6. Concurrency and performance

```bash
uv run pytest -q tests/contract/test_app_state_store.py -k concurrent    # SC-002
uv run pytest -q --no-cov -m benchmark -s tests/benchmarks/test_app_state_perf.py  # SC-005
```

Expected: exactly one of N concurrent updates at the same version succeeds; p95 < 50 ms with
100 000 stored records on PostgreSQL.

## 7. Demo

`examples/smart_server.py` enables App State with `InMemoryAppStateStore` at `/appstate`;
`curl http://127.0.0.1:8000/fhir/.well-known/smart-configuration` shows the capability and the
associated endpoint.
