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
> - `fracm.server`, `fracm.authz`, `fracm.tokens` and `fracm.keys`: the authorization server
>   (authorization code flow, EHR and standalone launch, OIDC, default UI).
> - Backend services, token introspection (`fracm.introspection`) and revocation
>   (`fracm.revocation`).
>
> - `fracm.guard`: the resource-server guard (token, scope, patient-context and granular
>   enforcement for FHIR servers) and its conformance kit.
>
> - `fracm.appstate` (**experimental**): SMART App State, a hosted `Basic` endpoint where apps
>   keep small pieces of their own state.
>
> User-access brands are planned.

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

## Authorization server

`fracm.server.smart_server` wires discovery, `/jwks`, `/authorize` with its default UI, and
`/token` in one call. You supply the user-facing parts as small Protocols; fracm owns the
protocol, sessions, consent memory, codes, tokens and keys.

```python
from fastapi import FastAPI

from fracm.config import KeySettings
from fracm.db import create_engine, session_provider
from fracm.keys import DatabaseKeyProvider
from fracm.server import smart_server

sessions = session_provider(create_engine("postgresql+asyncpg://user:password@db/app"))
server = smart_server(
    settings=settings,  # with issuer, jwks_uri, authorization_endpoint and keys=KeySettings(...)
    sessions=sessions,
    keys=DatabaseKeyProvider(settings=settings.keys, sessions=sessions),
    authenticator=MyAuthenticator(),  # fracm.authz.UserAuthenticator
    directory=MyDirectory(),  # fracm.authz.UserDirectory
)
app = FastAPI(lifespan=server.lifespan)  # loads the UI, ensures keys, rotates them periodically
for router in server.routers:
    app.include_router(router)
```

- **Flows**: standalone and EHR launch, PKCE S256 only, `aud`/`resource` checks, RFC 9207 `iss`
  on every redirect, OIDC `nonce`, `prompt` (`none`, `login`, `consent`, `select_account`),
  `max_age` and `login_hint`. Untrusted errors are shown on a page and never redirected.
- **Hooks** (`fracm.authz`): `UserAuthenticator` (sign-in form and credential check),
  `UserDirectory` (`fhirUser`, patient picker, encounters), and optional `ConsentPolicy`,
  `ScopePolicy` and `LaunchAuthorizer`. `DevUserAuthenticator` is for development only and
  refuses to start unless explicitly allowed on a loopback issuer.
- **EHR launch**: `server.authz.launches.create(client_id, LaunchContext(...), user_id=...)` in
  process, or `POST /launches` (pass `launch_api_authorizer`). A launch value is single-use,
  expires after 5 minutes, and never authenticates anyone.
- **Tokens**: RS256 JWT access tokens (RFC 9068) backed by revocable records, ID tokens with
  `fhirUser`, and refresh tokens (`offline_access` / `online_access`) with rotation and family
  revocation on reuse. A replayed code revokes everything issued from it.
- **Client authentication**: `none`, `client_secret_basic`, `client_secret_post` and
  `private_key_jwt` (RS384/ES384, inline JWKS or `jwks_uri`, `jti` replay protection).
- **Keys**: `DatabaseKeyProvider` generates RSA-3072 keys, encrypts them with AES-256-GCM under
  your master key, pre-publishes the next key, rotates, and refuses to start if a key cannot be
  decrypted. `StaticKeyProvider` signs with a key you manage.
- **Multi-instance safe**: all state lives in the shared database and every single-use
  operation is an atomic conditional update.

### Customising the UI

The default pages (sign-in, patient picker, consent, errors) use no JavaScript, are WCAG 2.1 AA
(audited with axe-core in CI), send a strict CSP, and are CSRF-protected.

- `UiSettings.theme` sets `--fracm-*` CSS variables, `logo_url` and `product_name` brand the
  pages, and `extra_stylesheet` adds your stylesheet.
- `UiSettings.template_dirs` are searched before the built-in templates, so any page or the base
  layout can be replaced.
- Translations are gettext catalogues under `fracm/ui/locales`. Add a locale to
  `UiSettings.locales`; the user's language comes from `ui_locales`, then `Accept-Language`.
  `python tools/i18n.py` regenerates the catalogues, and the `x_test` pseudo-locale reveals any
  untranslated text.
- Clients marked `fracm_pre_authorized` by an administrator skip the consent page.

See `examples/smart_server.py` for a runnable demo server.

### Backend services, introspection and revocation

Enable them in the settings and `smart_server` wires them:

```python
settings = AuthorizationServerSettings(
    ...,
    backend_services_enabled=True,  # grant_type=client_credentials at /token
    introspection_endpoint="https://auth.example.org/introspect",  # RFC 7662
    revocation_endpoint="https://auth.example.org/revoke",  # RFC 7009
)
server = smart_server(settings=settings, ...)
app.include_router(
    admin_router(
        server.clients,
        None,
        authorize=my_admin_authorizer,
        resource_servers=server.resource_servers,  # register FHIR servers that introspect
        grants=server.grants,  # list and bulk-revoke grants
    ),
    prefix="/admin",
)
```

- **Backend services** (`backend-services.html`) authenticate only with `private_key_jwt`
  assertions and receive `system/` tokens of at most 300 seconds
  (`TokenSettings.backend_access_token_lifetime`), with no refresh or ID token. A client allowed
  several FHIR servers names one with `resource` (RFC 8707) or `aud`.
- **Introspection** is for registered **resource servers** only. `POST /admin/resource-servers`
  returns a credential once; the FHIR server sends it as `Authorization: Bearer <credential>`
  or HTTP Basic with its id. Each resource server learns about tokens for its own FHIR base URLs
  only; every other answer is exactly `{"active":false}`. Credentials rotate with a grace period.
- **Revocation**: clients revoke their own tokens with the same authentication as `/token`.
  Revoking a refresh token ends the whole grant. Responses never reveal whether a token existed.
  Administrators can revoke all grants of a user or a client, or one grant, with
  `POST /admin/grants/revoke`; this also forgets the remembered consent.
- **Individual mounting**: `introspection_router` and `revocation_router` can be mounted on
  their own. Discovery advertises `introspection_endpoint` and `revocation_endpoint` whenever
  they are configured, so set them only for endpoints you mount.

## Protecting a FHIR server (resource-server guard)

`fracm.guard` enforces SMART tokens and scopes in front of your own FHIR application. It is raw
ASGI middleware, so it works with FastAPI, Starlette or any ASGI server, and it covers whole FHIR
base paths, so no route can be forgotten.

```python
from fracm.guard import EnforcementCapabilities, GuardMiddleware

guard = server.guard()  # in-process validation against the authorization server's records
app.add_middleware(
    GuardMiddleware,
    guard=guard,
    capabilities=EnforcementCapabilities(patient_membership=True, search_constraints=True),
)
```

- **Tokens**: `Authorization: Bearer` only by default. Validation is in process (immediate
  revocation), by RFC 7662 introspection (no caching by default, at most 60 s opt-in) or by
  local JWT signature checks (revocation seen only at expiry). Every failure answers 401 with
  the RFC 6750 challenge; an unreachable authorization server answers 503 (fail closed).
- **Scopes**: each FHIR interaction is decided from the granted v1/v2 scopes; refusals are 403
  `insufficient_scope` naming a scope that would allow the request. Operations, batches,
  transactions and requests allowed only by `user/` scopes need an integrator policy and are
  refused without one.
- **Patient context**: `patient/` searches are narrowed to the launch patient; other patients
  named in the URL, the search or a write body are refused. Shared types (`Medication`,
  `Practitioner`) are readable only when the scope names them explicitly.
- **Granular scopes**: `patient/Observation.rs?category=laboratory` narrows searches to the
  granted values.
- **Required constraints**: what needs stored data (does this Observation belong to the
  patient? is it in the granted category?) is handed to your FHIR server in
  `access_context(scope).required`. Apply each one in your data access and call
  `context.acknowledge(constraint)`; a forgotten constraint turns the response into a 500
  before any byte leaves, and a server that did not declare a kind of constraint never
  receives a request that needs it.
- **Conformance kit**: `fracm.guard.testing` ships a reference FHIR server and
  `run_conformance(app, seeder=..., tokens=..., base_url=...)`: implement a seeder for your
  store and a token source, and the kit reports every scenario where data of another patient
  or category leaked.

## App State (experimental)

SMART App Launch marks "Persisting App State" as experimental, and so does fracm: the API may
change in minor releases. Apps store small pieces of state (preferences, encrypted keys,
configuration) as FHIR `Basic` records, each tagged with a code the app chooses
(`system|code`) and optionally tied to one subject (a patient or the app's user).

```python
from fracm.config import AppStateSettings
from fracm.db import SqlAppStateStore

settings = AuthorizationServerSettings(
    ...,
    app_state=AppStateSettings(enabled=True, url="https://ehr.example.org/appstate"),
)
server = smart_server(..., app_state_store=SqlAppStateStore(engine))
# daily, for example from a scheduler:
await server.app_state.cleanup()
```

- **Endpoint**: `POST /Basic`, `GET /Basic?code=&subject=` (or `subject:missing=true` for
  global state), `PUT /Basic/{id}` and `DELETE /Basic/{id}` with `If-Match`. Reads by id and
  history are not offered (405), so ids cannot be probed. By default it lives at its own address
  and is advertised as an `associated_endpoints` entry with `smart-app-state`; apps use the token
  they hold for the FHIR server.
- **Who may reach what**: three checks must agree. The subject must be the patient in context,
  the token's `fhirUser`, or absent (global). The app must be **trusted** with the code: set
  `fracm_app_state_trust` on the client through the admin API, or rely on the default, which is
  every code whose `system` has the app's single verified origin (its redirect URIs, or its
  `jwks_uri` for backend services), for patient and user state only, never global. And the
  token's `Basic` scopes must allow the interaction (`patient/Basic.cruds`, or narrowed such as
  `patient/Basic.s?code=https://app.example.org/state|keys`). Refusals never reveal whether
  state exists: a fixed 403, or 412 for ids the app may not reach.
- **Limits**: 256 KB per body, 100 records per app and subject, text extensions only, the five
  subject types of the specification; all configurable in `AppStateSettings`.
- **Retention**: when no registered app is trusted with a code any more, its records are kept
  for 30 days (`retention_grace`) and then removed by `cleanup()`. The period starts at the
  first cleanup run that sees the code orphaned, so run it at least daily.
- **Your own store**: implement `fracm.appstate.AppStateStore` (exact matching and atomic
  compare-and-set on the version) to keep records in your FHIR database; fracm still enforces
  every rule.
- **Under the FHIR base**: set `url=None` to serve `{fhir-base}/Basic` instead. If that base is
  guarded, add `excluded_paths=("Basic",)` to its `GuardEndpoint` so the guard passes those
  requests to App State, and mount the App State router before your FHIR application.
- **CORS**: browser apps calling App State from another origin need your CORS middleware on the
  App State path.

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
