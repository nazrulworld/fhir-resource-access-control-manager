# Quickstart & Validation Guide: Resource-Server Guard

## Prerequisites

- Features 001–004 merged; Docker for the PostgreSQL suites.
- Network access once, only to regenerate the compartment table (`tools/gen_compartments.py`).

```bash
git switch 005-resource-server-guard
uv sync --all-groups
uv run python tools/gen_compartments.py --check     # generated table matches HL7 4.0.1 / 5.0.0
```

## Quality gates

```bash
uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run pyright
uv run pytest                                        # 100% coverage, incl. PostgreSQL
uv run pytest -m benchmark -s tests/benchmarks/test_guard_perf.py    # SC-005 (< 5 ms p95)
uv run python tools/traceability.py --check          # SMART-GUARD-*, RFC6750-*
```

## Scenario checks

| # | Validates | Command | Expected |
|---|---|---|---|
| 1 | US1, SC-001 | `uv run pytest tests/unit/guard/test_validation.py tests/e2e/test_guard_tokens.py` | Missing, malformed, expired, revoked, foreign-audience, disabled-client tokens → 401 with the challenges of [contracts/http-behaviour.md](contracts/http-behaviour.md); AS down → 503; public paths need no token |
| 2 | US2, SC-002 | `uv run pytest tests/unit/guard/test_decision.py tests/conformance/test_guard_conformance.py` | Every interaction × context × scope case matches the IG; `insufficient_scope` names a permitting scope; operations/batches/`user/` refused without policy |
| 3 | US3, SC-003 | `uv run pytest tests/unit/guard/test_patient.py tests/unit/guard/test_writes.py` | Searches narrowed to the context patient; other patients refused; write bodies referencing other patients refused |
| 4 | US4, SC-004 | `uv run pytest tests/unit/guard/test_narrowing.py` | Granular searches narrowed; mixed values reduced; inexpressible constraints become required or are refused |
| 5 | US5, FR-017/018 | `uv run pytest tests/unit/guard/test_middleware.py` | Access context available; unacknowledged constraint → 500; events carry no token |
| 6 | FR-022, SC-003/004/006 | `uv run pytest tests/guard_kit` | The conformance kit passes against the reference server and **fails** against the deliberately broken server |
| 7 | End to end | `uv run pytest tests/e2e/test_guarded_fhir.py` | `smart_server` + guard + reference server: standalone, EHR and backend tokens behave as specified; revocation immediate |
| 8 | SC-008 | `uv run pytest tests/security/test_guard_leakage.py` | No token in logs, events or error bodies |

## Integrator self-check

Integrators verify their own FHIR server with the kit (see
[contracts/python-api.md](contracts/python-api.md) "Conformance kit"): implement a `Seeder`
for their store, then `run_conformance(app, seeder=..., tokens=..., base_url=...)`; the report
lists every scenario that leaked data or failed to refuse.
