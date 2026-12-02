# Research: SMART Discovery & Client Registry with Dynamic Registration

**Feature**: 002-discovery-client-registry | **Date**: 2026-12-02

Each decision below cites the requirement it resolves. Package versions were checked on PyPI on
2026-12-02. API capabilities were checked by installing the packages into a scratch environment.

## R1. Runtime dependencies (first HTTP/DB feature)

| Package | Version (lower bound) | License | Why |
|---|---|---|---|
| fastapi | ≥0.165 | MIT | Mountable `APIRouter`s, dependency injection (Constitution: stack) |
| pydantic | ≥2.14 | MIT | Configuration models and HTTP request/response schemas (FastAPI requires it) |
| sqlalchemy[asyncio] | ≥2.1 | MIT | Async ORM/Core (Constitution: stack) |
| asyncpg | ≥0.32 | Apache-2.0 | PostgreSQL async driver |
| alembic | ≥1.20 | MIT | Migrations shipped in the package |
| joserfc | ≥1.8 | BSD-3 | JWK/JWKS parsing, software-statement JWT verification. Depends only on `cryptography>=45` |
| cryptography | ≥51 | Apache-2.0/BSD | Argon2id (PHC strings), key size checks; transitively required by joserfc |
| httpx | ≥0.29,<1 | BSD-3 | Async JWKS fetching with a custom transport (R6) |

- **Decision**: Make all of them core dependencies.
- **Rationale**: fracm is a server toolkit, so nearly every user installs them anyway.
  `fracm.scopes` stays import-isolated (the existing FR-024 test of feature 001 continues to
  guard it).
- **Alternative rejected**: a `fracm[server]` extra. It doubles the install and test matrix for
  little benefit.

**Test-only additions**:

| Package | Version | Purpose |
|---|---|---|
| testcontainers[postgres] | ≥4.15 | Integration tests against a real database. Docker 29.x is available locally and on GitHub ubuntu runners |
| respx | ≥0.23 | Mock JWKS hosts |
| asgi-lifespan | ≥2.1 | Drive the app lifespan in end-to-end tests |

The async test runner is anyio's pytest plugin, which ships with anyio, a FastAPI dependency.
pytest-asyncio is not used.

## R2. Configuration model (FR-001…FR-010, FR-033…FR-035)

- **Decision**: Use frozen Pydantic v2 models.
  - `AuthorizationServerSettings` holds the shared values: issuer, endpoint URLs, auth methods,
    signing algorithms, registration settings and cache lifetimes.
  - It has one or more `FhirEndpointSettings` entries, each with `base_url`, an optional
    capability override, `scopes_supported`, `fhir_version` and `extensions`.

  Capabilities are a `Capability` StrEnum for all simple strings in the IG. Values that are full
  URIs are accepted as extension capabilities. A `model_validator` runs every FR-007 consistency
  rule and raises one `ConfigurationError` that lists **all** violations, not just the first.
  Derived fields (FR-008) are computed and are not user-settable:
  - `grant_types_supported`, from `launch-*` and backend services being enabled;
  - `token_endpoint_auth_methods_supported`, from the `client-*` capabilities;
  - `code_challenge_methods_supported`, fixed at `["S256"]`.

  Integrators may *add* extra grant types and auth methods. A contradiction is reported as an
  error.
- **Rationale**: Pydantic is already a FastAPI dependency, and it gives typed, documented,
  serialisable settings. Validation at construction time means the server fails at startup,
  which FR-007 requires.
- **Alternative rejected**: `pydantic-settings` as a hard dependency. Integrators can still load
  these models from environment variables themselves.

## R3. Discovery document generation & serving (FR-001…FR-010)

- **Decision**: `build_smart_configuration(settings, endpoint) -> dict[str, JsonValue]` is a pure
  function. `discovery_router(settings)` returns an `APIRouter` with one
  `GET {base_path}/.well-known/smart-configuration` route per endpoint. The routes are generated
  from each `base_url` path, so `https://ehr/apis/fhir` gets `/apis/fhir/.well-known/...`.
  Integrators who mount under a prefix pass `path_prefix`.

  Responses:
  - are pre-serialised once at startup into immutable bytes, so serving involves no
    per-request work (SC-006);
  - use content type `application/json` and ignore `Accept`;
  - carry `Cache-Control: public, max-age=<discovery_max_age>` (default 3600) and a strong
    `ETag`, and answer `If-None-Match` with 304;
  - carry `Access-Control-Allow-Origin: *` directly, so the CORS behaviour of FR-009 works
    without app-wide middleware;
  - support `OPTIONS` preflight with `Access-Control-Allow-Methods: GET` and
    `Access-Control-Allow-Headers: Accept, If-None-Match`.
- **Null handling**: Fields are omitted, never written as `null`, using
  `exclude_none` semantics (FR-004).

## R4. Persistence (FR-011, FR-017, FR-026, FR-032)

- **Decision**: Use repository Protocols in `fracm.clients.ports`: `ClientRepository`,
  `InitialAccessTokenRepository` and `RegistrationTokenRepository`. There are two
  implementations:
  - `fracm.db` provides SQLAlchemy 2.1 async implementations on PostgreSQL, plus the shipped
    Alembic migrations.
  - `fracm.clients.memory` provides an in-memory implementation for unit tests and demos.

  A shared **contract test suite** runs against both, so behaviour cannot drift.
- **Unit of work**: Each service call runs in one `AsyncSession` transaction supplied by a
  `SessionProvider` (an async context manager factory). Integrators can pass their own
  `async_sessionmaker`.
- **Optimistic concurrency (FR-017)**: The SQLAlchemy mapper uses `version_id_col`. Updates
  carry the expected version (HTTP: `If-Match: "<version>"` on admin PATCH/PUT; RFC 7592 PUT
  uses the version read in the same request). `StaleDataError` maps to `ClientConflictError` and
  HTTP 409/412.
- **Table naming**: Tables use the `fracm_` prefix and a constraint naming convention, so
  Alembic autogenerate is stable. Migrations live in `fracm/db/migrations/` and run through
  `fracm.db.migrate.upgrade(url)` or the integrator's own Alembic env via `script_location`.
- **Arrays and JSON**: Use PostgreSQL `ARRAY(Text)` for redirect URIs, grant types and audiences,
  and `JSONB` for inline JWKS and display metadata. Both are PostgreSQL-only, which the
  constitution allows.

## R5. Secrets and tokens at rest (FR-013, FR-014, FR-024a, FR-026, SC-008)

- **Client secrets**:
  - Generated with `secrets.token_urlsafe(32)`, which gives 256 bits of entropy.
  - Stored as **Argon2id** PHC strings via `cryptography`'s `Argon2id.derive_phc_encoded` and
    `verify_phc_encoded` (available in cryptography 51; verified).
  - Default parameters follow OWASP 2025: `m=19456 KiB, t=2, p=1`, which takes about 20 ms on
    an M-series laptop.
  - On successful verification, if the stored PHC parameters differ from the current ones, the
    secret is rehashed and saved (FR-014 upgradeability).
  - A rotation grace period keeps `previous_secret_verifier` with `previous_secret_valid_until`.
  - Argon2 runs in a worker thread (`anyio.to_thread.run_sync`) so it does not block the event
    loop.
- **Initial access tokens and registration access tokens**:
  - Generated with `secrets.token_urlsafe(32)` and stored as **SHA-256** digests.
  - Looked up by digest and compared with `hmac.compare_digest`.
  - Rationale: these are 256-bit random values, never user-chosen, so a slow hash adds no
    security, while a deterministic digest is needed for an indexed lookup. This is consistent
    with OAuth token storage guidance. The spec's "non-reversible verifier" is satisfied.
- **Client IDs**: `secrets.token_urlsafe(16)` (128 bits). An integrator-supplied ID is allowed
  administratively and validated against `[A-Za-z0-9._~-]{1,255}`.
- **No secrets in logs or events**: Secrets are typed as a `Secret` wrapper whose
  `__repr__`/`__str__` returns `'**********'`. Events carry only IDs and changed field names.

## R6. JWK Set validation, fetching and caching (FR-012 edge cases, FR-028…FR-030)

- **JWK validation**: Use `joserfc.jwk.KeySet.import_key_set` / `import_key`, then check:
  - `kty ∈ {RSA, EC}`; `oct` and `OKP` are rejected for SMART registration;
  - a unique `kid` is present;
  - no private members;
  - RSA modulus ≥ 2048 bits;
  - EC `crv ∈ {P-256, P-384, P-521}`, with ES384 requiring P-384;
  - at least one key usable with an allowed algorithm (RS384/ES384 by default; the list is
    configurable).
- **SSRF-safe fetching**:
  - A custom `httpcore` network backend wraps the default backend.
  - On `connect_tcp(host, port)` it resolves the host with `anyio.getaddrinfo`, rejects any
    address that is not `ipaddress.ip_address(x).is_global`, and connects to the validated IP.
  - TLS SNI and certificate verification still use the original hostname, because httpcore
    passes the origin host as `server_hostname`. This prevents DNS-rebinding between the check
    and the connection.
  - Other constraints: `https` only, `follow_redirects=False`, timeout 5 s, maximum response
    64 KB (read with streaming and aborted when exceeded), and `Content-Type` must be JSON.
  - A development opt-out allows private addresses and `http` loopback, and is logged loudly at
    startup.
- **Caching**:
  - Parse `Cache-Control`. `no-store` and `no-cache` mean "do not reuse" (lifetime 0).
    Otherwise use `max-age`, falling back to `Expires` and then to the default of 300 s, capped
    at 3600 s (FR-029).
  - When a `kid` is missing, refetch at most once every 60 s per URL (FR-030).
  - Concurrent fetches for the same URL share one in-flight request (single-flight).
  - The cache sits behind a `KeySetCache` Protocol with an in-process default. Multi-worker
    deployments may plug in a shared cache.
- **`jku` comparison**: Exact string equality with the registered `jwks_uri`, with no
  normalisation. This is the safest reading of the IG (feature-001 research noted that the IG
  leaves the comparison unspecified).

## R7. Dynamic registration access models (FR-021…FR-027, clarification Q1)

- **Pipeline** for `POST /register`:
  1. Parse JSON into an RFC 7591 metadata model. Unknown fields are kept in `extra` and echoed
     back.
  2. Authenticate the attempt, in order:
     - (a) A bearer initial access token: look it up by digest, check expiry and uses, then
       consume one use atomically with `UPDATE ... SET uses = uses + 1 WHERE uses < max_uses`.
     - (b) If no token is presented and open registration is enabled, use the "open" profile.
     - (c) Otherwise return 401 `invalid_token` with `WWW-Authenticate: Bearer`.
  3. If `software_statement` is present, verify it with joserfc against the trusted issuer
     matched by `iss`:
     - The allowed algorithms are those the issuer configuration lists.
     - `exp` and `iat` are checked with 60 s skew.
     - Statement claims override the plain metadata (RFC 7591 §2.3).
     - An unknown issuer gives `unapproved_software_statement`; a bad signature or claims give
       `invalid_software_statement`.
     - When a statement authorizes the attempt, the issuer's profile applies. If an initial
       access token is also present, the stricter of the two profiles applies.
  4. Apply the **policy profile**: allowed client types, grant types, scope ceiling (narrowing
     via feature 001 `negotiate`), audience ceiling, required metadata, and defaults.
  5. Validate with the same validator as the admin API (FR-012).
  6. Persist the client and issue the registration access token, in one transaction.
  7. Respond 201 with `Cache-Control: no-store` and `Pragma: no-cache`.
- **Open-registration default profile**: client types `public` only; grant types
  `authorization_code` and `refresh_token`; scope ceiling `launch launch/patient openid fhirUser
  offline_access online_access patient/*.rs`.
- **Initial access token issuance** is an administrative operation. The token value is returned
  once.

## R8. Administrative authorization (FR-016)

- **Decision**: `admin_router(service, *, authorize: AdminAuthorizer)` takes `authorize` as a
  required argument with no default. Its type is
  `Callable[[Request], Awaitable[AdminPrincipal]]`. It raises or returns 401/403, and it is
  installed as a router-level dependency. It is impossible to mount the admin router without
  one (a type error, and a runtime `TypeError`).
- **Audit**: The principal is passed to lifecycle events as `actor`.

## R9. Lifecycle events (FR-020)

- **Decision**: `ClientEventListener` is a Protocol with `async def on_event(event:
  ClientEvent)`. `ClientEvent` is a frozen dataclass with `type`, `client_id`, `actor`,
  `changed_fields` and `occurred_at`.
- **Dispatch**: Events are dispatched **after** the transaction commits. Listener exceptions are
  caught and reported to an `on_listener_error` hook, so a listener cannot roll back committed
  data.
- **Alternative rejected**: a transactional outbox. It is overkill for in-process listeners.
  Integrators needing durability can write an outbox listener themselves.

## R10. HTTP error model

- **Admin API**: RFC 9457 `application/problem+json` with a `type` URI per `ClientValidationCode`
  (stable StrEnum). The status codes are:
  - 400 for validation errors;
  - 404 for a missing client;
  - 409 or 412 for a conflict;
  - 401 or 403 from the authorizer.
- **Registration and management API**: RFC 7591/7592 JSON errors (`error`,
  `error_description`), with 401 plus `WWW-Authenticate: Bearer error="invalid_token"` for bad
  tokens.
- **Rationale**: The admin endpoints are fracm-specific, so problem+json is the modern default.
  The registration endpoints must speak OAuth for SC-004.

## R11. Testing strategy

| Layer | Tools | Scope |
|---|---|---|
| Unit | pytest + anyio | Config validation, discovery builder, metadata validation, JWK validation, cache-header parsing, policy narrowing, secret hashing |
| Contract | Same suite parametrised over the in-memory repository and PostgreSQL (testcontainers, session-scoped container, per-test transaction rollback) | Repositories |
| HTTP end-to-end | `httpx.AsyncClient(transport=ASGITransport(app))` + respx for JWKS hosts | Discovery, admin, register, RFC 7592 |
| Conformance | `@pytest.mark.smart("SMART-CONF-NN")` for conformance-page statements, `SMART-ASYM-NN` for registration statements on the asymmetric page, `RFC7591-NN` for key RFC requirements | Traceability catalogue |
| Property | hypothesis | Redirect-URI validator, cache-header parser |
| Performance | pytest-benchmark: discovery serving, and in-process ASGI throughput at 200 concurrent requests (SC-006) | |

- **Coverage gate**: Stays at 100% and includes `fracm.db`, so the PostgreSQL contract tests are
  part of the gate. They carry the `postgres` marker and need Docker. Both CI and the local
  machine have it (Docker 29.9).
- **Without Docker**: Those tests skip with a clear reason, and coverage therefore drops below
  100%. The quickstart documents `uv run pytest -m "not postgres" --no-cov` as the quick local
  loop. The full gate (`uv run pytest`) is the merge requirement.

## R12. Package layout

| Subpackage | Responsibility | May import |
|---|---|---|
| `fracm.config` | Settings models, `Capability`, validation, `ConfigurationError` | scopes, fhir |
| `fracm.discovery` | Document builder + router | config |
| `fracm.jose` | JWK/JWKS validation, SSRF-safe fetcher, cache, `ClientKeyResolver`, software-statement verifier | — (httpx, joserfc) |
| `fracm.clients` | Domain model, metadata validation, secrets, ports (Protocols), in-memory repos, `ClientService`, events | scopes, config, jose |
| `fracm.registration` | RFC 7591/7592 service, policy profiles, initial access tokens, router | clients, jose, scopes |
| `fracm.admin` | Admin router + schemas | clients, registration |
| `fracm.db` | SQLAlchemy tables, repositories, session provider, Alembic migrations | clients (ports) |
| `fracm.web` | Shared HTTP helpers: OAuth error responses, problem+json, `no-store` headers | — |

- **Layering rule**: Enforced by an import-linter-style test that parses imports with `ast`.
  `clients` must not import `fastapi` or `sqlalchemy`. Only `discovery`, `admin`, `registration`
  (router modules), `web` and `db` touch those frameworks.
