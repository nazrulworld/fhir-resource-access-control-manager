# fhir-resource-access-control-manager (`fracm`)

A typed Python toolkit implementing the HL7
[SMART App Launch](https://hl7.org/fhir/smart-app-launch/) specification (v2.2.0). You use it to
build your own SMART-enabled FHIR **authorization server** and **resource server**.

> **Status:** pre-alpha. The first building block, `fracm.scopes` (the SMART scope parser, access
> decisions and negotiation), is available. The authorization server, the resource-server guard,
> dynamic client registration, App State and user-access brands are planned.

## Install

```bash
pip install fhir-resource-access-control-manager
```

Requires Python 3.11 or later. The import package is `fracm`.

## SMART scopes in 30 seconds

```python
from fracm.scopes import Interaction, ScopeContext, check_access, negotiate, parse_scopes

granted = parse_scopes(
    "launch/patient openid fhirUser "
    "patient/Observation.rs?category=http://terminology.hl7.org/CodeSystem/observation-category|laboratory"
)

decision = check_access(
    granted,
    context=ScopeContext.PATIENT,
    interaction=Interaction.SEARCH_TYPE,
    resource_type="Observation",
)
print(decision.outcome)  # AccessOutcome.ALLOW_WITH_CONSTRAINTS
print(decision.alternatives)  # (frozenset({Constraint(name='category', value='...|laboratory')}),)

result = negotiate(
    "patient/*.cruds offline_access",
    allowed=parse_scopes("patient/*.rs offline_access"),
)
print(result.scope_string)  # offline_access patient/*.rs
```

## Development

```bash
uv sync --all-groups
uv run ruff check . && uv run ruff format --check .
uv run mypy && uv run pyright
uv run pytest                                  # 100% branch coverage gate
uv run pytest -m benchmark --benchmark-only    # performance checks
```

## License

Apache-2.0. See [LICENSE](LICENSE).
