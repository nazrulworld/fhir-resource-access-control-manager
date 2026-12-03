---

description: "Task list for 003-authorization-code-flow"
---

# Tasks: Authorization Code Flow with PKCE, EHR & Standalone Launch, OIDC and Default UI

**Input**: Design documents from `specs/003-authorization-code-flow/`

**Prerequisites**: plan.md, spec.md (5 stories), research.md (R1–R13), data-model.md,
contracts/http-api.md, contracts/python-api.md, quickstart.md

**Tests**: REQUIRED (Constitution III: test-first, 100% branch coverage including `fracm.db`;
FR-029 traceability). In each story phase, write the tests first. They MUST fail before the
implementation.

**Organization**:

| Story | Topic | Priority |
|---|---|---|
| US1 | Standalone launch with PKCE (MVP) | P1 |
| US2 | EHR launch | P2 |
| US3 | OIDC and key rotation | P3 |
| US4 | Production UI | P4 |
| US5 | `private_key_jwt` and refresh tokens | P5 |

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependency on unfinished tasks).
- **[Story]**: US1–US5. Paths are relative to the repository root.

## Conventions for every task

- Follow `contracts/` exactly. Every public object gets a Google-style docstring citing IG or RFC
  sections.
- `fracm.keys`, `fracm.tokens`, `fracm.authz` and `fracm.token_endpoint` (except `router.py`)
  MUST NOT import fastapi, starlette or sqlalchemy. Services receive a `RequestContext`.
- Generated credentials use `secrets.token_urlsafe(32)` and are stored as SHA-256 digests (R5).
  Raw codes, tokens, launch values, session ids and secrets never appear in logs, events, reprs
  or rows.
- Single-use operations use the atomic statements in data-model.md §5.
- Tie conformance tests to statements with `@pytest.mark.smart("<ID>")`.

---

## Phase 1: Setup

- [X] T001 Add the new dependencies to `pyproject.toml`:
  - runtime: `jinja2>=3.1.6`, `babel>=2.19`, `python-multipart>=0.0.34`;
  - test group: `authlib>=1.9`, `playwright>=1.65`, `axe-playwright-python>=0.1.10`;
  - the pytest marker `"a11y: accessibility audit in a real browser (needs playwright chromium)"`;
  - exclude the `a11y` marker from the default run (`-m "not benchmark and not a11y"`).

  Then run `uv lock`. Confirm the axe-playwright-python and axe-core licenses (expected MPL-2.0,
  test-only) and record the result in `specs/003-authorization-code-flow/research.md` R1.
- [X] T002 [P] Create `hatch_build.py`, a hatchling `BuildHookInterface` that compiles every
  `src/fracm/ui/locales/*/LC_MESSAGES/fracm.po` to `.mo` with `babel.messages.mofile.write_mo`.
  - Register it under `[tool.hatch.build.targets.wheel.hooks.custom]`.
  - Add `*.mo` to `.gitignore`.
  - Add a test, `tests/unit/test_build_hook.py`, that runs the hook in a temporary directory and
    asserts the `.mo` files exist.
- [X] T003 [P] Update `.github/workflows/ci.yml` with a new `a11y` job that runs
  `uv sync --locked --all-groups`, `uv run playwright install --with-deps chromium` and
  `uv run pytest -m a11y --no-cov`.
- [X] T004 [P] Convert `src/fracm/db/repositories.py` into a package:
  - `src/fracm/db/repositories/{__init__,clients,tokens_registration,uow}.py`;
  - move the existing classes without changing behaviour;
  - re-export every current public name from `fracm.db.repositories` and `fracm.db`;
  - the existing feature 002 tests must pass unchanged.
- [X] T005 [P] Extend `tests/architecture/test_layering.py`:
  - add `storage`, `keys`, `tokens`, `authz` and `token_endpoint` to the packages that must not
    import fastapi, starlette or sqlalchemy, excluding `router.py` modules;
  - assert that `fracm.storage` imports only `fracm.scopes`, `fracm.oauth`, `fracm.errors` and
    `fracm.clients.model` from fracm, and that `fracm.clients` never imports `fracm.tokens`,
    `fracm.authz` or `fracm.keys`;
  - assert that only `fracm.ui`, `fracm.server` and `router.py` modules import `jinja2` or
    `starlette`.
- [X] T006 [P] Create the conformance catalogue `tests/conformance/app_launch.toml` with
  `feature = "003-authorization-code-flow"`. It must cover every authorization-server
  SHALL/SHOULD from app-launch.html and scopes-and-launch-context.html, plus:
  - `RFC7636-01..` (S256, verifier rules, challenge binding);
  - `OIDC-01..` (Core §3.1.2.1 parameters; §3.1.3.7 ID token claims; `nonce`; `at_hash`;
    `prompt=none` errors; `max_age` / `auth_time`);
  - `RFC9207-01` (`iss` in responses);
  - `RFC7523-01..` / `SMART-ASYM-06..` (assertion `iss`/`sub`/`aud`/`exp` ≤ 5 min/`jti` replay;
    `invalid_client`);
  - `SMART-LAUNCH-01..`:
    - GET and POST authorize;
    - `aud` required and validated;
    - `state` echoed;
    - exact `redirect_uri` match and no open redirect;
    - PKCE required, S256 only;
    - `Cache-Control: no-store` on the token response;
    - `token_type` Bearer;
    - `expires_in`;
    - the granted scope is returned;
    - patient context is established when `patient/` scopes are granted;
    - launch context parameters returned;
    - `fhirContext` item rules;
    - `need_patient_banner`, `smart_style_url`, `intent` and `tenant` are passed through;
    - refresh tokens bound to the client, with only a subset scope at refresh;
    - `offline_access` and `online_access` semantics.

**Checkpoint**: `uv sync --all-groups && uv run pytest` is green on the existing suite after the
repository split.

---

## Phase 2: Foundational (blocks every story)

### Settings, request context, launch context

- [X] T007 [P] Write `tests/unit/config/test_authz_settings.py`:
  - defaults and bounds for `TokenSettings`:
    - `access_token_lifetime` 3600 s, range 60–86400;
    - `id_token_lifetime` 300 s, range 60–3600;
    - `code_lifetime` 60 s, range 10–60;
    - `offline_refresh_lifetime` 90 days;
    - `offline_refresh_idle` 30 days and ≤ the absolute lifetime;
    - `access_token_alg` "RS256";
    - `assertion_max_lifetime` 300 s, which may only be lowered;
  - `SessionSettings` defaults: idle 30 min, absolute 12 h, transaction 10 min, launch 5 min,
    consent 90 days;
  - `KeySettings`: `rsa_bits` ≥ 3072, and `active_master_key_id` must be in `master_keys`; each
    master key is base64 of exactly 32 bytes;
  - `UiSettings.theme` keys must start with `--fracm-`;
  - all four sections are optional, so feature 002 settings still validate.
- [X] T008 Implement `TokenSettings`, `SessionSettings`, `KeySettings` and `UiSettings` in
  `src/fracm/config/settings.py`, exactly as data-model.md §1. Add them as optional fields
  (`tokens`, `session`, `keys`, `ui`) of `AuthorizationServerSettings` with defaults (`keys`
  defaults to None, because it is required only by `DatabaseKeyProvider`). Export them from
  `fracm.config`. Make T007 pass.
- [X] T009 [P] Write `tests/unit/authz/test_context.py`:
  - `FhirContextItem` needs at least one of `reference`, `canonical` or `identifier`;
  - `role`, when present, must be a non-empty absolute URI;
  - `reference` must match `^[A-Z][A-Za-z]+/[A-Za-z0-9\-.]{1,64}$`;
  - `LaunchContext.to_token_response()` emits the camelCase `fhirContext` and omits None values;
  - extension keys must be an absolute URI or start with `__`;
  - `smart_style_url` must be https;
  - `intent` and `tenant` are at most 256 characters;
  - `RequestContext` is built from headers, cookies, remote address and locale.
- [X] T010 Implement `src/fracm/authz/context.py` (`FhirContextItem`, `LaunchContext` as Pydantic
  frozen models) and `src/fracm/authz/request_context.py` (the frozen `RequestContext` dataclass:
  `cookies`, `headers` lower-cased, `remote_addr`, `accept_language`, `issuer_url`). Make T009
  pass.

### Signing keys (`fracm.keys`)

- [X] T011 [P] Write `tests/unit/keys/test_crypto.py`:
  - AES-256-GCM wrap and unwrap round-trips;
  - a wrong master key, tampered ciphertext, tampered AAD (`kid || master_key_id`) or a wrong
    nonce each fail;
  - the RFC 7638 thumbprint equals the RFC 7638 §3.1 example.
- [X] T012 [P] Write `tests/unit/keys/test_providers.py` (in-memory sessions, fake clock):
  - `DatabaseKeyProvider.ensure_current()` on an empty store creates one `active` and one `next`
    RSA-3072 key;
  - `signing_key()` signs RS256;
  - `public_keys()` returns `next`, `active` and `retiring` bare public JWKs with `kid`, `use` and
    `alg`, and never private members;
  - `rotate()` moves next to active, active to retiring, and creates a new next;
  - a retiring key is unpublished after `retire_after`;
  - automatic rotation happens when `created_at + rotation_interval` has passed;
  - a wrong or missing master key raises `KeyProviderError` from `ensure_current` (fail closed);
  - `rewrap()` re-encrypts under the new `active_master_key_id`, and the old master key can then
    be removed;
  - `StaticKeyProvider` loads a PEM and a private JWK, rejects keys smaller than 2048 bits, and
    never rotates.
- [X] T013 [P] Implement `src/fracm/keys/crypto.py` (`wrap_private_key`, `unwrap_private_key`,
  `jwk_thumbprint`) and `src/fracm/keys/provider.py` (the `KeyProvider` Protocol, `SigningKey`
  with `kid`, `alg` and `sign(header, claims) -> str` via joserfc with `algorithms=[alg]`,
  `PublicJwk`, and `KeyProviderError(FracmError)`). Make T011 pass.
- [X] T014 Implement `src/fracm/keys/database.py`, `DatabaseKeyProvider`:
  - research R4: states, rotation under an advisory lock (memory backend: process lock),
    pre-publishing `next`, fail-closed decryption at `ensure_current`;
  - an in-process cache of decrypted keys, refreshed when the key set version changes;
  - **async-only I/O (Constitution V)**: RSA-3072 generation, private-key decryption and
    signing all run in `anyio.to_thread.run_sync`, so the event loop is never blocked. A test
    asserts this with a monkeypatched `to_thread.run_sync` that records its calls.

  Also implement `src/fracm/keys/static.py` (`StaticKeyProvider`) and
  `src/fracm/keys/__init__.py`. Make T012 pass.
- [X] T015 [P] Implement `src/fracm/keys/router.py`, `jwks_router(keys, path="/jwks")`:
  - `application/json` `{"keys": [...]}`;
  - `Cache-Control: public, max-age=300`;
  - `Access-Control-Allow-Origin: *`.

  Add the test `tests/unit/keys/test_jwks_router.py`.

### Storage ports, migrations, repositories

- [X] T016 Create the neutral storage package `src/fracm/storage/` (research R2):
  - move `UnitOfWork`, `SessionProvider`, `Clock`, `SystemClock`, `InitialAccessToken` and the
    feature 002 repository Protocols from `fracm.clients.ports` into
    `src/fracm/storage/ports.py`;
  - keep `fracm.clients.ports` as a thin re-export, so the public API is unchanged and the
    feature 002 tests pass untouched.

  Then add Protocols to `src/fracm/storage/ports.py` (data-model.md §3, §5) for:
  - `SigningKeyRepository`;
  - `AuthSessionRepository`;
  - `TransactionRepository`;
  - `LaunchRepository` (`consume_atomic`);
  - `AuthorizationCodeRepository` (`redeem_atomic -> Redeemed | Replay | NotFound`);
  - `AccessTokenRepository` (`add`, `revoke_by_code`, `revoke_by_family`, `get`);
  - `RefreshTokenRepository` (`create_family`, `add_token`, `rotate_atomic -> Rotated | Replay |
    NotFound`, `revoke_family`, `revoke_by_session`, `get_family`);
  - `AssertionJtiRepository` (`record -> bool`, `purge_expired`);
  - `ConsentRepository` (`get`, `put`, `delete`).

  Add them to `UnitOfWork`. Put every record type the Protocols use, such as `AccessTokenRecord`,
  `RefreshFamily`, `AuthorizationCodeRecord`, `TransactionRecord`, `AuthSession`,
  `LaunchRecord`, `ConsentRecord` and `StoredSigningKey`, in `src/fracm/storage/records.py`.
  `fracm.storage` imports only `fracm.scopes`, `fracm.oauth`, `fracm.errors` and
  `fracm.clients.model`, which removes the risk of a `clients` ↔ `tokens`/`authz` import cycle.
- [X] T017 Move the in-memory backend to `src/fracm/storage/memory.py` (`InMemoryStore`,
  `InMemorySessionProvider`), re-exported from `fracm.clients.memory` and `fracm.clients`, and
  implement every T016 repository there. The atomicity comes from the unit-of-work lock.
- [X] T018 Add the tables from data-model.md §3 to `src/fracm/db/tables.py`, with exactly the
  listed columns, CHECKs (`fracm_signing_key.status IN ('next','active','retiring','retired')`;
  refresh family `kind IN ('offline','online')`; transaction `status IN
  ('pending','authenticated','context-ready','completed','denied')`), primary keys, foreign keys
  with ON DELETE CASCADE as listed, the partial unique index on the active key, and the indexes
  `(code_id)`, `(refresh_family_id)` and `(expires_at)`. Add
  `fracm_client.pre_authorized boolean NOT NULL DEFAULT false`.

  Create migrations `src/fracm/db/migrations/versions/0003_client_pre_authorized.py` and
  `0004_authorization.py`. `alembic check` must show no drift.
- [X] T019 Implement the SQL repositories in `src/fracm/db/repositories/{keys,authz,tokens}.py`
  using exactly the atomic statements of data-model.md §5 (`UPDATE … RETURNING` with row-count
  checks, and `INSERT … ON CONFLICT DO NOTHING RETURNING` for `jti`). Wire them into
  `SqlUnitOfWork`.
- [X] T020 [P] Write the contract tests `tests/contract/test_authz_repositories.py`, parametrised
  over memory and PostgreSQL via the `sessions` fixture, for every T016 operation. Include
  concurrency tests with an anyio task group of 5:
  - launch consume;
  - code redeem;
  - refresh rotate;
  - `jti` record.

  Each succeeds exactly once. On PostgreSQL these use `session_provider(pg_engine)` with cleanup.
  Also cover purge of expired `jti` rows and family revocation cascading to access tokens.
- [X] T021 [P] Extend `tests/unit/db/test_migrations.py`: the upgrade creates the 10 new tables
  and the `pre_authorized` column; downgrade to `0002` and back works; `check()` is clean.

### Tokens core and hooks

- [X] T022 [P] Write `tests/unit/tokens/test_minting.py` (a fake `KeyProvider` with a static
  RSA key):
  - access token header `typ: at+jwt`, `alg: RS256`, `kid`;
  - access token claims `iss`, `sub`, `aud` (the FHIR base URL), `client_id`, `scope`, `iat`,
    `exp` (now + lifetime), `jti` (unique), `auth_time`, plus `patient`, `encounter` and
    `fhirUser` when present;
  - ID token claims `iss`, `sub`, `aud` (the client id), `exp` (5 min), `iat`, `auth_time`,
    `nonce` (when given), `fhirUser` (only when granted), `azp` and `at_hash` (the left half of
    the SHA-256 of the access token, base64url);
  - tokens verify against `public_keys()`;
  - signing never falls back to `alg=none`.
- [X] T023 Implement `src/fracm/tokens/access.py` (`mint_access_token`) and
  `src/fracm/tokens/id_token.py` (`mint_id_token`, `at_hash`) per research R3. Make T022 pass.
- [X] T024 Implement `src/fracm/tokens/service.py`, `TokenService`:
  - `issue_for_code(redeemed, client)`: mint the access token, persist the access-token record
    with `code_id`, add an ID token when `openid` was granted, render scope in the requested
    syntax (feature 001), and attach the context;
  - `revoke_for_code(code_id)`;
  - the refresh methods are stubbed to raise until US5.

  Export from `src/fracm/tokens/__init__.py`. Add unit tests in `tests/unit/tokens/test_service.py`.
- [X] T025 [P] Implement `src/fracm/authz/hooks.py`:
  - the Protocols `UserAuthenticator`, `UserDirectory`, `ConsentPolicy`, `ScopePolicy` and
    `LaunchAuthorizer`;
  - the value types `AuthenticatedUser`, `PatientSummary`, `EncounterSummary`,
    `ConsentDecision`, `LoginFailure` and `FormField`;
  - `IdentityScopePolicy`, which narrows nothing;
  - `DevUserAuthenticator`, which uses Argon2id password verifiers computed in
    `anyio.to_thread.run_sync` (Constitution V). It MUST raise at construction unless
    `UiSettings.allow_insecure_dev_authenticator` is set and the issuer host is loopback.

  Add tests in `tests/unit/authz/test_hooks.py`.
- [X] T026 [P] Implement `src/fracm/authz/events.py` (`AuthorizationEvent` with the types listed
  in data-model.md §2, `AuthorizationEventListener`, and dispatch with isolated listener errors,
  as in feature 002) and `src/fracm/authz/errors.py` (`AuthorizationError(error, description,
  redirectable)`, `TokenEndpointError(error, description, status)`, `InvalidClient`).
- [X] T027 Implement the UI foundation in `src/fracm/ui/`:
  - `environment.py`: a `UiRuntime.load(settings)` classmethod, awaited once at application
    startup through `anyio.to_thread.run_sync`. It builds a Jinja2 `Environment` (autoescape on;
    a `ChoiceLoader` searching `UiSettings.template_dirs` before the package templates;
    `jinja2.ext.i18n`; `auto_reload=False`), **eagerly compiles every template** into an
    in-memory cache, and loads every catalogue. It refuses requests until loaded;
  - `locale.py`: negotiate `ui_locales`, then `Accept-Language`, then the default, via
    `babel.Locale.negotiate` over `UiSettings.locales`, choosing from the translations
    **preloaded at startup**. When a `.mo` file is missing in a development checkout, the `.po`
    is compiled during startup, never during a request;
  - **no per-request file-system access (Constitution V)**: add the test
    `tests/unit/ui/test_no_request_io.py`, which renders every page after startup with
    `builtins.open` and `os.stat` patched to fail, and asserts that rendering still succeeds;
  - `csrf.py`: `HMAC-SHA256(server_secret, tx_id || form)` with constant-time verification;
  - `headers.py`: CSP builder (R6, with `form-action` including the client's redirect origin),
    `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, `Cache-Control: no-store`;
  - `templates/base.html` and `templates/error.html` (no `<script>`; `lang` attribute; skip
    link; landmark roles);
  - `static/fracm.css` with `--fracm-*` custom properties;
  - `locales/en/LC_MESSAGES/fracm.po` and the `x_test` pseudo-locale `.po` (every msgstr wrapped
    in `⟦…⟧`).

  Add tests in `tests/unit/ui/test_foundation.py`.

**Checkpoint**: keys, tokens, storage (both backends), hooks and the UI foundation are green at
100% coverage.

---

## Phase 3: User Story 1 - Standalone launch with PKCE (Priority: P1) 🎯 MVP

**Goal**: An app completes `/authorize` (GET or POST), then sign-in, then the patient picker,
then consent (approve all), then a code, then `/token` with PKCE. It receives an access token,
the granted scope, `patient` and an `id_token` (FR-001…FR-007, FR-010, FR-011, FR-013…FR-017,
part of FR-015).

**Independent Test**: `uv run pytest tests/e2e/test_standalone_flow.py
tests/unit/authz/test_request.py tests/unit/token_endpoint`. The browser-flow driver and Authlib's
`AsyncOAuth2Client` both obtain tokens. Every negative scenario fails as specified.

### Tests (write first)

- [X] T028 [P] [US1] Write `tests/unit/authz/test_pkce.py`:
  - a verifier of 43–128 characters from `[A-Za-z0-9-._~]` (42 and 129 rejected; a `+` rejected);
  - a challenge of 43 base64url characters;
  - S256 matches the RFC 7636 Appendix B vector;
  - `plain` and unknown methods are rejected;
  - comparison is constant-time (uses `hmac.compare_digest`).
- [X] T029 [P] [US1] Write `tests/unit/authz/test_request.py`. It is parametrised over every
  rule of research R10 steps 1–4, and asserts both the error and whether it **redirects** (an
  error page for a bad client or `redirect_uri`, otherwise a redirect with `error`,
  `error_description`, `state` and `iss`):
  - duplicate parameters; a body over 32 KB gives 413;
  - unknown or disabled client; `redirect_uri` mismatch or omitted when several are registered;
  - `response_type`; missing `state`; missing challenge; `plain`;
  - `aud` unknown or not allowed for the client; `resource` mismatching `aud`;
  - `launch` without the `launch` scope, and the reverse;
  - `nonce` over 256 characters; a bad `max_age` or `prompt`;
  - GET and POST give identical results.
- [X] T030 [P] [US1] Write `tests/unit/token_endpoint/test_client_auth_basic.py`:
  - `none` (`client_id` only);
  - `client_secret_basic` (RFC 6749 §2.3.1 form-encoded credentials; a wrong secret gives
    `invalid_client` 401 with `WWW-Authenticate: Basic realm=...`);
  - `client_secret_post`;
  - a mismatch with the registered method gives `invalid_client`;
  - two methods in one request give `invalid_request`;
  - a disabled client gives `invalid_client`.
- [X] T031 [P] [US1] Write `tests/unit/authz/test_service_standalone.py` (in-memory storage, fake
  hooks, fake clock). It runs `AuthorizationService.start`, then `submit_login`, then
  `select_patient`, then `submit_consent`, then `redeem_code`, covering spec US1 scenarios 1–7:
  - the patient picker appears only with several patients;
  - a `patient/` grant without a patient gives `access_denied` (FR-011);
  - the code is single-use and expires after 60 s;
  - a wrong verifier, `redirect_uri` mismatch or a client mismatch give `invalid_grant`;
  - replay gives `invalid_grant` and `revoke_for_code` is called (FR-016);
  - events are emitted without secrets.
- [X] T032 [P] [US1] Write `tests/e2e/browser.py`, a minimal browser driver over `httpx`
  ASGITransport. It follows 302 and 303 redirects within the server, keeps cookies, parses forms
  (hidden inputs, the CSRF token) with `html.parser`, and stops at the app's `redirect_uri`.

  Then write `tests/e2e/test_standalone_flow.py`, covering on both storage backends:
  - the full flow;
  - the token response fields;
  - `Cache-Control: no-store` and `Pragma: no-cache`;
  - `iss` on the redirect;
  - the error page for a bad `redirect_uri`, with no `Location` header;
  - POST authorize.
- [X] T033 [P] [US1] Write `tests/e2e/test_authlib_interop.py` (SC-001). Authlib
  `AsyncOAuth2Client(code_challenge_method="S256")` builds the authorize URL, the test drives the
  pages with the T032 driver, then `fetch_token`. The `id_token` is validated with
  `authlib.jose.JsonWebToken(["RS256"])` against `/jwks`.

### Implementation

- [X] T034 [P] [US1] Implement `src/fracm/authz/pkce.py`. Make T028 pass.
- [X] T035 [US1] Implement `src/fracm/authz/request.py`, `parse_authorization_request(params,
  method, raw_body_len, settings, clients) -> AuthorizationRequest | AuthorizationError`, per
  research R10 steps 1–4 and data-model.md §2. Make T029 pass.
- [X] T036 [US1] Implement `src/fracm/authz/sessions.py` (create, resolve against `prompt` and
  `max_age`, touch with idle extension, end; cookie names per R6) and
  `src/fracm/authz/transactions.py` (create, load by id and browser-cookie digest, advance
  `status`, expire after 10 min).
- [X] T037 [US1] Implement `src/fracm/authz/codes.py` (issue, store the digest and the binding
  fields of `fracm_authorization_code`, `redeem` with PKCE and binding checks, replay detection)
  and `src/fracm/authz/service.py`:
  - `AuthorizationService.start`, `submit_login`, `select_patient`, `submit_consent` (approve all
    or deny for now) and `redeem_code`, returning `AuthorizationStep` variants;
  - scope negotiation via `fracm.scopes.negotiate` with the client's allowed scopes, the
    endpoint's `scopes_supported` and `ScopePolicy`;
  - patient and encounter establishment;
  - the `fhirUser` lookup;
  - the **empty-grant branch** (spec Edge Cases): when negotiation leaves no scopes, the consent
    step is shown with a "no data access requested" notice, unless only identity scopes remain,
    in which case authorization continues without a data-access consent line. Add both cases to
    T031.

  Make T031 pass.
- [X] T038 [US1] Implement `src/fracm/token_endpoint/client_auth.py` (`ClientAuthenticator` with
  `none`, `client_secret_basic` and `client_secret_post`, using `ClientService.verify_secret`;
  `private_key_jwt` comes in US5) and `src/fracm/token_endpoint/grants.py` (`authorization_code`).
  Make T030 pass.
- [X] T039 [US1] Implement `src/fracm/token_endpoint/router.py`, `token_router`:
  - form-only (otherwise `invalid_request`);
  - errors through `fracm.web.oauth_error_response`, adding `WWW-Authenticate` for 401;
  - success JSON with `Cache-Control: no-store` and `Pragma: no-cache`.
- [X] T040 [US1] Implement `src/fracm/ui/router.py`:
  - `authorize_router` (GET and POST `/authorize`, which builds a `RequestContext` and maps each
    `AuthorizationStep` to a 302 or 303 redirect, an error page, or a redirect to a UI step);
  - `ui_router` with `/authorize/login`, `/authorize/patient` and `/authorize/consent`
    (approve-all form plus deny) and `/authorize/logout`, with CSRF checks and the security
    headers on every response.

  Templates: `templates/login.html`, `patient.html`, `consent.html` (accessible forms with labels
  and fieldsets, translated strings, no JavaScript).
- [X] T041 [US1] Update `src/fracm/discovery/document.py`: add `authorize-post` to
  `capabilities` when `authorization_endpoint` is configured, and emit
  `authorization_response_iss_parameter_supported: true`. Update the feature 002 contract
  example test, `tests/unit/discovery/test_document.py`, and the JSON schema.
- [X] T042 [US1] Implement `src/fracm/server.py`, `smart_server_routers(...)`, which returns
  discovery, jwks, authorize, ui and token routers wired with one call. Make T032 and T033 pass.

**Checkpoint**: The MVP works: a standalone PKCE flow end to end, with an interoperable client
library.

---

## Phase 4: User Story 2 - EHR launch (Priority: P2)

**Goal**: The EHR creates a launch; the app sends `launch` plus the `launch` scope; the context
is bound and returned. Launch values are single-use, expiring, bound to the client and
optionally to a user, and never authenticate anyone (FR-008, FR-009, FR-012, FR-022; Q1 of
clarify).

**Independent Test**: `uv run pytest tests/unit/authz/test_launches.py tests/e2e/test_ehr_launch.py`

- [X] T043 [P] [US2] Write `tests/unit/authz/test_launches.py`:
  - `LaunchService.create` returns an opaque value (stored as a digest) and expires after 5 min
    by default;
  - consume is single-use;
  - expired, wrong-client and unknown launches are rejected;
  - a user-bound launch with a different signed-in user is rejected;
  - `LaunchAuthorizer` denial raises.
- [X] T044 [P] [US2] Write `tests/e2e/test_ehr_launch.py`, covering spec US2 scenarios 1–7:
  - the exact context round-trips (`patient`, `encounter`, `fhirContext`, `need_patient_banner`,
    `smart_style_url`, `intent`, `tenant`, extensions);
  - reuse, expiry and another client give an `invalid_request` redirect;
  - an EHR session recognised by the test authenticator's `current_user` skips the sign-in page;
  - a browser with no session must sign in;
  - a different user is rejected;
  - context is returned even without `patient/` scopes.
- [X] T045 [P] [US2] Write `tests/http/test_launch_api.py` for `POST /launches`:
  - 201 with the launch value and `no-store`;
  - 400 problem+json for invalid `fhirContext` items;
  - 404 for an unknown client;
  - 401 without admin authorization.
- [X] T046 [US2] Implement `src/fracm/authz/launches.py` (`LaunchService`, `IssuedLaunch`) and
  integrate it into `AuthorizationService.start`: research R10 step 6, the user-binding check
  after authentication, and attaching the launch context to the transaction. Make T043 and T044
  pass.
- [X] T047 [US2] Implement `src/fracm/ui/launch_router.py`, `launch_router(launches, *,
  authorize, path="/launches")`. Make T045 pass.

---

## Phase 5: User Story 3 - OIDC identity and key rotation (Priority: P3)

**Goal**: Complete OIDC behaviour (`prompt`, `max_age`, `nonce`, `auth_time`, `login_hint`), a
standards-validated ID token, and safe signing-key rotation (FR-007, FR-019…FR-021, SC-007).

**Independent Test**: `uv run pytest tests/e2e/test_oidc.py tests/unit/keys`

- [X] T048 [P] [US3] Write `tests/e2e/test_oidc.py`, covering spec US3 scenarios 1–5:
  - the claims with `openid fhirUser`, with `openid` alone, and with neither;
  - `nonce` echoed;
  - `auth_time` set;
  - `prompt=none` without a session gives a `login_required` redirect with no UI;
  - `prompt=none` with a session but consent needed gives `consent_required`;
  - `prompt=login` forces sign-in;
  - `max_age=0` forces sign-in;
  - `prompt=select_account` with a session shows sign-in with "continue as" and "use another
    account". "Continue" keeps `auth_time`. "Another account" ends the session and signs in the
    new user;
  - `prompt=none select_account` gives `account_selection_required`;
  - `login_hint` is passed to the authenticator;
  - after `DatabaseKeyProvider.rotate()`, `/jwks` contains the old key until `retire_after`, new
    tokens carry the new `kid`, and old tokens still verify.
- [X] T049 [US3] Implement the remaining `prompt` (including `select_account`: the continue and
  switch-account choices in `templates/login.html`), `max_age` and `login_hint` handling in
  `src/fracm/authz/service.py` and `sessions.py` (research R10 step 5). Add a periodic
  `ensure_current` hook to `smart_server_routers`, run through the FastAPI lifespan helper
  `fracm.server.lifespan(keys, interval)`. Make T048 pass.
- [X] T050 [P] [US3] Write `tests/conformance/test_app_launch_conformance.py` (OIDC, RFC 9207
  and RFC 7636 part). Every `OIDC-*`, `RFC9207-*` and `RFC7636-*` statement is linked with
  `@pytest.mark.smart`.

---

## Phase 6: User Story 4 - Production-grade default UI (Priority: P4)

**Goal**: Consent with subset approval, remembered consent, the pre-authorized-client policy,
theming, template overrides, i18n coverage and WCAG 2.1 AA (FR-024…FR-026, FR-025a; SC-004,
SC-006, SC-011).

**Independent Test**: `uv run pytest tests/ui tests/unit/authz/test_consent.py`, then
`uv run pytest -m a11y --no-cov`.

- [X] T051 [P] [US4] Write `tests/unit/authz/test_consent.py`:
  - `DefaultConsentPolicy`: a pre-authorized client gives APPROVE with every negotiated scope;
  - remembered consent covering the request (feature 001 `ScopeSet.covers`) gives APPROVE;
  - otherwise ASK;
  - `prompt=consent` always gives ASK;
  - an integrator `ConsentPolicy` override wins, in either direction;
  - `ConsentService.revoke(user)` and `revoke(user, client)`;
  - consent expires after 90 days.
- [X] T052 [P] [US4] Write `tests/ui/test_pages.py`, covering spec US4 scenarios 1–7:
  - the consent page lists the app name, one human-readable line per scope (from
    `describe_scopes`), the patient and the offline-access notice;
  - unticking scopes narrows the grant;
  - deny gives `access_denied` with `state`;
  - an override template directory is used first;
  - remembered consent means one redirect round-trip (SC-004);
  - a pre-authorized client skips consent;
  - the empty-grant consent page shows the translated "no data access requested" notice;
    approving yields a code whose token has an empty data scope;
  - a missing or bad CSRF token gives 403;
  - every response carries the CSP, `X-Frame-Options: DENY` and `no-store`;
  - no `<script>` appears in any page.
- [X] T053 [P] [US4] Write `tests/ui/test_i18n_theme.py`:
  - render every page with `ui_locales=x-test` and assert that every visible text node (parsed
    with `html.parser`, excluding user data) is wrapped in `⟦…⟧` (SC-011);
  - the `Accept-Language` fallback;
  - the default locale;
  - `/authorize/theme.css` emits only `--fracm-*` variables from `UiSettings.theme`;
  - the extra stylesheet link;
  - the logo and product name.
- [X] T054 [P] [US4] Write `tests/ui/test_a11y.py`, marked `a11y`. Start uvicorn on a free port
  in a thread with a demo app and in-memory storage. Use Playwright Chromium and
  `axe_playwright_python.sync_playwright.Axe` to audit the login, patient, consent and error pages
  with the `wcag2a`, `wcag2aa`, `wcag21a` and `wcag21aa` tags, and assert zero violations
  (SC-006).
- [X] T055 [US4] Implement `src/fracm/authz/consent.py` (`ConsentService`,
  `DefaultConsentPolicy`) and wire consent into `AuthorizationService` (research R10 step 9,
  `submit_consent` with the approved subset). Make T051 pass.
- [X] T056 [US4] Add the `pre_authorized` client field:
  - the `Client` model, metadata conversion (admin-only key `fracm_pre_authorized`), and
    `validate_client`;
  - the admin router: settable via PUT and PATCH;
  - registration: `fracm_pre_authorized` in RFC 7591 metadata gives `invalid_client_metadata`;
  - SQL and memory repositories.

  Update the feature 002 tests where views changed (`tests/http/test_admin_api.py`,
  `tests/http/test_registration_api.py`).
- [X] T057 [US4] Implement `src/fracm/ui/scope_text.py`, `describe_scopes(scopes, locale)`, with
  translated lines per resource scope (context, permission letters, type, wildcard wording,
  constraints listed) and per identity, launch and refresh scope. Complete the consent template
  with checkboxes, plus `theme.css` rendering, overrides and the extra stylesheet. Make T052–T054
  pass.

---

## Phase 7: User Story 5 - `private_key_jwt` and refresh tokens (Priority: P5)

**Goal**: Asymmetric client authentication with `jti` replay protection, and refresh tokens with
rotation, family revocation on reuse, and offline/online semantics (FR-015, FR-018a–e; SC-009).

**Independent Test**: `uv run pytest tests/unit/token_endpoint tests/e2e/test_refresh.py`

- [X] T058 [P] [US5] Write `tests/unit/token_endpoint/test_private_key_jwt.py`. Use RS384 and
  ES384 keys (inline JWKS and `jwks_uri` via a `JwksHost` mock) and cover every rejection path in
  research R11, each giving `invalid_client` 401:
  - wrong `client_assertion_type`;
  - `typ` not JWT; `alg` not advertised or `none`; missing `kid`;
  - `iss` ≠ `sub`; unknown, disabled, or not-`private_key_jwt` client;
  - `jku` mismatch; unknown `kid`; bad signature;
  - `aud` ≠ the token URL (a list containing it is accepted);
  - `exp` in the past; `exp` more than 300 s ahead; `iat` more than 60 s in the future; `nbf` in
    the future;
  - `jti` replay (the second use is rejected; reuse is allowed after purge plus expiry).

  Also cover success with an `aud` list.
- [X] T059 [P] [US5] Write `tests/unit/tokens/test_refresh.py`, covering FR-018a–e:
  - a refresh token is issued only when `offline_access` or `online_access` is granted and the
    capability is enabled;
  - rotation: a new token is issued and the old one fails;
  - reusing a rotated token gives `invalid_grant` and revokes the family, including the newest
    token and its access tokens;
  - subset scope via `check_refresh_scope`; broader scope gives `invalid_scope`;
  - context and `id_token` are returned again;
  - the offline absolute lifetime (90 d) and idle lifetime (30 d);
  - online families end with the session (`end_session` revokes);
  - a disabled client fails, but the family survives re-enabling;
  - client binding: another client using the token gets `invalid_grant`.
- [X] T060 [P] [US5] Write `tests/e2e/test_refresh.py` (SC-009). Each client type — public,
  symmetric basic, symmetric post, asymmetric with an inline JWKS, and asymmetric with
  `jwks_uri` — completes the code flow and two refresh cycles. A replay revokes the family. Use
  Authlib's client for one of them.
- [X] T061 [US5] Implement `private_key_jwt` in `src/fracm/token_endpoint/client_auth.py`: the
  research R11 order, using `fracm.jose.resolver.ClientKeyResolver`, joserfc decode with
  `algorithms=[header alg]` and an advertised-algorithm check, claims checks, and
  `AssertionJtiRepository.record`. Make T058 pass.
- [X] T062 [US5] Implement `src/fracm/tokens/refresh.py` and complete `TokenService.refresh`,
  `end_session` and refresh issuance in `issue_for_code`. Add the `refresh_token` grant in
  `src/fracm/token_endpoint/grants.py`. Make T059 and T060 pass.
- [X] T063 [P] [US5] Complete `tests/conformance/test_app_launch_conformance.py` with the
  `SMART-LAUNCH-*`, `RFC7523-*` and `SMART-ASYM-06..` statements (refresh binding, subset scope,
  assertion rules).

---

## Phase 8: Polish & Cross-Cutting

- [X] T064 [P] Write `tests/e2e/test_multi_instance.py`, marked postgres (SC-012). Build two
  independent apps (separate `AuthorizationServerSettings` objects, services and
  `DatabaseKeyProvider` instances) over one migrated PostgreSQL database, then:
  - alternate requests between them through every flow (standalone, EHR, refresh, rotation by
    one instance seen by the other's `/jwks`);
  - run concurrent redemption of one code, one launch and one refresh token across both apps;
    each succeeds exactly once.
- [X] T065 [P] Write `tests/security/test_authz_secrets.py` (SC-008, SC-010):
  - capture logs at DEBUG, events, reprs and raw rows (memory and PostgreSQL) during every flow;
  - no code, access token, refresh token, launch value, session id, CSRF secret or client secret
    appears in them;
  - `fracm_signing_key.encrypted_private_key` contains no PEM or DER private key bytes;
  - starting with a wrong master key fails before any request is served.
- [X] T066 [P] Write `tests/benchmarks/test_token_perf.py` (SC-005): 100 concurrent
  code-exchange requests via ASGI with pre-issued codes, asserting p95 < 100 ms. Include the
  minting benchmark.
- [X] T067 [P] Create `examples/smart_server.py`, which extends the feature 002 example with:
  - the dev authenticator from `FRACM_DEMO_USERS` (a JSON object of username → password,
    patient ids, fhirUser);
  - an in-memory `UserDirectory`;
  - `DatabaseKeyProvider` with `FRACM_MASTER_KEY`;
  - `smart_server_routers` and the lifespan key rotation.

  Add the smoke test `tests/e2e/test_smart_example.py`, marked postgres.
- [X] T068 [P] Update `README.md` with an "Authorization server" section (wiring, hooks, keys, UI
  customisation, i18n) and `CHANGELOG.md` (`fracm.keys`, `fracm.tokens`, `fracm.authz`,
  `fracm.token_endpoint`, `fracm.ui`, `fracm.server`, migrations `0003` and `0004`, and the
  client `pre_authorized` field).
- [X] T069 Run `uv run python tools/traceability.py`. Every statement in
  `tests/conformance/app_launch.toml` must be linked, and `--check` must pass.
- [X] T070 Final validation per quickstart.md:
  - ruff, format, mypy and pyright clean;
  - `uv run pytest` at 100% coverage with Docker on, on Python 3.11 and the latest;
  - `uv run pytest -m a11y --no-cov`;
  - the benchmarks;
  - `python -m fracm.db upgrade && check` against a fresh `postgres:17`;
  - `uv build`, checking that the wheel contains the templates, static files, `.po` and `.mo`
    files, and the migrations.

  Record the results in the Implementation Notes at the end of this file.

---

## Dependencies & Execution Order

| Phase | Depends on | Notes |
|---|---|---|
| Setup (T001–T006) | — | T001 comes first |
| Foundational (T007–T027) | Setup | Blocks all stories. Internal order: T008 → T010; T013 → T014 → T015; T016 → T017 → T018 → T019; T023 → T024; T025, T026 and T027 after T010 |
| US1 (T028–T042) | Foundational | The MVP |
| US2 (T043–T047) | US1 | Uses `AuthorizationService.start` and the UI |
| US3 (T048–T050) | US1 | It can run in parallel with US2 |
| US4 (T051–T057) | US1 | Consent hooks into the service and pages. It can run in parallel with US2 and US3, but edits `service.py` after them |
| US5 (T058–T063) | US1 | The token endpoint and `TokenService`. It can run in parallel with US2–US4, but the `service.py` edits are serialized |
| Polish (T064–T070) | All stories | |

```text
Setup → Foundational → US1 (MVP) ─┬─> US2 ─┐
                                   ├─> US3 ─┤
                                   ├─> US4 ─┼─> Polish
                                   └─> US5 ─┘
```

## Parallel Opportunities

- **Setup**: T002–T006 after T001.
- **Foundational**: tests T007, T009, T011, T012, T020, T021 and T022 together; T013 and T015
  together; T025, T026 and T027 together.
- **US1**: tests T028–T033 together; then T034 alongside T035–T037.
- **After US1**: US2, US3, US4 and US5 can proceed in parallel. Their test tasks are all [P]. The
  implementation edits to `src/fracm/authz/service.py` (T046, T049, T055) must be serialized.

### Example: User Story 1

```text
Task: "T028 [US1] tests/unit/authz/test_pkce.py"
Task: "T029 [US1] tests/unit/authz/test_request.py"
Task: "T030 [US1] tests/unit/token_endpoint/test_client_auth_basic.py"
Task: "T031 [US1] tests/unit/authz/test_service_standalone.py"
Task: "T032 [US1] tests/e2e/browser.py + test_standalone_flow.py"
# then: T034 ∥ (T035 → T036 → T037) → T038 → T039 → T040 → T041 → T042
```

## Implementation Strategy

- **MVP**: Setup, then Foundational, then **US1**. This gives a working standalone SMART
  authorization server with PKCE, ID tokens, and public and symmetric clients.
- **Incremental delivery**:
  1. US2: EHR launch.
  2. US3: OIDC completeness and rotation.
  3. US4: production UI and consent memory.
  4. US5: asymmetric clients and refresh tokens.
  5. Polish: multi-instance, security, benchmark, example, docs and traceability.
- **Notes**:
  - Keep the 100% branch-coverage gate green at every checkpoint.
  - Commit after each task or group, referencing the task IDs.


---

## Implementation Notes (T070, 2026-12-03)

**Final validation**

| Check | Result |
|---|---|
| ruff check / ruff format --check | clean |
| mypy (strict) / pyright (strict) | 0 issues (249 files) |
| `uv run pytest` (Python 3.15, Docker on) | 5,044 passed, 100.00% line and branch coverage |
| `uv run --python 3.11 pytest` | 5,044 passed, 100.00% coverage |
| `pytest -m a11y` (axe-core 4.14, Chromium) | 0 WCAG 2.1 A/AA violations on error, sign-in, sign-in error, patient and consent pages, in `en` and `x_test` |
| `pytest -m benchmark` | all pass; token endpoint p95 = 44 ms at 100 concurrent code exchanges (target < 100 ms) |
| `tools/traceability.py --check` | every statement in `app_launch.toml` linked |
| `tools/i18n.py --check` | catalogues current |
| Migrations | upgrade, downgrade to `0002` and back, and `check()` clean against testcontainers `postgres:17` |
| `uv build` | wheel contains templates, `fracm.css`, `.po` and compiled `.mo` catalogues, migrations and `py.typed` |

**Deviations from the plan**

- `LaunchContext` and `FhirContextItem` live in a neutral `fracm.context` module (re-exported
  from `fracm.authz`) to avoid a `tokens` and `authz` import cycle.
- Public API: `smart_server(...) -> SmartServer` (routers, `startup`, `lifespan`);
  `ui_router(authz, UiState)`; `token_router(GrantHandler, ClientAuthenticator)`;
  `SigningKey.sign` is async (signing runs in a worker thread). `contracts/python-api.md` is
  updated.
- `prompt=none select_account` gives `account_selection_required`; other combinations with
  `none` give `invalid_request`.
- `AuthorizationService(negotiation_policy=STRICT)` turns malformed or unknown scopes into
  `invalid_scope`; disallowed-but-valid scopes are still dropped.
- Error pages show a translated message for the user and the technical description separately.
- The pseudo-locale renders `lang="en-x-test"` (a valid BCP 47 tag) so accessibility checks pass.
- A refresh token is allowed for clients registered for `authorization_code` or
  `refresh_token`, since SMART apps rarely register `refresh_token` explicitly.
- 10 new tables (not 11); transactions, launches and codes also cascade on client deletion.

**Bugs found by the new tests and fixed**

- Refresh-token replay and foreign-client use revoked the family inside the unit of work and
  then raised, so the revocation was rolled back. Errors are now raised after commit.
- Key rotation could promote `next` before demoting `active`, violating the one-active-key
  index on PostgreSQL (found by the multi-instance test).
- A stale compiled `.mo` (left in the source tree by `uv sync`) won over a newer `.po`; the
  newer file now wins.
