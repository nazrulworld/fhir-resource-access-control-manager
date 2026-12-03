# Quickstart & Validation Guide: Authorization Code Flow

## Prerequisites

- Docker, for the PostgreSQL tests (multi-instance and contract suites).
- `uv run playwright install chromium`, for the `a11y` audit.

```bash
git switch 003-authorization-code-flow
uv sync --all-groups
uv run python -m fracm.db upgrade                         # migrations 0001–0004
```

## Quality gates

```bash
uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run pyright
uv run pytest                                             # 100% coverage, incl. PostgreSQL
uv run pytest -m a11y --no-cov                            # SC-006 (Chromium + axe-core)
uv run pytest -m benchmark --benchmark-only tests/benchmarks/test_token_perf.py   # SC-005
uv run python tools/traceability.py --check               # SMART-LAUNCH, RFC7636, OIDC, RFC9207
```

## Scenario checks

| # | Validates | Command | Expected |
|---|---|---|---|
| 1 | US1, SC-001 | `uv run pytest tests/e2e/test_standalone_flow.py` | The browser flow and an Authlib `AsyncOAuth2Client` (PKCE) both get tokens. The `id_token` validates against `/jwks` |
| 2 | US2 | `uv run pytest tests/e2e/test_ehr_launch.py` | Context round-trips. Reuse, expiry, other client, other user and no-session cases all fail as specified |
| 3 | US3, SC-007 | `uv run pytest tests/unit/keys tests/e2e/test_oidc.py` | ID-token claims are correct, rotation keeps old tokens verifiable, `prompt=none` behaves |
| 4 | US4, SC-006, SC-011 | `uv run pytest tests/ui` (+ `-m a11y`) | Consent subset, deny, template override, CSRF and framing headers, pseudo-locale coverage |
| 5 | US5, SC-009 | `uv run pytest tests/unit/token_endpoint tests/e2e/test_refresh.py` | Every `private_key_jwt` rejection path, refresh rotation, and family revocation on replay |
| 6 | SC-012 | `uv run pytest tests/e2e/test_multi_instance.py -m postgres` | Alternating two app instances works; concurrent redemption succeeds exactly once |
| 7 | SC-008, SC-010 | `uv run pytest tests/security` | No secrets in logs, events or rows. No plaintext private keys. A wrong master key fails startup |

## Manual smoke test

`examples/smart_server.py` adds the authorization server to the feature 002 example:
- the dev authenticator (`FRACM_DEMO_USERS`);
- an in-memory `UserDirectory`;
- `DatabaseKeyProvider` with a master key from `FRACM_MASTER_KEY`.

```bash
export FRACM_MASTER_KEY=$(python -c "import os,base64;print(base64.b64encode(os.urandom(32)).decode())")
uv run uvicorn examples.smart_server:app --port 8000
```

Then open the SMART App Launcher, or any PKCE client, against `http://localhost:8000/fhir`.
