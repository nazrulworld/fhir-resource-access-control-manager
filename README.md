# fhir-resource-access-control-manager (`fracm`)

A typed Python toolkit implementing the HL7
[SMART App Launch](https://hl7.org/fhir/smart-app-launch/) specification (v2.2.0). You use it to
build your own SMART-enabled FHIR **authorization server** and **resource server**.

> **Status:** pre-alpha. Available now:
>
> - `fracm.scopes`: SMART scope parsing, access decisions and negotiation.
> - `fracm.discovery`: the `.well-known/smart-configuration` document.
> - `fracm.clients`, `fracm.admin` and `fracm.db`: a PostgreSQL-backed client registry with an
>   administrative API.
> - `fracm.registration`: RFC 7591/7592 dynamic registration.
> - `fracm.jose`: JWK validation, SSRF-safe JWKS fetching and key resolution.
>
> The authorization and token endpoints, the resource-server guard, App State and user-access
> brands are planned.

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

## Discovery, client registry and dynamic registration

```python
from fastapi import FastAPI, HTTPException, Request

from fracm.admin import AdminPrincipal, admin_router
from fracm.clients import ClientService
from fracm.config import AuthorizationServerSettings, FhirEndpointSettings, RegistrationSettings
from fracm.db import create_engine, session_provider
from fracm.discovery import discovery_router
from fracm.registration import RegistrationService, registration_router
from fracm.scopes import parse_scopes

settings = AuthorizationServerSettings(  # validated at startup: every problem is reported at once
    token_endpoint="https://auth.example.org/token",
    authorization_endpoint="https://auth.example.org/authorize",
    registration_endpoint="https://auth.example.org/register",
    capabilities=frozenset(
        {"launch-standalone", "client-public", "context-standalone-patient", "permission-patient"}
    ),
    registration=RegistrationSettings(enabled=True),  # initial access tokens required by default
    endpoints=(
        FhirEndpointSettings(
            base_url="https://ehr.example.org/fhir",
            scopes_supported=parse_scopes("launch/patient patient/*.rs"),
        ),
    ),
)

engine = create_engine("postgresql+asyncpg://user:password@db/app")  # `python -m fracm.db upgrade`
clients = ClientService(settings=settings, sessions=session_provider(engine))
registration = RegistrationService(clients)


async def authorize(request: Request) -> AdminPrincipal:  # your own admin authentication
    if request.headers.get("authorization") != "Bearer ...":
        raise HTTPException(status_code=401)
    return AdminPrincipal(id="ops")


app = FastAPI()
app.include_router(discovery_router(settings))  # GET /fhir/.well-known/smart-configuration
app.include_router(admin_router(clients, registration, authorize=authorize), prefix="/admin")
app.include_router(registration_router(registration))  # POST /register (RFC 7591/7592)
```

- **Discovery** serves a conformant, cacheable (`ETag`, `Cache-Control`) and CORS-enabled
  document for every configured FHIR base URL.
- **Admin API** requires an authorizer and uses `If-Match` for optimistic concurrency.
  Client secrets are Argon2id-hashed and shown once.
- **Dynamic registration** supports initial access tokens (the default), opt-in open
  registration, and software statements from trusted issuers.
- See `examples/minimal_server.py` for a runnable server.

## Development

```bash
uv sync --all-groups
uv run ruff check . && uv run ruff format --check .
uv run mypy && uv run pyright
uv run pytest                                  # 100% branch coverage gate (needs Docker for PostgreSQL)
uv run pytest -m "not postgres" --no-cov       # fast loop without Docker
uv run pytest -m benchmark --benchmark-only    # performance checks
```

## License

Apache-2.0. See [LICENSE](LICENSE).
