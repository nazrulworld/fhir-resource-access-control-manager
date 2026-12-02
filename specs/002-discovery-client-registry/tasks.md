---

description: "Task list for 002-discovery-client-registry"
---

# Tasks: SMART Discovery & Client Registry with Dynamic Registration

**Input**: Design documents from `specs/002-discovery-client-registry/`

**Prerequisites**: plan.md, spec.md, research.md, data-model.md, contracts/ (http-api.md,
python-api.md, client-metadata.md), quickstart.md

**Tests**: These are REQUIRED. Constitution III (test-first, 100% branch coverage including
`fracm.db`) and FR-031 (traceability) both demand them. In each story phase, write the test tasks
first. They MUST fail before the implementation tasks are done.

**Organization**: Tasks are grouped by user story:
- US1: Discovery (P1)
- US2: Admin client registry (P2)
- US3: Dynamic registration (P3)
- US4: Key resolution (P4)

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependency on incomplete tasks)
- **[Story]**: The user story the task belongs to (US1–US4)
- Paths are relative to the repository root (single project, `src/` layout)

## Conventions for every task

- Follow the Python contracts in `contracts/python-api.md` and the HTTP contracts in
  `contracts/http-api.md` exactly. Names, status codes and headers are part of the public
  contract.
- Code must pass mypy and pyright in strict mode. Public signatures must not use `Any`; use
  `pydantic.JsonValue` for JSON. Every public object needs a Google-style docstring that cites
  the IG section or RFC it implements.
- Use `async def` for every I/O path. Argon2 work goes through `anyio.to_thread.run_sync`.
- Do not import `fastapi` or `sqlalchemy` from `fracm.config`, `fracm.clients`, `fracm.jose`,
  `fracm.registration.service`, `.policy` or `.metadata`. The layering test T009 enforces this.
- Tie conformance tests to statements with `@pytest.mark.smart("<ID>")`.
- Never put a secret value in a log line, exception message, `repr`, event or stored row (SC-008).

---

## Phase 1: Setup (Shared Infrastructure)

**Purpose**: Add dependencies, tooling and CI so that this feature's quality gates can run.

- [X] T001 Add the runtime dependencies to `[project].dependencies` in `pyproject.toml`:
  `fastapi>=0.165`, `pydantic>=2.14`, `sqlalchemy[asyncio]>=2.1`, `asyncpg>=0.32`,
  `alembic>=1.20`, `joserfc>=1.8`, `cryptography>=51`, `httpx>=0.29,<1`.
  - Add `testcontainers[postgres]>=4.15`, `respx>=0.23`, `asgi-lifespan>=2.1` and
    `jsonschema>=4.23` (MIT, used by the SC-002 schema check) to the `test`
    group.
  - Add `uvicorn>=0.30` to the `dev` group.
  - Add `"postgres: needs Docker/PostgreSQL (testcontainers)"` to the pytest markers.
  - Make sure the sdist excludes `examples/`.
  - Run `uv lock`.
- [X] T002 [P] Set up anyio-based async tests in `tests/conftest.py`:
  - Add an `anyio_backend` fixture that returns `"asyncio"`.
  - Keep the existing Hypothesis profiles.
  - Add `pytest.ini_options` `filterwarnings = ["error"]` in `pyproject.toml`, with explicit
    ignores only for known third-party deprecations. Document each ignore.
- [X] T003 [P] Create `tests/support/postgres.py` with fixtures:
  - A session-scoped `postgres_url` fixture. It starts `PostgresContainer("postgres:17")` and
    returns a `postgresql+asyncpg://` URL. When Docker is not reachable it calls
    `pytest.skip("Docker not available")`.
  - An `engine` fixture that runs the shipped migrations once per session via
    `fracm.db.upgrade`.
  - A function-scoped `sessions` fixture. It provides a `SessionProvider` bound to one outer
    connection, using a SAVEPOINT that is rolled back after each test.
  - Register the module in `tests/conftest.py` with `pytest_plugins`.
- [X] T004 [P] Update `.github/workflows/ci.yml`:
  - The test job keeps the Docker-enabled ubuntu runner, so testcontainers works.
  - Add a separate `migrations` job with `services: postgres: image: postgres:17`, using
    `POSTGRES_PASSWORD: fracm`, port 5432 and a health check `pg_isready`. Set
    `FRACM_DATABASE_URL=postgresql+asyncpg://postgres:fracm@localhost:5432/postgres`, then run
    `uv run python -m fracm.db upgrade` and `uv run python -m fracm.db check` (`alembic check`;
    it fails on drift). The CLI does not depend on testcontainers.
  - Keep the traceability step.
- [X] T005 [P] Generalise `tools/traceability.py`:
  - Load **every** `tests/conformance/*.toml` catalogue. Each catalogue gets a new top-level key
    `feature = "001-smart-scope-parser"` or `"002-discovery-client-registry"`.
  - Write `specs/<feature>/traceability.md` for each feature.
  - With `--check`, fail on any unlinked statement or unknown id across all catalogues.
  - Add `feature = "001-smart-scope-parser"` to the existing `tests/conformance/statements.toml`
    and rename that file to `tests/conformance/scopes.toml`.
- [X] T006 Create `src/fracm/errors.py` with the docstring'd `class FracmError(Exception)`, the
  base of every fracm exception. Re-base `ScopeError` in `src/fracm/scopes/errors.py` to
  `class ScopeError(FracmError, ValueError)`. Add `tests/unit/test_errors_base.py`, which asserts
  that `issubclass(ScopeError, FracmError)` and `issubclass(ScopeError, ValueError)` both hold.

**Checkpoint**: `uv sync --all-groups && uv run pytest` passes (feature 001 suite plus the new
fixtures), and all static checks are clean.

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: Shared building blocks that every user story needs: configuration, JWK validation,
HTTP response helpers and the architecture guard.

**⚠️ CRITICAL**: No user-story work can begin until this phase is complete.

### Tests (write first)

- [X] T007 [P] Write `tests/unit/config/test_capabilities.py`:
  - Every `Capability` value equals the simple string from data-model.md §1. Pin all 20 values, using the data-model list as the source of truth.
  - `parse_capability("https://example.org/cap")` returns the URI unchanged.
  - `parse_capability("my-cap")` raises, because only full URIs are allowed for non-SMART
    capabilities.
- [X] T008 [P] Write `tests/unit/config/test_settings.py`. Each case below must raise
  `ConfigurationError`, and every case assertion must check that `exc.problems` lists **all**
  problems in a combined invalid configuration:
  - `launch-ehr` without `authorization_endpoint`;
  - `sso-openid-connect` without `issuer` or without `jwks_uri`;
  - `client-confidential-asymmetric` with a signing-algorithm list that contains neither RS384
    nor ES384;
  - `backend_services_enabled` without any endpoint having `client-confidential-asymmetric`;
  - duplicate `base_url` after normalisation (`https://EHR.example.org/fhir/` vs
    `https://ehr.example.org/fhir`);
  - an invalid scope in `scopes_supported`;
  - a non-URI unknown capability;
  - a non-https endpoint URL;
  - `registration.enabled` without `registration_endpoint`;
  - an extension key that collides with a standard field;
  - `extra_grant_types` or `extra_auth_methods` that contradict the enabled capabilities.

  Also test the derived fields:
  - `grant_types_supported` is sorted and follows the data-model.md §1 rule: `authorization_code`
    iff `launch-ehr` or `launch-standalone`; `refresh_token` iff `permission-offline` or
    `permission-online`; `client_credentials` iff backend services are enabled; plus
    `extra_grant_types`. There is one case per rule and one combined case;
  - `token_endpoint_auth_methods_supported` follows the mapping (`client-public` → `none`,
    symmetric → `client_secret_basic`, asymmetric → `private_key_jwt`) plus extras;
  - `code_challenge_methods_supported == ("S256",)`, which cannot be overridden;
  - an endpoint-level capability override replaces the deployment default.
- [X] T009 [P] Write `tests/architecture/test_layering.py`. Parse every module under `src/fracm`
  with `ast` and assert the import rules from research R12:
  - `fracm.scopes`, `fracm.fhir`, `fracm.config`, `fracm.clients` and `fracm.jose` never import
    `fastapi`, `starlette` or `sqlalchemy`;
  - only `fracm.db` imports `sqlalchemy` or `alembic`;
  - `fracm.registration` imports `fastapi` only in `router.py`;
  - `fracm.scopes` imports nothing from other fracm subpackages except `fracm.fhir` and
    `fracm.errors`.
- [X] T010 [P] Write `tests/unit/jose/test_jwks_validation.py` for `validate_public_jwks`. Build
  the keys with `joserfc.jwk.RSAKey.generate_key` and `ECKey.generate_key`.
  - It accepts RSA 2048 and P-384 public keys.
  - It rejects each of these with the matching `ClientValidationCode`-compatible code:
    - private members `d`, `p`, `q`, `dp`, `dq`, `qi`, and an `oct` key with `k`
      (`private-key-material`);
    - `kty` `oct` or `OKP` (`unsupported-key-type`);
    - RSA 1024 (`weak-key`);
    - a missing `kid` (`missing-kid`);
    - duplicate `kid` (`duplicate-kid`);
    - a non-JSON or `keys` missing (`invalid-jwks`);
    - only P-256 keys while the allowed algorithms are RS384 and ES384 (`no-usable-key`).

  Also test `check_jwks_uri`:
  - `http://` gives `unsafe-jwks-uri`;
  - an IP-literal private or loopback host (`https://10.0.0.1/`, `https://[::1]/`) gives
    `unsafe-jwks-uri`;
  - `https://keys.example.org/jwks.json` is accepted;
  - with `allow_private_networks=True`, loopback is accepted.
- [X] T011 [P] Write `tests/unit/web/test_responses.py`:
  - `problem_response(status, code, detail, issues)` sets `application/problem+json` with
    `type="urn:fracm:problem:<code>"`.
  - `oauth_error_response(status, error, description, *, www_authenticate=None)` emits RFC 6749
    and RFC 7591 JSON and, when asked, a `WWW-Authenticate: Bearer error="..."` header.
  - `no_store_headers()` returns `Cache-Control: no-store` and `Pragma: no-cache`.

### Implementation

- [X] T012 [P] Implement `src/fracm/config/capabilities.py`:
  - `class Capability(StrEnum)` with the 20 simple strings from data-model.md §1.
  - `parse_capability(value: str) -> Capability | str`. It returns the URI string for an
    absolute URI and raises `ValueError` for any other unknown value.
  - `CLIENT_CAPABILITIES`, `LAUNCH_CAPABILITIES` and `EXPERIMENTAL_CAPABILITIES` as frozensets,
    with a docstring per member.
- [X] T013 [P] Implement `src/fracm/config/errors.py`:
  `class ConfigurationError(FracmError, ValueError)` with `problems: tuple[str, ...]`. Its
  message joins the problems.
- [X] T014 Implement `src/fracm/config/settings.py` with frozen Pydantic v2 models
  (`model_config = ConfigDict(frozen=True, extra="forbid")`), exactly the fields and defaults in
  data-model.md §1:
  - `FhirEndpointSettings`:
    - `base_url` is normalised: scheme and host lowercase, no trailing slash, no query or
      fragment.
    - `scopes_supported` is parsed with `fracm.scopes.parse_scopes` and stored as `ScopeSet`.
      Parse errors are configuration problems.
  - `AuthorizationServerSettings`:
    - One `@model_validator(mode="after")` collects all problems (the T008 list) and raises one
      `ConfigurationError`.
    - Derived read-only methods `grant_types_supported(endpoint)` (rule in data-model.md §1,
      including `refresh_token` iff `permission-offline` or `permission-online`),
      `token_endpoint_auth_methods_supported(endpoint)` and
      `code_challenge_methods_supported`, plus `endpoint_for(base_url)`.
  - `RegistrationSettings`.
  - `PolicyProfile`, including the built-in `OPEN_PROFILE`: client types `{public}`; grant types
    `{authorization_code, refresh_token}`; scope ceiling `launch launch/patient openid fhirUser
    offline_access online_access patient/*.rs`.
  - `TrustedIssuer`: `iss`, exactly one of `jwks` or `jwks_uri`, `algorithms` (default
    `("RS384", "ES384")`), and `profile`.
  - `JwksFetchSettings`, with defaults `default_ttl=300`, `max_ttl=3600`,
    `min_refetch_interval=60`, `timeout=5.0`, `max_bytes=65536` and
    `allow_private_networks=False`.

  Make T008 pass.
- [X] T015 Create `src/fracm/config/__init__.py` exporting the names listed in
  `contracts/python-api.md` under `fracm.config`. Make T007 pass.
- [X] T016 [P] Implement `src/fracm/jose/jwks.py`. The code values are listed in data-model.md
  §2.
  - `validate_public_jwks(jwks, *, allowed_algs) -> KeySet` uses joserfc `KeySet.import_key_set`
    and applies the R6 rules. It raises `JwksValidationError(code, message)`.
  - `check_jwks_uri(url, *, allow_private_networks=False)` performs the static checks (https;
    no IP literal that is non-global unless allowed). It raises `JwksValidationError` with
    `unsafe-jwks-uri`.
  - Create `src/fracm/jose/__init__.py` exporting them.

  Make T010 pass.
- [X] T017 [P] Implement `src/fracm/web/responses.py` and `src/fracm/web/__init__.py`:
  `problem_response`, `oauth_error_response` and `no_store_headers`, built on
  `starlette.responses.JSONResponse`. Make T011 pass.
- [X] T018 Make T009 pass. Fix any layering violation and add `tests/architecture/__init__.py`.

**Checkpoint**: Configuration, JWK validation and web helpers are complete at 100% coverage, and
the layering test is green.

---

## Phase 3: User Story 1 - Publish a conformant SMART discovery document (Priority: P1) 🎯 MVP

**Goal**: Serve a correct, cacheable, CORS-enabled `{fhir-base}/.well-known/smart-configuration`
for every configured endpoint (FR-001…FR-010, FR-033, FR-035).

**Independent Test**: Run `uv run pytest tests/unit/discovery tests/http/test_discovery_api.py
tests/conformance/test_discovery_conformance.py`. Every conformance SHALL passes for the five
capability-set fixtures, and config errors fail at startup.

### Tests for User Story 1 (write first, must fail)

- [X] T019 [P] [US1] Create `tests/conformance/discovery.toml` with
  `feature = "002-discovery-client-registry"` and statements `SMART-CONF-01…`. It must cover
  every SHALL/SHOULD on conformance.html about the document:
  - served at `base + /.well-known/smart-configuration`, including bases with paths;
  - JSON and `application/json` regardless of `Accept`;
  - absolute URLs;
  - required fields;
  - conditional `issuer`, `jwks_uri` and `authorization_endpoint`;
  - S256 required and plain forbidden;
  - `scopes_supported` is supported by the server;
  - simple capability strings are reserved, others are full URIs;
  - `token_endpoint_auth_signing_alg_values_supported` with `private_key_jwt`;
  - the deprecated `smart_app_state_endpoint` is not emitted;
  - `associated_endpoints` shape;
  - the user-access-brand fields.
- [X] T020 [P] [US1] Create `tests/support/settings_factory.py` with fixtures for the five IG
  capability sets:
  1. patient standalone;
  2. patient EHR launch;
  3. clinician standalone;
  4. clinician EHR launch;
  5. backend services.

  Also add a two-endpoint (R4 + R5) deployment and a full-featured deployment that matches the
  example in `contracts/http-api.md` §1.
- [X] T021 [P] [US1] Write `tests/unit/discovery/test_document.py`:
  - For each fixture, `build_smart_configuration` emits exactly the expected keys.
  - Arrays are sorted, except `scopes_supported`, which uses the canonical render order.
  - No value is `None`.
  - Optional endpoints are omitted when unset.
  - Extensions are merged.
  - The full-featured fixture equals the JSON in `contracts/http-api.md` §1 byte-for-byte after
    `json.dumps(sort_keys=True)`.
- [X] T022 [P] [US1] Write `tests/http/test_discovery_api.py`, using
  `httpx.AsyncClient(transport=ASGITransport(app))` on a FastAPI app that includes
  `discovery_router(settings)`. It covers US1 acceptance scenarios 1–8:
  - a base URL with path `/apis/fhir`;
  - `Accept: text/html` still returns JSON;
  - `Cache-Control: public, max-age=3600` and the ETag;
  - `If-None-Match` gives 304;
  - `Access-Control-Allow-Origin: *`;
  - an OPTIONS preflight gives 204 with the allow-methods and allow-headers;
  - two endpoints share the issuer and token endpoint but have different `scopes_supported`;
  - an unknown path gives 404;
  - `path_prefix` mounting.
- [X] T023 [P] [US1] Write `tests/conformance/test_discovery_conformance.py`, with one test per
  `SMART-CONF-*` statement, each marked `@pytest.mark.smart`. It reuses the T020 fixtures. The
  configuration-error statements use the startup validation from T008.

### Implementation for User Story 1

- [X] T024 [US1] Implement `src/fracm/discovery/document.py` as the pure function
  `build_smart_configuration(settings, endpoint) -> dict[str, JsonValue]`, per
  `contracts/http-api.md` §1:
  - Omit `None` values.
  - Sort arrays.
  - Render `scopes_supported` via `render_scopes(...).split()`.
  - Merge extensions last. Settings validation already prevents collisions.

  Make T021 pass.
- [X] T025 [US1] Implement `src/fracm/discovery/router.py`,
  `discovery_router(settings, *, path_prefix="") -> APIRouter`:
  - Add one GET and one OPTIONS route per endpoint, at `path_prefix + urlsplit(base_url).path +
    "/.well-known/smart-configuration"`.
  - Pre-serialise each body at construction: compact JSON, UTF-8. The ETag is
    `'"' + sha256(body).hexdigest() + '"'`.
  - Return a `Response(media_type="application/json")` with the cache, CORS and ETag headers.
    Answer `If-None-Match` with 304.
  - Mark the routes `include_in_schema=True` with the summary "SMART configuration".

  Make T022 pass.
- [X] T026 [US1] Export `build_smart_configuration` and `discovery_router` from
  `src/fracm/discovery/__init__.py`. Make T023 pass.

**Checkpoint**: US1 works on its own. Integrators can publish SMART discovery.

---

## Phase 4: User Story 2 - Register and manage clients administratively (Priority: P2)

**Goal**: A durable client registry with validation, secrets, concurrency control, lifecycle
events and a protected admin API (FR-011…FR-020, FR-032, FR-034).

**Independent Test**: Run `uv run pytest tests/unit/clients tests/contract
tests/http/test_admin_api.py`. This exercises CRUD, rotation, disable and delete, every invalid
registration, and the contract suite on memory and PostgreSQL.

### Tests for User Story 2 (write first, must fail)

- [X] T027 [P] [US2] Write `tests/unit/clients/test_validation.py`, a parametrised test over the
  combination table in data-model.md §2. Every `ClientValidationCode` gets at least one negative
  case:
  - Redirect URIs:
    - non-absolute gives `invalid-redirect-uri`;
    - `#frag` gives `redirect-uri-fragment`;
    - `http://app.example.org/cb` gives `redirect-uri-insecure`;
    - `https://*.example.org/cb` gives `redirect-uri-wildcard`.
  - Accepted redirect URIs: `http://127.0.0.1:8765/cb`, `http://[::1]/cb`,
    `http://localhost/cb` and `com.example.app:/oauth2redirect` (RFC 8252 private-use scheme).
  - Type and grant rules:
    - an auth method that does not match the type gives `auth-method-mismatch`;
    - `client_secret_post` when no endpoint the client may access advertises it gives
      `auth-method-not-supported`. It is accepted once `extra_auth_methods` includes it;
    - `client_credentials` on a symmetric client gives `backend-requires-asymmetric`;
    - a backend client with `patient/*.rs` gives `backend-scope-not-system`, unless
      `allow_non_system_scopes_for_backend`;
    - `refresh_token` without `authorization_code` gives `grant-type-combination`;
    - `authorization_code` with no redirect URIs gives `missing-redirect-uri`.
  - Keys:
    - both `jwks` and `jwks_uri` give `jwks-and-jwks-uri`;
    - `jwks` or `jwks_uri` on a public or symmetric client gives `keys-not-allowed`;
    - an asymmetric client with neither gives `missing-keys`.
  - Other fields:
    - a scope token that is invalid per feature 001 gives `invalid-scope`;
    - an audience not configured gives `invalid-audience`;
    - `launch_uri` over http to a non-loopback host gives `invalid-launch-uri`;
    - `client_id` with `/` gives `invalid-client-id`;
    - `client_name` longer than 200 characters gives `field-too-long`.
  - A single draft with several problems reports all of them.
  - Allowed scopes are stored canonically.
- [X] T028 [P] [US2] Write `tests/unit/clients/test_secrets.py` for `Argon2idHasher`:
  - The hash is a `$argon2id$v=19$m=19456,t=2,p=1$` PHC string.
  - `verify` succeeds for the right secret and fails for a wrong one, in constant time (both call
    the same KDF).
  - `needs_rehash` is True when the parameters differ.
  - `generate_secret()` has ≥ 43 URL-safe characters (256 bits).
  - `generate_client_id()` has 22 characters (128 bits).
  - `token_digest(token)` is 32-byte SHA-256.
  - `repr(Secret("x"))` and `str(Secret("x"))` never contain `x`.
- [X] T029 [P] [US2] Write `tests/contract/test_client_repository.py`, a contract suite
  parametrised over `memory` and `postgres` (`pytest.param(..., marks=pytest.mark.postgres)`):
  - add, get, get-missing;
  - list with keyset pagination (stable ordering on `(created_at, client_id)`, cursor round
    trip) and status and type filters;
  - update with the expected version succeeds and bumps the version;
  - a stale version raises `ClientConflictError`;
  - a duplicate id raises `DuplicateClientError`;
  - delete;
  - JSONB and array fields round-trip unchanged, including the `client_name#de` localisation.
- [X] T030 [P] [US2] Write `tests/unit/clients/test_service.py` against the in-memory
  repositories with a fake clock and a recording `ClientEventListener`. It covers US2 acceptance
  scenarios 1–7:
  - a public client gets an id and canonical scopes;
  - a symmetric client gets a secret returned once, and the stored record has only a verifier;
  - an asymmetric client with `jwks_uri` gets `private_key_jwt`;
  - private JWK material is rejected;
  - a backend symmetric client is rejected;
  - rotation with and without a grace period: the previous secret verifies until
    `previous_secret_valid_until`, then fails;
  - disabled, deleted and unknown clients all raise the same `ClientUnavailable` from
    `get_active`;
  - `verify_secret` rehashes on success when the parameters changed;
  - events are emitted after a successful write, never on failure, and contain no secret;
  - a failing listener does not undo the write and calls `on_listener_error`;
  - `allowed_scopes` is usable directly as `negotiate(..., allowed=client.allowed_scopes)`.
- [X] T031 [P] [US2] Write `tests/http/test_admin_api.py` against
  `admin_router(service, None, authorize=...)` with a static-token authorizer fixture. Check
  every row of `contracts/http-api.md` §2 for the client endpoints:
  - 201 with `Location`, `ETag` and the one-time `client_secret`;
  - list pagination;
  - GET and ETag;
  - PUT and PATCH (JSON Merge Patch) with `If-Match`: 200, 412 when stale, 428 when missing;
  - disable and enable;
  - rotate-secret with `no-store` (409 for a non-symmetric client);
  - DELETE gives 204, then 404;
  - problem+json bodies with `issues`;
  - 401 when the authorizer rejects;
  - `admin_router(service, None)` without `authorize` raises `TypeError`.
- [X] T032 [P] [US2] Write `tests/unit/db/test_migrations.py`, marked postgres:
  - `fracm.db.upgrade(engine)` creates the expected tables, columns, indexes and constraints.
  - `fracm.db.check(engine)` reports no differences between `fracm.db.tables.metadata` and the
    migrated schema.
  - The downgrade to base and the upgrade back both succeed.

### Implementation for User Story 2

- [X] T033 [P] [US2] Implement `src/fracm/clients/model.py`:
  - StrEnums `ClientType`, `TokenEndpointAuthMethod`, `GrantType`, `ClientStatus`,
    `RegistrationOrigin` and `ClientEventType`.
  - Frozen dataclasses `Client`, `ClientDraft`, `ClientMetadataExtras`, `IssuedSecret`,
    `ClientEvent` and `Page[T]`.
  - `Secret`: a `str` subclass whose `__repr__` and `__str__` return `'**********'`. It exposes
    `.reveal()`.

  The field rules are those of data-model.md §2 `fracm_client`, including `client_id`
  `[A-Za-z0-9._~-]{1,255}`, `client_name` ≤ 200 characters, `contacts` ≤ 10 entries, and
  `allowed_audiences` empty meaning all.
- [X] T034 [P] [US2] Implement `src/fracm/clients/secrets.py`:
  - `SecretHasher` Protocol with `hash`, `verify` and `needs_rehash`.
  - `Argon2idHasher(memory_cost=19456, iterations=2, lanes=1)` using cryptography's
    `Argon2id.derive_phc_encoded` and `verify_phc_encoded`. Catch `InvalidKey` and return
    False.
  - `generate_secret`, `generate_client_id` and `token_digest`, using the `secrets` and
    `hashlib` modules.

  Make T028 pass.
- [X] T035 [US2] Implement `src/fracm/clients/validation.py`:
  - `class ClientValidationCode(StrEnum)` with exactly the codes in data-model.md §2.
  - `ClientValidationIssue`.
  - `ClientValidationError(FracmError, ValueError)` carrying `issues`.
  - `validate_client(draft, settings, *, existing_id=None) -> Client`. It collects all issues
    and applies:
    - the redirect-URI rules;
    - the combination table;
    - `validate_public_jwks` and `check_jwks_uri` from T016;
    - scopes via `parse_scopes` (errors become `invalid-scope`) stored canonically through
      `canonicalize`;
    - audiences checked against `settings.endpoints`;
    - the backend `system/` scope rule;
    - the advertised auth-method rule (`auth-method-not-supported`, checked against
      `settings.token_endpoint_auth_methods_supported(endpoint)` for each allowed audience);
    - `keys-not-allowed` for keys on non-asymmetric clients.

  Make T027 pass.
- [X] T036 [P] [US2] Implement `src/fracm/clients/errors.py` (`ClientNotFound`,
  `ClientUnavailable`, `ClientConflictError`, `DuplicateClientError`, all `FracmError`) and
  `src/fracm/clients/ports.py`:
  - `ClientRepository` Protocol with `add`, `get`, `list_page`, `update(client,
    expected_version)`, `delete`, `get_secret_state` and `set_secret_state`.
  - `SessionProvider` Protocol: `def __call__(self) -> AbstractAsyncContextManager[UnitOfWork]`.
  - `ClientEventListener` Protocol.
  - `Clock` Protocol.
- [X] T037 [US2] Implement `src/fracm/clients/memory.py`: `InMemoryClientRepository` and
  `InMemorySessionProvider`. Use copy-on-write snapshots, so that a raised exception inside the
  unit of work discards changes, and an `anyio.Lock`. Make the memory half of T029 pass.
- [X] T038 [US2] Implement `src/fracm/clients/service.py`, `ClientService`, exactly as in
  `contracts/python-api.md`:
  - `create`, `get`, `list`, `replace`, `patch` (JSON Merge Patch applied to the draft view,
    then re-validated), `set_status`, `rotate_secret(grace_period)`, `delete`, `get_active`
    (uniform `ClientUnavailable`) and `verify_secret` (current, then previous within grace;
    rehash on success).
  - Run Argon2 in a thread.
  - Dispatch events after commit, isolating listener errors.

  Export from `src/fracm/clients/__init__.py`. Make T030 pass.
- [X] T039 [P] [US2] Implement `src/fracm/db/tables.py`:
  - `metadata` with the naming convention `{"ix": "ix_%(column_0_label)s", "uq":
    "uq_%(table_name)s_%(column_0_name)s", "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s", "pk":
    "pk_%(table_name)s"}`.
  - The `fracm_client` table exactly as in data-model.md §2: `ARRAY(Text)`, `JSONB`,
    `timestamptz`, and `version` used as `version_id_col` (or an explicit `WHERE version = :v`
    in Core updates).
  - CHECK constraints for the enum columns.
  - Indexes `(status, client_type)` and `(created_at, client_id)`.
- [X] T040 [US2] Implement `src/fracm/db/session.py`:
  - `create_engine(url, *, pool_size=5, max_overflow=10, echo=False)`.
  - `session_provider(engine) -> SessionProvider`. Each unit of work is an `AsyncSession` in
    `session.begin()`.
- [X] T041 [US2] Create the Alembic environment in `src/fracm/db/migrations/`:
  - `env.py`, async-capable, `target_metadata = fracm.db.tables.metadata`, using
    `version_table="fracm_alembic_version"` so it never clashes with the integrator's own
    Alembic.
  - `script.py.mako`.
  - `versions/0001_client_registry.py`, which creates `fracm_client`.

  Implement `src/fracm/db/migrate.py`:
  - `async upgrade(engine, revision="head")`, `async downgrade(engine, revision)` and
    `async check(engine)`. They use `alembic.config.Config` with the package
    `script_location` and run through `connection.run_sync`.
  - `src/fracm/db/__main__.py` with the CLI `python -m fracm.db upgrade|check [--url]`. The URL
    defaults to the `FRACM_DATABASE_URL` environment variable.

  Make T032 pass. Include `migrations/*.mako` in the wheel through hatch `artifacts` if needed.
- [X] T042 [US2] Implement `src/fracm/db/repositories.py`, `SqlClientRepository`, using
  SQLAlchemy Core on the session from the unit of work:
  - Optimistic update: `UPDATE ... WHERE client_id=:id AND version=:expected` with a rowcount
    check, raising `ClientConflictError`.
  - `IntegrityError` on the primary key becomes `DuplicateClientError`.
  - Keyset pagination with an opaque base64url cursor of `(created_at, client_id)`.

  Export from `src/fracm/db/__init__.py`. Make the postgres half of T029 pass.
- [X] T043 [P] [US2] Implement `src/fracm/admin/schemas.py`, Pydantic request and response
  models:
  - `ClientCreate` uses the RFC 7591-style field names from `contracts/client-metadata.md` plus
    `client_type`, `client_id?` and `status?`.
  - `ClientView` excludes verifiers.
  - `ClientCreated` is `ClientView` plus an optional `client_secret`.
  - `ClientPage`, `RotateSecretRequest` (`grace_period_seconds` ≤ 604800) and
    `RotateSecretResponse`.
- [X] T044 [US2] Implement `src/fracm/admin/router.py`,
  `admin_router(clients, registration, *, authorize)`, with **no default** for `authorize`:
  - Use `APIRouter(dependencies=[Depends(_wrap(authorize))])` and the client routes in
    `contracts/http-api.md` §2.
  - Handle `If-Match` and `ETag` using `"<version>"`.
  - Map exceptions to problem+json with `fracm.web`.
  - Pass the principal id as `actor`.

  The initial-access-token routes are added in US3 (T058). Export from
  `src/fracm/admin/__init__.py`. Make T031 pass.

**Checkpoint**: US1 and US2 both work. Operators can register and manage clients, and the data
persists in PostgreSQL.

---

## Phase 5: User Story 3 - Let apps register themselves dynamically (Priority: P3)

**Goal**: RFC 7591 registration and RFC 7592 management, using initial access tokens (the
default), opt-in open registration and trusted software statements, with policy narrowing
(FR-021…FR-027, clarification Q1).

**Independent Test**: Run `uv run pytest tests/unit/registration tests/http/test_registration_api.py
tests/conformance/test_registration_conformance.py`. A standard RFC 7591 client can register,
read, update and delete through all three access models.

### Tests for User Story 3 (write first, must fail)

- [X] T045 [P] [US3] Create `tests/conformance/registration.toml` with
  `feature = "002-discovery-client-registry"`. It holds the `RFC7591-*` statements below and
  the `SMART-ASYM-01…` statements on JWKS registration (SHALL register a public key as a JWK
  Set; SHALL support both URL and direct registration; the URL SHALL be TLS-protected; `kty` and
  `kid` SHALL be included; bare keys only).

  The `RFC7591-*` statements are:
  - 201 with `client_id` and the metadata;
  - the server may replace or narrow values;
  - error codes per §3.2.2;
  - the initial access token per §3;
  - software statement precedence per §2.3;
  - unknown metadata is ignored or echoed;
  - `no-store`;
  - RFC 7592 read, update and delete;
  - token invalidated on delete;
  - 401 for a bad token.
- [X] T046 [P] [US3] Write `tests/unit/registration/test_metadata.py`:
  - RFC 7591 JSON maps to `ClientDraft` and back, following `contracts/client-metadata.md` row
    by row.
  - The defaults apply (`grant_types=["authorization_code"]`, `response_types=["code"]`, and
    the fracm auth-method default).
  - `response_types` other than `["code"]` gives `invalid_client_metadata`.
  - Localised `client_name#de` round-trips.
  - Unknown fields are kept in `extra` and echoed.
  - `fhir_audiences` maps to `allowed_audiences`.
  - On RFC 7592 PUT, the forbidden fields `registration_access_token`,
    `registration_client_uri`, `client_secret_expires_at` and `client_id_issued_at` give
    `invalid_client_metadata`.
- [X] T047 [P] [US3] Write `tests/unit/registration/test_policy.py`:
  - `apply_profile(draft, profile)` narrows scopes via feature 001's `negotiate` with
    `allowed=profile.scope_ceiling`.
  - It filters grant types and audiences.
  - It fills defaults and enforces `require`.
  - It rejects disallowed client types with `invalid_client_metadata`.
  - The OPEN_PROFILE turns `user/*.cruds` into a scope with no user scopes, and rejects symmetric
    clients.
  - "Stricter of two profiles" combines them by intersection.
- [X] T048 [P] [US3] Write `tests/unit/jose/test_statements.py` for
  `verify_software_statement(jwt, issuers, *, now)`:
  - A statement signed with a trusted issuer's RS384 or ES384 key is accepted, and its claims
    are returned.
  - An unknown `iss` gives `unapproved_software_statement`.
  - A bad signature, an algorithm not in the issuer's list, `alg=none`, `exp` in the past
    (beyond 60 s skew), `iat` in the future, or malformed compact JWS each give
    `invalid_software_statement`.
  - An issuer configured with `jwks_uri` uses the US4 fetcher through an injected
    `KeySetProvider` Protocol, which is stubbed here.
- [X] T049 [P] [US3] Extend `tests/contract/` with `test_token_repositories.py`, parametrised
  over memory and postgres, for `InitialAccessTokenRepository` and `RegistrationTokenRepository`:
  - Look up by digest.
  - Atomic `consume()`: with `max_uses=1` and two concurrent consumes via `anyio` task groups,
    exactly one succeeds.
  - Expired or revoked tokens give None.
  - `list` never exposes digests in its view.
  - Registration-token rotation replaces the old digest.
  - Cascade on client delete.
- [X] T050 [P] [US3] Write `tests/unit/registration/test_service.py` (in-memory, fake clock). It
  covers US3 acceptance scenarios 1–10 at the service level:
  - **IAT default:** no bearer gives `invalid_token`; a single-use token succeeds once, then
    fails; an expired or revoked token fails.
  - **Open registration:** off by default; when on, it applies OPEN_PROFILE.
  - **Software statement:** statement values override metadata; an untrusted issuer gives
    `unapproved_software_statement`; an IAT plus a statement applies the stricter profile.
  - **Responses:** `client_secret_expires_at` is 0 when there is no lifetime; the response
    contains the narrowed scope.
  - **RFC 7592:**
    - read, update (policy re-applied, optional token rotation) and delete;
    - a wrong token, or an unknown client, gives the same `invalid_token`;
    - a deleted client's token stops working.
  - Events are emitted with `origin=dynamic`.
- [X] T051 [P] [US3] Write `tests/http/test_registration_api.py` against
  `registration_router(service)`:
  - 201 with every response field from `contracts/http-api.md` §3, plus `Cache-Control:
    no-store` and `Pragma: no-cache`.
  - 400 `invalid_redirect_uri` for `http://app.example.org/cb`.
  - 400 `invalid_client_metadata` for `jwks` together with `jwks_uri`.
  - 401 with `WWW-Authenticate: Bearer error="invalid_token"`.
  - 415 for a non-JSON body.
  - RFC 7592 GET, PUT and DELETE at `registration_client_uri`.
  - The admin IAT endpoints (`POST`, `GET`, `DELETE /initial-access-tokens`) issue a token that
    works at `/register` exactly once.
  - SC-004 smoke: drive the whole lifecycle with a plain `httpx` RFC 7591 client and no fracm
    helpers.
  - A `before_register` guard raising `HTTPException(429, headers={"Retry-After": "30"})`
    yields 429 with that header, and the service is never called.
- [X] T052 [P] [US3] Write `tests/conformance/test_registration_conformance.py`, with one test
  per `RFC7591-*` and `SMART-ASYM-*` statement, each marked `@pytest.mark.smart`.

### Implementation for User Story 3

- [X] T053 [US3] Extend `src/fracm/clients/ports.py` and `src/fracm/clients/memory.py`:
  - `InitialAccessTokenRepository` with `add`, `find_active(digest, now)`,
    `consume(id, now) -> bool` (atomic conditional increment), `list`, `revoke` and
    `get_profile`.
  - `RegistrationTokenRepository` with `set(client_id, digest)`, `find_client(digest)` and
    `delete(client_id)`.
  - In-memory implementations of both.
- [X] T054 [US3] Add migration `src/fracm/db/migrations/versions/0002_registration_tokens.py`
  and the matching tables in `src/fracm/db/tables.py`:
  - `fracm_registration_access_token`: `client_id` PK and FK with ON DELETE CASCADE,
    `token_digest` bytea unique, `issued_at`.
  - `fracm_initial_access_token`: `id` uuid PK, `token_digest` bytea unique, `description`,
    `profile`, `max_uses` int with a CHECK ≥ 1 and default 1, `uses` int default 0,
    `expires_at` not null, `revoked_at`, `created_at`, `created_by`.

  Implement `SqlInitialAccessTokenRepository` (`consume` uses `UPDATE ... SET uses = uses + 1
  WHERE id=:id AND uses < max_uses AND revoked_at IS NULL AND expires_at > :now`) and
  `SqlRegistrationTokenRepository` in `src/fracm/db/repositories.py`. Make T049 pass.
- [X] T055 [P] [US3] Implement `src/fracm/registration/metadata.py` (RFC 7591 ⇄ `ClientDraft`
  per `contracts/client-metadata.md`) and `src/fracm/registration/policy.py`
  (`apply_profile`, `strictest(a, b)`). Implement `src/fracm/registration/errors.py`:
  - `RegistrationErrorCode` StrEnum with `invalid_redirect_uri`, `invalid_client_metadata`,
    `invalid_software_statement`, `unapproved_software_statement` and `invalid_token`.
  - `RegistrationError(FracmError)`.
  - A mapping from `ClientValidationCode` to the RFC error: redirect codes become
    `invalid_redirect_uri`, everything else `invalid_client_metadata`.

  Make T046 and T047 pass.
- [X] T056 [P] [US3] Implement `src/fracm/jose/statements.py`:
  - `verify_software_statement(token, issuers, *, keys: KeySetProvider, now, skew=60) ->
    Mapping[str, JsonValue]`, using `joserfc.jwt.decode` with a restricted `algorithms` list
    from the issuer config and `JWTClaimsRegistry` checks for `iss`, `exp` and `iat`.
  - `KeySetProvider` Protocol, which the US4 fetcher implements.

  Make T048 pass.
- [X] T057 [US3] Implement `src/fracm/registration/service.py`, `RegistrationService`, following
  the research R7 pipeline:
  - Authenticate the attempt (IAT, then open, then statement).
  - Merge the statement claims.
  - Apply the profile.
  - Validate with `validate_client`.
  - Create the client through `ClientService` (in-service unit of work, origin `dynamic`).
  - Issue the registration access token (`generate_secret` plus `token_digest`).
  - Build the response.
  - RFC 7592 `read`, `update` and `delete` with uniform `invalid_token`.
  - `issue_initial_access_token`, `list_initial_access_tokens` and
    `revoke_initial_access_token`.

  Export from `src/fracm/registration/__init__.py`. Make T050 pass.
- [X] T058 [US3] Implement `src/fracm/registration/router.py`,
  `registration_router(service, *, path="/register", before_register=None)`:
  - The optional `before_register: RegistrationGuard` is awaited before any parsing on
    `POST {path}`. Any `HTTPException` it raises, for example 429 with `Retry-After`, is returned
    unchanged.
  - `POST {path}` accepts only `application/json` (415 otherwise).
  - `GET`, `PUT` and `DELETE {path}/{client_id}` with a Bearer token parsed per RFC 6750 §2.1.
  - OAuth error JSON via `fracm.web`, with `no-store` and `Pragma` on every response.
  - `registration_client_uri` built from `request.url_for`.

  Add the IAT routes from `contracts/http-api.md` §2 to `src/fracm/admin/router.py` (active
  when `registration` is not None). Make T051 and T052 pass.

**Checkpoint**: US1, US2 and US3 all work. Apps can self-register, and the default requires an
operator-issued token.

---

## Phase 6: User Story 4 - Resolve client keys for asymmetric authentication (Priority: P4)

**Goal**: An SSRF-safe, cache-aware JWKS fetcher and a client key resolver that implements the
IG `jku` algorithm (FR-028…FR-030, SC-007).

**Independent Test**: Run `uv run pytest tests/unit/jose`. Caching, refetch throttling, `jku`
rules and SSRF rejection are checked against respx-mocked hosts and a fake resolver.

### Tests for User Story 4 (write first, must fail)

- [X] T059 [P] [US4] Write `tests/unit/jose/test_cache_control.py` (with hypothesis) for
  `lifetime_from_headers(headers, *, now, default, maximum)`:
  - `max-age=600` gives 600.
  - `no-store` and `no-cache` give 0.
  - `private, max-age=60` gives 60.
  - `Expires` is used when there is no `max-age`.
  - Invalid values fall back to the default.
  - The result is clamped to `maximum`.
  - Header names and directives are case-insensitive.
  - Property: the result is always in `[0, maximum]`.
- [X] T060 [P] [US4] Write `tests/unit/jose/test_network.py` for `SafeNetworkBackend`, with an
  injected resolver function:
  - A hostname that resolves to `10.0.0.5`, `127.0.0.1`, `169.254.169.254`, `::1` or `fc00::1`
    gives `UnsafeDestinationError`.
  - A host whose records mix public and private addresses is rejected.
  - A public address connects to **that IP**: assert the wrapped backend received the IP, not
    the hostname.
  - `allow_private_networks=True` permits loopback.
- [X] T061 [P] [US4] Write `tests/unit/jose/test_fetcher.py`, using respx and a fake clock. It
  covers US4 acceptance scenarios 1, 4 and 5:
  - Two `get()` calls within the TTL make one HTTP call. After expiry there is a second call.
  - `http://` URLs, redirects (3xx), bodies over 64 KB (streamed abort), non-JSON content types,
    invalid JWKS and timeouts each give `KeysUnavailable`.
  - A failure after expiry does not serve stale keys.
  - `refresh_for_kid` refetches at most once per `min_refetch_interval`.
  - Ten concurrent `get()` calls on a cold cache share one request (single-flight).
- [X] T062 [P] [US4] Write `tests/unit/jose/test_resolver.py`, using in-memory clients and a stub
  fetcher. It covers US4 acceptance scenarios 2 and 3 plus the IG algorithm:
  - A `jku` equal to the registered `jwks_uri` succeeds.
  - A `jku` differing by any character, including a trailing slash, gives `jku-mismatch`, and
    no fetch happens.
  - A `jku` on an inline-JWKS client gives `jku-not-allowed`.
  - Without a `jku`, the URL or inline keys are used.
  - No key with the requested `kid` gives `key-not-found`, after one throttled refetch.
  - A `kid` that matches but has the wrong `kty` for `alg` gives `key-not-found`.
  - Two keys with the same `kid` and `kty` give `key-not-found` (ambiguous).
  - A disabled or unknown client gives `client-unavailable`.
  - SC-007: with a warm cache, resolution makes no network call (assert the respx call count).

### Implementation for User Story 4

- [X] T063 [P] [US4] Implement `src/fracm/jose/cache_control.py`, `lifetime_from_headers`. Make
  T059 pass.
- [X] T064 [P] [US4] Implement `src/fracm/jose/network.py`, `SafeNetworkBackend(httpcore.
  AsyncNetworkBackend)`:
  - It wraps `httpcore.AnyIOBackend()`.
  - `connect_tcp(host, port, ...)` resolves via an injectable `resolve` function (default
    `anyio.getaddrinfo`) and requires every address to satisfy `ipaddress.ip_address(a).
    is_global`, unless private networks are allowed.
  - It connects to the first validated IP. TLS SNI and verification keep the original hostname,
    because httpcore passes the origin host to `start_tls`.
  - `UnsafeDestinationError(FracmError)`.

  Make T060 pass.
- [X] T065 [US4] Implement `src/fracm/jose/fetcher.py`:
  - A `KeySetCache` Protocol, with `InMemoryKeySetCache`.
  - `JwksFetcher(settings, *, cache=None, transport=None, clock=None)`. The default transport is
    `httpx.AsyncHTTPTransport` built on `httpcore.AsyncConnectionPool(network_backend=
    SafeNetworkBackend(...))`.
  - `get(url, *, refresh_for_kid=None) -> KeySet`:
    - https only;
    - `follow_redirects=False`;
    - streamed read capped at `max_bytes`;
    - JSON content-type check;
    - `validate_public_jwks`;
    - TTL from `lifetime_from_headers`;
    - single-flight per URL via an `anyio.Event` map;
    - a refetch throttle per URL.
  - `KeysUnavailable(FracmError)`.

  Implement `KeySetProvider` for T056. Make T061 pass.
- [X] T066 [US4] Implement `src/fracm/jose/resolver.py`:
  - `ClientKeyResolver(clients: ClientService, fetcher: JwksFetcher)`.
  - `resolve(client_id, *, kid, alg, jku=None) -> joserfc Key`, implementing IG steps 1–3 from
    client-confidential-asymmetric.html ("Signature Verification"): exact `jku` comparison,
    candidate selection by `kid` plus a `kty` that fits `alg`, and a single throttled refetch on
    a miss.
  - `KeyResolutionError(code)` with codes `jku-mismatch`, `jku-not-allowed`, `keys-unavailable`,
    `key-not-found` and `client-unavailable`.

  Export `JwksFetcher`, `ClientKeyResolver`, `KeySetCache` and the errors from
  `src/fracm/jose/__init__.py`. Make T062 pass.

**Checkpoint**: All four stories are complete. The token feature can plug in `private_key_jwt`
verification.

---

## Phase 7: Polish & Cross-Cutting Concerns

- [X] T067 [P] Write `tests/security/test_secret_leakage.py` (SC-008). Run each of these with
  `caplog` at DEBUG level for both `fracm` and the root logger, and with a recording event
  listener:
  - admin create, rotate and delete for a symmetric client;
  - IAT issue and use;
  - dynamic registration with a returned secret and registration access token.

  Then assert that no captured log record, event, exception string, `repr` of any returned
  domain object, or raw database row (memory and postgres) contains any issued secret or token
  value. The only allowed place is the single creation or rotation HTTP response body.
- [X] T068 [P] Write `tests/benchmarks/test_discovery_perf.py`, marked `benchmark`, for SC-006:
  - Serve the discovery route through an in-process ASGI app with 200 concurrent requests using
    an `anyio` task group of `httpx.AsyncClient` calls.
  - Assert p95 < 50 ms.
  - Benchmark `build_smart_configuration` for reference.
- [X] T069 [P] Create `examples/minimal_server.py` (SC-005), as described in quickstart.md:
  - one R4 endpoint;
  - `discovery_router`;
  - `admin_router` with a static bearer authorizer from the env var `FRACM_DEMO_ADMIN_TOKEN`
    (refuse to start if it is unset);
  - `registration_router`;
  - SQL repositories from `FRACM_DATABASE_URL`;
  - lifespan disposal.

  Add `tests/http/test_example_app.py`, which imports the example with env vars pointing at the
  testcontainers database and smoke-tests discovery plus admin create.
- [X] T070 [P] Update `README.md` with the Discovery, Client registry and Dynamic registration
  sections, matching quickstart.md. Update `CHANGELOG.md` under Unreleased/Added with
  `fracm.config`, `fracm.discovery`, `fracm.clients`, `fracm.registration`, `fracm.admin`,
  `fracm.jose`, `fracm.web`, `fracm.db` (migrations 0001–0002) and `fracm.errors`. Under Changed,
  note that `ScopeError` now also derives from `FracmError`.
- [X] T071 Run `uv run python tools/traceability.py` to generate
  `specs/002-discovery-client-registry/traceability.md` and regenerate the feature 001 matrix.
  Confirm that `--check` passes with every `SMART-CONF-*`, `SMART-ASYM-*` and `RFC7591-*`
  statement linked.
- [X] T072 [P] Write `tests/conformance/schemas/smart-configuration.schema.json` (SC-002). It is a
  JSON Schema (draft 2020-12) written **from the IG conformance.html field table**, independently of
  `build_smart_configuration`:
  - the required fields;
  - the conditional requirements via `if`/`then` on `capabilities` containing
    `sso-openid-connect`, `launch-ehr` or `launch-standalone`;
  - every endpoint URL with `format: uri` and the pattern `^https://`;
  - `code_challenge_methods_supported` that `contains: {const: "S256"}` and `not contains:
    {const: "plain"}`;
  - capability items as either an IG simple string from the enum or a URI;
  - `additionalProperties: true`.

  Then write `tests/conformance/test_discovery_schema.py`. For each of the five capability-set
  fixtures (T020), it validates the served document with `jsonschema.Draft202012Validator` and
  format checking on. It also asserts the capability-set rules: each fixture's `capabilities`
  satisfy its IG Capability Set composition (for example, patient standalone needs
  `launch-standalone`, at least one of `client-public` or `client-confidential-symmetric`,
  `context-standalone-patient` and `permission-patient`).
- [X] T073 Final validation per quickstart.md:
  - `uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run pyright &&
    uv run pytest` (Docker on) shows 100% branch coverage;
  - `uv run python -m fracm.db check` shows no drift;
  - the manual smoke test from quickstart.md;
  - `uv build`, and check that the wheel contains `fracm/db/migrations/**` and `py.typed`.

  Record the results in the Implementation Notes at the end of this file.

---

## Dependencies & Execution Order

### Phase dependencies

| Phase | Depends on | Notes |
|---|---|---|
| Setup (T001–T006) | — | T001 comes first, because the other tasks need the new dependencies. T006 only touches the errors module |
| Foundational (T007–T018) | Setup | Blocks every story. T014 → T015 |
| US1 (T019–T026) | Foundational | Independent of US2–US4 |
| US2 (T027–T044) | Foundational | Independent of US1. Internal order: T033/T034/T036 → T035 → T037 → T038; T039 → T040 → T041 → T042; T043 → T044 |
| US3 (T045–T058) | US2 | Needs `ClientService`, the repositories and the admin router. T056 uses the `KeySetProvider` Protocol only; issuers configured with `jwks_uri` need US4's fetcher at runtime, which is stubbed in tests |
| US4 (T059–T066) | US2 | Needs `ClientService.get_active`. Can run in parallel with US3. T065 provides the `KeySetProvider` used by T056 |
| Polish (T067–T073) | All stories | |

### Story graph

```text
Setup → Foundational ─┬─> US1 (P1, MVP) ─────────────────────────────┐
                      └─> US2 (P2) ─┬─> US3 (P3) ─────────────────────┼─> Polish
                                    └─> US4 (P4) ─────────────────────┘
```

## Parallel Opportunities

- **Setup**: T002–T005 after T001.
- **Foundational**:
  - tests T007–T011 together;
  - T012, T013, T016 and T017 together;
  - then T014 → T015 → T018.
- **US1 and US2** can proceed in parallel. Within US1, T019–T023 together. Within US2, T027–T032
  together, then T033, T034, T036, T039 and T043 together.
- **US3 and US4** can proceed in parallel once US2 is done.
  - US3: tests T045–T052 together, then T055 and T056 together.
  - US4: tests T059–T062 together, then T063 and T064 together.
- **Polish**: T067–T070 and T072 together.

### Example: User Story 1

```text
Task: "T021 [US1] tests/unit/discovery/test_document.py"
Task: "T022 [US1] tests/http/test_discovery_api.py"
Task: "T023 [US1] tests/conformance/test_discovery_conformance.py"
# then: T024 → T025 → T026
```

### Example: User Story 2

```text
Task: "T033 [US2] src/fracm/clients/model.py"
Task: "T034 [US2] src/fracm/clients/secrets.py"
Task: "T039 [US2] src/fracm/db/tables.py"
Task: "T043 [US2] src/fracm/admin/schemas.py"
# then: T035 → T037 → T038 ; T040 → T041 → T042 ; T044
```

## Implementation Strategy

### MVP first

Setup, then Foundational, then **US1**. This gives a conformant, validated SMART discovery
endpoint that apps and conformance tools can use right away.

### Incremental delivery

1. **US1**: discovery (MVP).
2. **US2**: administrative client registry backed by PostgreSQL. Authorization and token
   features can start after this.
3. **US3**: dynamic registration with initial access tokens, opt-in open registration and
   software statements.
4. **US4**: JWKS fetching and the key resolver, which unblocks `private_key_jwt` and backend
   services in the token feature.
5. **Polish**: security sweep, benchmark, example, docs and traceability.

## Notes

- [P] means different files with no dependency on unfinished work.
- The 100% branch-coverage gate (including `fracm.db`) must stay green at every checkpoint.
  `uv run pytest -m "not postgres" --no-cov` is only the fast inner loop.
- Commit after each task or logical group, and reference the task ids in the message.

## Implementation Notes (2026-12-02)

### Results

- 4,654 tests pass with 100% line and branch coverage (3,185 statements, 672 branches) on
  Python 3.15 and 3.11. This includes the PostgreSQL 17 suites run through testcontainers.
- ruff, mypy (strict, with the pydantic plugin) and pyright (strict) report zero issues across
  `src`, `tests`, `tools` and `examples`.
- Traceability: feature 001 links 24/24 statements; feature 002 links 33/33 (SMART-CONF,
  SMART-ASYM, RFC7591, RFC7592).
- SC-006: discovery p95 is about 0.1 ms under 200 concurrent in-process requests, and the
  document builds in about 14 µs.
- SC-008: the secret-leakage sweep is clean on both backends.
- `python -m fracm.db upgrade` and `check` pass against a fresh `postgres:17`.
- The wheel contains the migrations and `py.typed`.

### Deviations from the task text

1. **`ConfigurationError`** derives from `FracmError` only, not `ValueError`. Pydantic wraps any
   `ValueError` raised in a validator into its own `ValidationError`, which would lose the
   all-problems list.
2. **Storage access** goes through a unit of work. `ClientService(settings=, sessions=)` reaches
   all three repositories through `sessions()`; there is no separate `clients=` argument.
   Because the SQL unit of work needs all three repositories, the token tables and migration
   `0002` (T053/T054) were written alongside US2 and tested under US3.
3. **Import cycle.** `ClientKeyResolver` is imported from `fracm.jose.resolver`, not re-exported
   from `fracm.jose`, because client validation imports `fracm.jose`. `JwksFetcher` uses its own
   UTC clock for the same reason.
4. **New validation codes:** `invalid-metadata-uri`, `invalid-signing-alg`,
   `client-type-immutable` (a replace or patch cannot change the client type) and
   `invalid-field` (wrong JSON type). data-model.md is updated.
5. **RFC 7592 updates cannot broaden a client.** The client's current type, grant types, scopes
   and audiences act as the policy ceiling, because the original registration profile is not
   stored.
6. **SafeTransport.** httpx's `AsyncHTTPTransport` cannot take a network backend, so the
   SSRF-safe fetcher uses a small custom `SafeTransport` over `httpcore.AsyncConnectionPool`.
7. **Postgres test fixtures.** The anyio pytest plugin cannot request async fixtures
   dynamically, so the container starts lazily and a shared `sessions` fixture switches between
   the memory and PostgreSQL backends.
8. **Coverage configuration.** Coverage is measured by source path (`src/fracm`) with greenlet
   concurrency, so that Alembic's `env.py`, which is loaded under another module name and runs
   inside SQLAlchemy greenlets, is measured.
9. **SC-002 schema.** It follows the IG text: `grant_types_supported` must be an array but may be
   empty.
10. **Settings field types.** They stay strict; pass `parse_scopes(...)`, `frozenset`,
    `FhirVersion` and so on. To load raw configuration such as YAML or environment values, use
    `Model.model_validate({...})`, which coerces strings and lists.
