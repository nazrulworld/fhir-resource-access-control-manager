# fhir-resource-access-control-manager (`fracm`)

A typed Python toolkit implementing the HL7
[SMART App Launch](https://hl7.org/fhir/smart-app-launch/) specification (v2.2.0). You use it to
build your own SMART-enabled FHIR **authorization server** and to protect your FHIR **resource
server**.

**Documentation: <https://nazrulworld.github.io/fhir-resource-access-control-manager/stable/>**

> **Status:** pre-alpha. The API may change between minor releases until 1.0. Features the
> specification marks experimental, such as App State, are marked experimental in fracm too.

## Install

```bash
pip install fhir-resource-access-control-manager
```

Requires Python 3.11 or later. The import package is `fracm`. The authorization server stores
its records in PostgreSQL; see
[Installation](https://nazrulworld.github.io/fhir-resource-access-control-manager/stable/getting-started/installation.html).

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

result = negotiate(
    "patient/*.cruds offline_access",
    allowed=parse_scopes("patient/*.rs offline_access"),
)
print(result.scope_string)  # offline_access patient/*.rs
```

## What is in the box

fracm is a library, not a turnkey server: it owns the protocol, and you plug in your users,
patients, consent rules and storage through small Protocols.

- **[Scopes](https://nazrulworld.github.io/fhir-resource-access-control-manager/stable/guides/scopes.html)**:
  SMART v1 and v2 scopes, granular `?param` scopes, access decisions and negotiation.
- **[Discovery](https://nazrulworld.github.io/fhir-resource-access-control-manager/stable/guides/discovery.html)**:
  `.well-known/smart-configuration` for every FHIR base URL.
- **[User-access brands](https://nazrulworld.github.io/fhir-resource-access-control-manager/stable/guides/brands.html)**:
  publish a public Brand Bundle of your brands, portals and endpoints, managed through the admin
  API, with discovery always linked to it.
- **[Client registry](https://nazrulworld.github.io/fhir-resource-access-control-manager/stable/guides/client-registry.html)**
  with an admin API, and
  **[dynamic registration](https://nazrulworld.github.io/fhir-resource-access-control-manager/stable/guides/dynamic-registration.html)**
  (RFC 7591/7592).
- **[Authorization server](https://nazrulworld.github.io/fhir-resource-access-control-manager/stable/guides/authorization-server.html)**:
  standalone and EHR launch, PKCE, OpenID Connect and an accessible default
  [UI](https://nazrulworld.github.io/fhir-resource-access-control-manager/stable/guides/ui.html),
  wired with one call to `smart_server`.
- **[Tokens](https://nazrulworld.github.io/fhir-resource-access-control-manager/stable/guides/tokens.html)**,
  [client authentication](https://nazrulworld.github.io/fhir-resource-access-control-manager/stable/guides/client-authentication.html)
  and [key rotation](https://nazrulworld.github.io/fhir-resource-access-control-manager/stable/guides/keys.html).
- **[Backend services](https://nazrulworld.github.io/fhir-resource-access-control-manager/stable/guides/backend-services.html)**,
  [introspection and revocation](https://nazrulworld.github.io/fhir-resource-access-control-manager/stable/guides/introspection-revocation.html).
- **[Resource-server guard](https://nazrulworld.github.io/fhir-resource-access-control-manager/stable/guides/guard.html)**:
  ASGI middleware enforcing tokens, scopes and patient context, with a conformance kit.
- **[App State](https://nazrulworld.github.io/fhir-resource-access-control-manager/stable/guides/app-state.html)**
  (experimental): a hosted `Basic` endpoint where apps keep their own state.

Start with the
[quickstart](https://nazrulworld.github.io/fhir-resource-access-control-manager/stable/getting-started/quickstart.html),
which runs `examples/smart_server.py` and completes a launch. Every SMART and RFC requirement
fracm implements is traced to its tests in the
[conformance section](https://nazrulworld.github.io/fhir-resource-access-control-manager/stable/conformance/index.html).

## Development

```bash
uv sync --all-groups
uv run ruff check . && uv run ruff format --check .
uv run mypy && uv run pyright
uv run pytest                                  # 100% branch coverage gate (needs Docker for PostgreSQL)
uv run pytest -m "not postgres" --no-cov       # fast loop without Docker
make -C docs html doctest                      # documentation, warnings are errors
make -C docs live                              # documentation preview with live reload
```

See [Contributing](https://nazrulworld.github.io/fhir-resource-access-control-manager/stable/project/contributing.html).
Security issues: see [SECURITY.md](SECURITY.md).

## License

Apache-2.0. See [LICENSE](LICENSE).
