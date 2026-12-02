# Quickstart & Validation Guide: SMART Scope Parser

## Prerequisites

- `uv` 0.13 or later.
- Python 3.11 or later (uv can install it).
- Commands run from the repository root.

```bash
uv sync --all-groups          # creates .venv with dev/test tooling
```

## Quality gates (all must pass)

```bash
uv run ruff check . && uv run ruff format --check .
uv run mypy                   # strict, configured in pyproject.toml
uv run pyright                # strict
uv run pytest                 # unit + conformance + property tests, 100% branch coverage gate
uv run pytest -m benchmark --benchmark-only   # SC-004, on demand
```

## Scenario checks

| # | Validates | How | Expected |
|---|---|---|---|
| 1 | Story 1 / SC-001 | `uv run pytest tests/conformance/test_scopes_ig.py` | Every IG example passes |
| 2 | Story 1 / SC-002 | `uv run pytest tests/unit/scopes/test_parser_errors.py` | Every edge case is rejected with the documented `ReasonCode` |
| 3 | Story 2 / SC-003 | `uv run pytest tests/unit/scopes/test_access_table.py` | At least 200 decision-table rows pass |
| 4 | Story 3 | `uv run pytest tests/unit/scopes/test_negotiation.py` | Acceptance scenarios 1–7 pass |
| 5 | Story 4 / SC-005 | `uv run pytest tests/property` | Hypothesis invariants hold (data-model.md §Invariants) |
| 6 | SC-007 | `uv run python tools/traceability.py --check` | Every `SMART-SCOPES-*` statement has at least one test |
| 7 | R1 drift | `uv run pytest tests/unit/fhir/test_resource_types_drift.py` | The static tables match `fhir.resources` 8.4.x |

## Interactive smoke test

```bash
uv run python - <<'PY'
from fracm.scopes import parse_scopes, check_access, negotiate, ScopeContext, Interaction

s = parse_scopes("launch/patient patient/Observation.rs?category=http://terminology.hl7.org/CodeSystem/observation-category|laboratory openid fhirUser")
print(check_access(s, context=ScopeContext.PATIENT,
                   interaction=Interaction.SEARCH_TYPE, resource_type="Observation"))
# -> AccessDecision(outcome=ALLOW_WITH_CONSTRAINTS, alternatives=({category=…|laboratory},), …)

r = negotiate("patient/*.cruds offline_access", allowed=parse_scopes("patient/*.rs offline_access"))
print(r.scope_string, [d.code for d in r.dropped])
# -> "offline_access patient/*.rs"  ['permissions-reduced-by-client-policy']
PY
```

See [contracts/public-api.md](contracts/public-api.md) for the full API and
[contracts/scope-grammar.md](contracts/scope-grammar.md) for the accepted grammar.
