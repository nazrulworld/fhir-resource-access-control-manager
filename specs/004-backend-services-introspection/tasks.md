---

description: "Task list for 004-backend-services-introspection"
---

# Tasks: Backend Services, Token Introspection and Revocation

**Input**: Design documents from `specs/004-backend-services-introspection/`

**Prerequisites**: plan.md, spec.md (4 stories), research.md (R1–R14), data-model.md,
contracts/http-api.md, contracts/python-api.md, quickstart.md

**Tests**: REQUIRED (Constitution III: test-first, 100% line and branch coverage; SC-007
traceability). In each story phase, write the tests first. They MUST fail before the
implementation.

**Organization**:

| Story | Topic | Priority |
|---|---|---|
| US1 | Backend service obtains a `system/` token (MVP) | P1 |
| US2 | Resource server introspects a token | P2 |
| US3 | Client revocation and administrative bulk revocation | P3 |
| US4 | Discovery and one-call wiring | P4 |

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependency on unfinished tasks).
- **[Story]**: US1–US4. Paths are relative to the repository root.

## Conventions for every task

- Follow `contracts/` exactly. Every public object gets a Google-style docstring citing
  backend-services.html, token-introspection.html, RFC 7662, RFC 7009 or RFC 8707 sections.
- `fracm.tokens`, `fracm.token_endpoint`, `fracm.resource_servers`, `fracm.introspection` and
  `fracm.revocation` (except `router.py`) MUST NOT import fastapi, starlette or sqlalchemy.
- Tokens, assertions, resource-server credentials, `jti` values and digests never appear in
  logs, events, exception messages, `repr`s or new rows (SC-008). Secret-holding dataclass
  fields use `field(repr=False)`.
- Every repository method is implemented in **both** `src/fracm/storage/memory.py` and
  `src/fracm/db/repositories/` and covered by the contract suite on both backends.
- Tie conformance tests to statements with `@pytest.mark.smart("<ID>")`.
- Errors use `TokenEndpointError` / `InvalidClient` from `fracm.authz.errors` on OAuth
  endpoints and RFC 9457 problems (`fracm.web.responses.problem_response`) on the admin API.

---

## Phase 1: Setup

- [X] T001 Add `backend_access_token_lifetime: int = Field(default=300, ge=60, le=300)` to
  `TokenSettings` in `src/fracm/config/settings.py`. Tests in
  `tests/unit/config/test_authz_settings.py`: default 300, 301 rejected, 59 rejected, 120
  accepted. *(Changed during implementation: the planned settings rule "introspection or
  revocation endpoint requires `issuer`" would have rejected valid feature 002 discovery-only
  configurations that advertise an external introspection endpoint — a breaking change. The
  requirement is enforced by `TokenInspector`'s constructor instead, like `TokenService`.)*
- [X] T002 [P] Extract `_form()`, `MAX_BODY` (32 KB) and the `FORM` content-type check from
  `src/fracm/token_endpoint/router.py` into a new `src/fracm/web/forms.py` exposing
  `async def read_form(request: Request) -> dict[str, str]` (raises
  `TokenEndpointError("invalid_request", …)` for non-form content type, body > 32 KB,
  non-UTF-8, repeated parameters). Make `token_router` use it with unchanged behaviour. Tests
  in `tests/unit/web/test_forms.py`; existing `/token` tests must stay green.
- [X] T003 [P] Add `TOKEN_INTROSPECTED = "token-introspected"`,
  `TOKEN_REVOKED = "token-revoked"` and `GRANTS_REVOKED = "grants-revoked"` to
  `AuthorizationEventType` in `src/fracm/authz/events.py` (additive; data-model.md §9). Extend
  `tests/unit/authz/test_hooks.py` (or the existing events test) to assert the values.
- [X] T004 [P] Create the conformance catalogue `tests/conformance/backend_services.toml`
  (`feature = "004-backend-services-introspection"`) with statements, each with `id`, `level`,
  `section`, `text`:
  - `SMART-BACKEND-01…`: client_credentials grant; `client_assertion_type` JWT bearer;
    RS384/ES384 support; `jti` replay prevention; `exp` ≤ 5 min after `iat`; `aud` = token URL;
    access token lifetime ≤ 5 min (SHOULD); no refresh token; `invalid_client` for bad
    assertions; scope required; `system/` scopes; backend services register a public key
    (asymmetric client authentication only, FR-002).
  - `SMART-INTROSPECT-01…`: `active`, `scope`, `client_id`, `exp` in active responses;
    `patient`/`encounter`/`fhirContext` when context present; `fhirUser` when granted;
    `iss`/`sub` when identity granted; inactive is `{"active":false}`.
  - `RFC7662-01…`: §2.1 POST form `token` + `token_type_hint`; §2.1 caller authorization;
    §2.2 `active` required; §2.2 inactive SHOULD NOT include more; §2.3 401 for
    unauthorized; §4 no caching.
  - `RFC7009-01…`: §2.1 client authentication; refresh revocation SHOULD revoke the grant
    and its access tokens; §2.2 200 for invalid tokens; §2.1 `token_type_hint` only a hint;
    §2.1 must verify the token belongs to the requesting client.
  - `RFC8707-01…`: `resource` absolute URI; `invalid_target` for disallowed resources.

  Add `tests/conformance/test_backend_services_conformance.py` with
  `test_catalogue_is_well_formed()` (copy the pattern of
  `tests/conformance/test_app_launch_conformance.py`). Run `uv run python tools/traceability.py`
  to confirm the new feature section is generated (all MISSING at this point).

---

## Phase 2: Foundational (blocks every story)

### Storage ports, records and memory backend

- [X] T005 Add `ResourceServerRecord` (frozen, slots) to `src/fracm/storage/records.py` with
  fields `id: str`, `name: str`, `fhir_base_urls: frozenset[str]`,
  `status: Literal["active", "disabled"]`, `credential_digest: bytes` (`repr=False`),
  `created_at`, `updated_at: datetime`, `version: int`, `previous_digest: bytes | None = None`
  (`repr=False`), `previous_valid_until: datetime | None = None`. Export it in `__all__`.
- [X] T006 Extend `src/fracm/storage/ports.py` exactly as data-model.md §7:
  - `AccessTokenRepository`: `inspect(jti) -> tuple[AccessTokenRecord, bool] | None` (bool =
    client exists and `status == 'active'`), `revoke(jti, now) -> bool` (only if
    `revoked_at is None`), `revoke_standalone(*, user_id: str | None, client_id: str | None,
    now) -> int` (only `refresh_family_id IS NULL`, not revoked, `expires_at > now`; raise
    `ValueError` when both filters are None), `list_standalone_active(*, user_id, client_id,
    now) -> list[AccessTokenRecord]`.
  - `RefreshTokenRepository`: `inspect(digest) -> tuple[RefreshTokenRecord, RefreshFamily,
    bool] | None`, `revoke_families(*, user_id, client_id, now) -> list[UUID]` (not yet
    revoked; `ValueError` when both None), `list_active_families(*, user_id, client_id, now)
    -> list[RefreshFamily]` (not revoked, `absolute_expires_at > now`).
  - `ConsentRepository.delete_for_client(client_id) -> int`.
  - New `ResourceServerRepository` Protocol: `add(record)`, `get(id) -> record | None`,
    `list() -> list[record]` (ordered by `created_at`, `id`), `update(record, *,
    expected_version: int) -> None` (raises `fracm.storage.errors` conflict on mismatch),
    `delete(id) -> bool`, `find_by_digest(digest) -> record | None` (matches current **or**
    previous digest).
  - `UnitOfWork.resource_servers` property.
- [X] T007 Implement every T006 method in `src/fracm/storage/memory.py`. `inspect` reads the
  client status from the in-memory client store.
- [X] T008 [P] Write the contract tests (run on memory and PostgreSQL via the existing
  backend fixture) in `tests/contract/test_lifecycle_repositories.py` (access/refresh
  `inspect`, `revoke`, bulk filters by user, client, user+client, `ValueError` for no filter,
  listing excludes revoked/expired, `delete_for_client`) and
  `tests/contract/test_resource_server_repository.py` (CRUD, version conflict, digest lookup
  by current and previous digest, unique digests).

### Database

- [X] T009 Add to `src/fracm/db/tables.py`: table `fracm_resource_server` with columns
  `id text PK`, `name text not null`, `fhir_base_urls text[] not null` with
  `CheckConstraint("cardinality(fhir_base_urls) > 0")`, `status text not null` with
  `CheckConstraint("status IN ('active', 'disabled')")`, `credential_digest bytea not null
  unique`, `previous_digest bytea unique`, `previous_valid_until timestamptz`, `created_at`,
  `updated_at timestamptz not null`, `version integer not null`; and indexes
  `ix_fracm_access_token_user_id`, `ix_fracm_access_token_client_id`,
  `ix_fracm_refresh_family_user_id`, `ix_fracm_refresh_family_client_id`,
  `ix_fracm_consent_client_id`.
- [X] T010 Create `src/fracm/db/migrations/versions/0005_token_lifecycle.py` (down_revision
  `0004`) creating exactly the T009 objects; downgrade drops them. Extend
  `tests/unit/db/test_migrations.py` so upgrade → downgrade → upgrade and `alembic check` pass.
- [X] T011 Implement the T006 methods with SQLAlchemy Core in
  `src/fracm/db/repositories/tokens.py` (`inspect` uses one `SELECT … LEFT JOIN fracm_client`;
  revocations use `UPDATE … WHERE revoked_at IS NULL … RETURNING`), `src/fracm/db/repositories/authz.py`
  (`delete_for_client`), a new `src/fracm/db/repositories/resource_servers.py`, and wire
  `resource_servers` in `src/fracm/db/repositories/uow.py`; re-export from
  `src/fracm/db/repositories/__init__.py`. T008 must pass on PostgreSQL.

### Token inspection (shared by US2 and US3)

- [X] T012 [P] Write `tests/unit/tokens/test_inspection.py` first (it MUST fail before T013): for access tokens — valid
  active; expired; revoked; disabled client; deleted client; foreign `iss`; unknown `kid`;
  retired key (removed from `public_keys()`); bad signature; `typ` `JWT` (ID token) → `None`;
  malformed; > 8 KB → `None`; for refresh tokens — active; rotated; idle-expired;
  absolute-expired; family revoked; disabled client; `expires_at()` = min(idle, absolute);
  hint ordering (`refresh_token` hint on an access token still finds it; unknown hint
  ignored); key-set cache rebuilt only when the published `kid` tuple changes.
- [X] T013 Implement `src/fracm/tokens/inspection.py` per research R7 and data-model.md §4:
  `TokenTypeHint`, `InspectedAccessToken`, `InspectedRefreshToken` (with `is_active(now)`,
  `expires_at()`), `InspectedToken`, `TokenInspector(settings, keys, sessions, clock)` with
  `inspect(token, *, hint)`. Shape dispatch: exactly two dots → access first; otherwise refresh
  first; hint reorders. Access: `jws.extract_compact` header, require `typ` `at+jwt`
  (case-insensitive), `kid` in `KeyProvider.public_keys()`, verify with
  `jwt.decode(..., algorithms=["RS256"])`, `iss == settings.issuer`, `jti` string, then
  `uow.access_tokens.inspect(jti)`. Refresh: `token_digest()` →
  `uow.refresh_tokens.inspect()`. Cache the imported `KeySet` keyed by `tuple(kid…)`. Export
  from `src/fracm/tokens/__init__.py`.
- [X] T014 Add `revoke_access_token(jti) -> bool` and `revoke_grant(family_id) -> bool`
  (family + `access_tokens.revoke_by_family` in one unit of work, reusing `_revoke_family`) to
  `TokenService` in `src/fracm/tokens/service.py`. Tests in
  `tests/unit/tokens/test_service_revoke.py` (true on first call, false on repeat; family
  revocation ends every access token of the family and no other).
- [X] T015 [P] Add `"introspection"`, `"revocation"` and `"resource_servers"` to the pure
  package list in `tests/architecture/test_layering.py` (tests will skip empty packages until
  they exist; confirm `_modules` returns `[]` for missing packages).

**Checkpoint**: storage, migration and `TokenInspector` are green on both backends.

---

## Phase 3: User Story 1 - A backend service obtains a system-level access token (Priority: P1) 🎯 MVP

**Goal**: `grant_type=client_credentials` with `private_key_jwt` returns a ≤ 300 s `system/`
access token bound to one FHIR server.

**Independent test**: register a backend client with an inline JWKS, request
`system/Observation.rs`, validate the token against `/jwks` and discovery
(quickstart scenarios 1–2).

### Tests (write first)

- [X] T016 [P] [US1] `tests/unit/token_endpoint/test_client_credentials.py`, one test per
  branch of research R3–R5:
  - disabled → `unsupported_grant_type`; client without the grant → `unauthorized_client`;
    client not `private_key_jwt` → `unauthorized_client`;
  - audience: one candidate and none named → used; several and none named →
    `invalid_request`; `resource` ≠ `aud` → `invalid_request`; unknown URL, URL outside
    `allowed_audiences`, endpoint without `client-confidential-asymmetric`, relative URL →
    `invalid_target`; trailing-slash variants normalise to the same endpoint;
  - scopes: missing/empty → `invalid_scope`; `system/*.rs` narrowed to the allowance
    (lenient); strict policy → `invalid_scope`; none grantable → `invalid_scope`;
    `launch`, `launch/patient`, `openid`, `fhirUser`, `profile`, `offline_access`,
    `online_access`, `patient/…`, `user/…` never granted (lenient drops, strict rejects);
    `patient/…` kept only with `allow_non_system_scopes_for_backend`; scopes negotiated
    against the chosen endpoint's `scopes_supported`.
- [X] T017 [P] [US1] `tests/unit/tokens/test_issue_for_client.py`: claims (`sub` =
  `client_id`, `aud`, `scope`, `typ` `at+jwt`, no `auth_time`/`patient`/`encounter`/`fhirUser`),
  `expires_in` = `backend_access_token_lifetime` (also when set to 120), record has
  `user_id=None`, empty context, no `code_id`/`refresh_family_id`; response has no
  `refresh_token`/`id_token`/context; `TOKEN_ISSUED` event with
  `details={"grant_type": "client_credentials", "aud": …}`.
- [X] T018 [P] [US1] `tests/e2e/test_backend_services.py` (`httpx.AsyncClient` on the e2e app
  from `tests/e2e/app.py`, extended with `backend_services_enabled=True`):
  - inline JWKS, RS384 and ES384 → 200, token verifies against `/jwks`, `expires_in` ≤ 300,
    `Cache-Control: no-store`;
  - `jwks_uri` via `httpx.MockTransport` → 200; key rotation: new `kid` found with exactly one
    refetch, repeated unknown `kid`s within `min_refetch_interval` do not refetch;
  - SC-002 table: expired, `iat` 61 s ahead, `exp` 301 s ahead, replayed `jti`, wrong `aud`,
    unknown `kid`, `alg` HS256/none, `iss` ≠ `sub`, unknown client, disabled client →
    401 `invalid_client` and no `fracm_access_token` row added;
  - clock skew: assertions with `iat` and with `nbf` 59 s in the future → 200 (edge case
    "Clock skew"), while 61 s → `invalid_client` (above);
  - request size: a `scope` string making the body just under 32 KB is processed (200 or
    `invalid_scope`, never a size error); a body over 32 KB → 400 `invalid_request` (edge
    case "Very many scopes");
  - `client_secret_post` / Basic by a backend client → `invalid_client`;
  - `@pytest.mark.smart` tags for the SMART-BACKEND and RFC8707 statements.
- [X] T019 [P] [US1] Add `test_backend_service_client_credentials` to
  `tests/e2e/test_authlib_interop.py`: Authlib `AsyncOAuth2Client` with
  `token_endpoint_auth_method=PrivateKeyJWT(token_endpoint, alg="RS384")` and
  `fetch_token(grant_type="client_credentials", scope=…)` succeeds with no fracm-specific code,
  and the token is then used: it verifies against `/jwks` with joserfc, and (once US2 is done,
  T032) introspects as `active: true` with the expected `scope` and `client_id` (SC-001).

### Implementation

- [X] T020 [US1] Implement `TokenService.issue_for_client(client, *, aud, scopes, syntax=None)`
  in `src/fracm/tokens/service.py` per research R6 (lifetime from
  `settings.tokens.backend_access_token_lifetime`, `sub = client_id`, record with
  `user_id=None`). T017 passes.
- [X] T021 [US1] Create `src/fracm/token_endpoint/client_credentials.py` with
  `ClientCredentialsGrant(settings, tokens, negotiation_policy, events, clock)`: ordered checks
  of research R3, `_select_audience()` (R4, using `settings.endpoint_for` and
  `settings.effective_capabilities`), `_backend_filter()` (R5, pure function), negotiation via
  `fracm.scopes.negotiate(..., options=NegotiationOptions(policy=…))` mapping
  `InvalidScopeError` to `invalid_scope`, then `issue_for_client` and `dispatch()` of
  `TOKEN_ISSUED`. Raise `TokenEndpointError("invalid_target", …)` (default status 400;
  `TokenEndpointError` does not restrict error codes). Export from `src/fracm/token_endpoint/__init__.py`. T016 passes.
- [X] T022 [US1] Extend `GrantHandler.__init__` in `src/fracm/token_endpoint/grants.py` with
  `client_credentials: ClientCredentialsGrant | None = None` and dispatch
  `GrantType.CLIENT_CREDENTIALS` to it (None → `unsupported_grant_type`).
- [X] T023 [US1] Wire the grant in `smart_server()` in `src/fracm/server.py`: new
  `negotiation_policy` kwarg passed to both `AuthorizationService` and
  `ClientCredentialsGrant`; build the grant only when `settings.backend_services_enabled`.
  Extend `tests/unit/test_server.py`. T018 and T019 pass.

**Checkpoint**: US1 is fully functional — a SMART backend client gets tokens end to end.

---

## Phase 4: User Story 2 - A resource server introspects a token (Priority: P2)

**Goal**: registered resource servers call `POST {introspection_endpoint}` and receive the
RFC 7662 answer, limited to their own FHIR servers.

**Independent test**: introspect tokens from standalone, EHR, refresh and backend flows, plus
revoked, expired and unknown tokens (quickstart scenario 3).

### Tests (write first)

- [X] T024 [P] [US2] `tests/unit/resource_servers/test_service.py`: register returns an
  `frs_` + 43-char credential once and stores only `token_digest`; name 1–200 chars;
  `fhir_base_urls` non-empty, normalised, each a configured endpoint
  (`unknown-fhir-base-url`, `empty-fhir-base-urls`); update with version conflict;
  rotate with grace 0, default 24 h and 30 days (`invalid-grace` above 2 592 000 s or below 0);
  second rotation drops the older previous credential; `authenticate()` accepts Basic
  `id:credential` and Bearer `credential`, accepts the previous credential only while
  `now < previous_valid_until`, rejects disabled servers, deleted servers, Basic id mismatch,
  malformed Basic, other schemes and `None`; `repr` of `IssuedCredential` hides the
  credential.
- [X] T025 [P] [US2] `tests/unit/introspection/test_service.py`: response mapping of
  data-model.md §5 for a standalone token with `patient`, `encounter`, `fhirContext`,
  `need_patient_banner` and `fhirUser` (and without `fhirUser` when the scope lacks it), a
  backend token (`sub` = `client_id`, no context), a refresh token (no `token_type`, `exp` =
  min(idle, absolute), `sub` = user); audience outside the caller's `fhir_base_urls` →
  inactive; every inactive reason → `to_body() == b'{"active":false}'`; `TOKEN_INTROSPECTED`
  event (`client_id` `""` when inactive) and no dispatch when there are no listeners.
- [X] T026 [P] [US2] `tests/e2e/test_introspection.py`: introspect tokens obtained through the
  standalone, EHR launch, refresh and backend flows and compare with the token responses;
  revoked (via `TokenService.revoke_access_token`), expired (clock advance), unknown,
  malformed, disabled client, foreign audience → byte-identical bodies and headers (SC-005);
  no auth, wrong credential, ordinary client's Basic secret, client assertion, disabled
  resource server → 401 `invalid_client` with `WWW-Authenticate: Basic realm="introspect"`
  even when the body is not a form; authenticated but missing `token`, repeated parameters or
  JSON body → 400 `invalid_request`; `Cache-Control: no-store` and `Pragma: no-cache` on every
  response; `@pytest.mark.smart` tags for SMART-INTROSPECT and RFC7662.
- [X] T027 [P] [US2] `tests/http/test_admin_resource_servers.py`: every route of
  contracts/http-api.md "Resource servers" — 201 with credential once, list/get never show
  credential or digest, `If-Match` required on PATCH (412 on mismatch), rotate returns a new
  credential and `previous_valid_until`, disable/enable, delete 204, 404 problems, 422
  problems, and 401/403 from the `AdminAuthorizer`.

### Implementation

- [X] T028 [US2] Create `src/fracm/resource_servers/` (`__init__.py`, `model.py`
  with `ResourceServerStatus`, `ResourceServer`, `ResourceServerDraft`, `IssuedCredential`;
  `credentials.py` with `generate_credential()` → `"frs_" + secrets.token_urlsafe(32)`,
  `generate_id()` → `"rs_" + secrets.token_urlsafe(16)` and the Basic/Bearer parser;
  `errors.py` with `ResourceServerNotFound`, `ResourceServerValidationError(code)`,
  `ResourceServerConflict`, `ResourceServerAuthenticationError`, all `FracmError`;
  `service.py` with `ResourceServerService` and the `ResourceServerAuthenticator` Protocol).
  Compare the Basic id with `hmac.compare_digest`. T024 passes.
- [X] T029 [US2] Create `src/fracm/introspection/result.py` (`IntrospectionResult`,
  `INACTIVE_BODY: Final = b'{"active":false}'`, `INACTIVE`) and
  `src/fracm/introspection/service.py` (`IntrospectionService.introspect(token, *, hint,
  caller)`: inspect → `is_active(now)` → audience binding → build claims per data-model.md §5
  using `GrantContext.from_json(...).launch.to_token_response()` and the `fhirUser` rule →
  event). Export from `src/fracm/introspection/__init__.py`. T025 passes.
- [X] T030 [US2] Create `src/fracm/introspection/router.py` with
  `introspection_router(service, authenticator, *, path="/introspect")`: authenticate from the
  `Authorization` header **before** reading the body; on failure return 401
  `{"error":"invalid_client"}` with `WWW-Authenticate: Basic realm="introspect"`; then
  `read_form()` (T002), require `token`, call the service, return
  `Response(content=result.to_body(), media_type="application/json",
  headers=no_store_headers())`.
- [X] T031 [US2] Add the resource-server admin routes in a new
  `src/fracm/admin/resource_servers.py` (`add_resource_server_routes(router, service,
  principal)`), the views `ResourceServerView`, `ResourceServerCreate`,
  `ResourceServerPatch`, `ResourceServerIssued`, `RotateCredentialRequest` (`grace_seconds:
  int = Field(86400, ge=0, le=2592000)`) in `src/fracm/admin/schemas.py`, and the
  `resource_servers: ResourceServerService | None = None` kwarg to `admin_router()` in
  `src/fracm/admin/router.py`. Map errors in `_guard`. T027 passes.
- [X] T032 [US2] Wire introspection in `smart_server()` (`src/fracm/server.py`): build a
  `TokenInspector` (stored as `SmartServer.inspector`) always; when
  `settings.introspection_endpoint` is set, use the `resource_servers` kwarg or build a
  `ResourceServerService`, set `SmartServer.resource_servers`, and mount
  `introspection_router` at the endpoint's path. Extend `tests/unit/test_server.py`. T026
  passes.

**Checkpoint**: US1 and US2 work independently; introspection reflects revocations done
through `TokenService`.

---

## Phase 5: User Story 3 - A client revokes its tokens (Priority: P3)

**Goal**: RFC 7009 revocation for clients, and administrative listing and bulk revocation of
grants.

**Independent test**: issue tokens, revoke them, confirm refresh fails and inspection/
introspection report them inactive (quickstart scenarios 4–5).

### Tests (write first)

- [X] T033 [P] [US3] `tests/unit/revocation/test_service.py`: own refresh token → family and
  its access tokens revoked; already-rotated refresh token of the same client → family
  revoked; own access token → only that token; other client's token, unknown, expired,
  already revoked, ID token, authorization-code string → no change and no exception;
  wrong/missing hint still found; `TOKEN_REVOKED` event only when something changed, with
  `kind` and `by: "client"`.
- [X] T034 [P] [US3] `tests/unit/revocation/test_grants.py`: `GrantFilter` accepts exactly
  `{grant_id}`, `{user_id}`, `{user_id, client_id}`, `{client_id}` and raises
  `InvalidGrantFilter` otherwise; grant ids `f.<uuid>` / `t.<jti>` round-trip, malformed →
  `GrantNotFound`; `list_grants` returns active families (`offline`/`online`) and standalone
  tokens (`access`, `backend`) with no token values; revoke by user, by client, by
  user+client, by single family, by single token — counts, cascades to access tokens, consent
  deletion per data-model.md §6 step 4, already-revoked → 0; `GRANTS_REVOKED` event.
- [X] T035 [P] [US3] `tests/e2e/test_revocation.py`: US3-1 … US3-6 over HTTP — refresh
  revocation makes `grant_type=refresh_token` fail with `invalid_grant` and introspection
  report every access token of the grant inactive; access revocation leaves the refresh token
  working; public client by `client_id`; symmetric client by Basic and post;
  `private_key_jwt` backend client revoking its token; failed authentication → 401
  `invalid_client` (+ `WWW-Authenticate` for Basic); missing `token` → 400; valid, foreign,
  unknown and already revoked tokens give byte-identical 200 responses with empty body and
  `Cache-Control: no-store` (SC-006); `@pytest.mark.smart` tags for RFC7009.
- [X] T036 [P] [US3] `tests/http/test_admin_grants.py`: `GET /grants?user_id=` (400 without
  `user_id`), `POST /grants/revoke` for each filter (400 `invalid-revocation-filter`, 404
  `grant-not-found`), consent removed so the next authorization asks again, tokens inactive at
  introspection immediately, and 401/403 without administrator authorization with nothing
  revoked (US3-7, US3-8, SC-008a).

### Implementation

- [X] T037 [US3] Create `src/fracm/revocation/service.py` with
  `RevocationService(inspector, tokens, events, clock).revoke(token, *, hint, client)` per
  research R10 (ownership check on `record.client_id` / `family.client_id`; activity not
  required). Create `src/fracm/revocation/errors.py` (`InvalidGrantFilter`, `GrantNotFound`).
  T033 passes.
- [X] T038 [US3] Create `src/fracm/revocation/grants.py` with `GrantView`, `GrantFilter` and
  `GrantAdministration(sessions, events, clock)` (`list_grants`, `revoke(filter, *, actor)`
  running data-model.md §6 bulk steps 1–4 in one unit of work). Export everything from
  `src/fracm/revocation/__init__.py`. T034 passes.
- [X] T039 [US3] Create `src/fracm/revocation/router.py` with
  `revocation_router(service, client_auth, *, path="/revoke")`: `read_form()`,
  `ClientAuthenticator.authenticate(form, authorization)`, require `token`, call the service,
  return `Response(status_code=200, headers=no_store_headers())`; map `TokenEndpointError` /
  `InvalidClient` exactly like `token_router._error`.
- [X] T040 [US3] Add grant admin routes in a new `src/fracm/admin/grants.py`
  (`GET /grants`, `POST /grants/revoke`), schemas `GrantViewModel`, `GrantRevokeRequest`,
  `GrantRevokeResponse` in `src/fracm/admin/schemas.py`, and the
  `grants: GrantAdministration | None = None` kwarg in `src/fracm/admin/router.py`. The
  `actor` comes from the `AdminPrincipal`. T036 passes.
- [X] T041 [US3] Wire revocation in `smart_server()` (`src/fracm/server.py`): always build
  `RevocationService` and `GrantAdministration` (`SmartServer.revocation`,
  `SmartServer.grants`); mount `revocation_router` at the path of
  `settings.revocation_endpoint` when set, sharing the token endpoint's
  `ClientAuthenticator`. Extend `tests/unit/test_server.py`. T035 passes.

**Checkpoint**: US1–US3 work; revocation is visible to introspection at once.

---

## Phase 6: User Story 4 - Discovery and trust (Priority: P4)

**Goal**: discovery advertises exactly what is enabled and served.

**Independent test**: fetch discovery with each feature on and off (quickstart scenario 6).

- [X] T042 [P] [US4] Extend `tests/conformance/test_discovery_conformance.py` and
  `tests/unit/discovery/test_document.py`: with backend services enabled →
  `client_credentials` in `grant_types_supported`, `private_key_jwt` with `RS384` and `ES384`,
  `client-confidential-asymmetric` capability, configured `system/` scopes; disabled → no
  `client_credentials`; `introspection_endpoint` / `revocation_endpoint` present exactly when
  set (US4-1, US4-2).
- [X] T043 [US4] Add `tests/e2e/test_discovery_wiring.py`: an app built with `smart_server()`
  serves `POST` at every URL that discovery advertises (`token_endpoint`,
  `introspection_endpoint`, `revocation_endpoint`) and returns 404/405 for a non-advertised
  one (FR-020, FR-021). Fix `src/fracm/discovery/document.py` or `src/fracm/server.py` only if a
  test fails.
- [X] T044 [US4] Document individual mounting (`introspection_router`, `revocation_router`,
  `GrantHandler(client_credentials=…)`) and the rule "set the URL only when you mount the
  router" in the module docstring of `src/fracm/server.py` and in `README.md`.

**Checkpoint**: all four stories complete.

---

## Phase 7: Polish & Cross-Cutting

- [X] T045 [P] Extend `tests/e2e/test_multi_instance.py` (`postgres` marker): revocation through
  instance A → introspection on instance B reports inactive immediately (SC-004); admin
  revoke-by-user on A → all of that user's tokens inactive on B (SC-008a); the same client
  assertion presented concurrently to A and B succeeds exactly once.
- [X] T046 [P] Create `tests/security/test_lifecycle_leakage.py` following
  `tests/security/test_secret_leakage.py`: run backend issuance, introspection, client and
  admin revocation, resource-server registration and rotation with `caplog` at DEBUG and a
  recording event listener; assert that no access token, refresh token, assertion,
  `frs_` credential, `jti`, or hex/base64 digest appears in logs, events, exception strings,
  `repr`s or any row of `fracm_resource_server` other than the digest columns (SC-008).
- [ ] T047 [P] Create `tests/benchmarks/test_introspection_perf.py` (`benchmark` and
  `postgres` markers): 200 concurrent introspections of active tokens through the ASGI app
  against PostgreSQL; assert p95 < 50 ms (SC-003). Record the measured value in the
  implementation notes.
- [X] T048 [P] Update `examples/smart_server.py`: `backend_services_enabled=True`,
  `introspection_endpoint`, `revocation_endpoint`, mount the admin router with
  `resource_servers=` and `grants=`, and print a demo resource-server credential at startup
  (clearly marked demo-only). Extend `tests/http/test_example_app.py` to cover the new routes.
- [X] T049 [P] Update `CHANGELOG.md` (*Added*: client credentials grant, introspection,
  revocation, resource-server registry, grant administration, `backend_access_token_lifetime`,
  migration 0005) and `README.md` (feature list and a backend-services example).
- [X] T050 Add `@pytest.mark.smart` tags until every statement in
  `tests/conformance/backend_services.toml` is linked to a passing test — including tagging the
  existing `BACKEND_REQUIRES_ASYMMETRIC` case in `tests/unit/clients/test_validation.py` with
  the FR-002 "public key" SMART-BACKEND statement; run
  `uv run python tools/traceability.py` to regenerate
  `specs/004-backend-services-introspection/traceability.md` and
  `uv run python tools/traceability.py --check` (SC-007).
- [X] T051 Run every quality gate and scenario in `quickstart.md` (ruff, ruff format, mypy,
  pyright, pytest with 100% coverage, `python -m fracm.db check`, benchmark, traceability) and
  append an "Implementation Notes" section to this file with the results.

---

## Dependencies & Execution Order

| Phase | Depends on | Notes |
|---|---|---|
| Setup (T001–T004) | — | All four can run in parallel except T001, which T013 and T020 need |
| Foundational (T005–T015) | Setup | Blocks all stories. Order: T005 → T006 → T007 → T008; T006 → T009 → T010 → T011; T012 → T013 after T007 (test first); T014 after T007; T015 any time |
| US1 (T016–T023) | Foundational | MVP. Does not need `TokenInspector` |
| US2 (T024–T032) | Foundational (T013) | Independent of US1, but its e2e test (T026) introspects a backend token, so run it after T023 or skip that case until then |
| US3 (T037–T041) | Foundational (T013, T014) | Independent of US2 for the service; the e2e test (T035) checks introspection, so run it after T032 |
| US4 (T042–T044) | US1, US2, US3 | Verifies wiring of all three |
| Polish (T045–T051) | All stories | |

```text
Setup → Foundational ─┬─> US1 (MVP) ─┐
                      ├─> US2 ───────┼─> US4 ─> Polish
                      └─> US3 ───────┘
```

`src/fracm/server.py` is edited by T023, T032 and T041, `src/fracm/admin/router.py` and
`src/fracm/admin/schemas.py` by T031 and T040, and `src/fracm/tokens/service.py` by T014 and
T020: serialize those tasks.

## Parallel Opportunities

- **Setup**: T002, T003, T004 together (T001 alongside, different file).
- **Foundational**: T008, T012 and T015 together once T006/T007 are done; T009–T011 alongside
  T013.
- **US1**: T016–T019 together; then T020 → T021 → T022 → T023.
- **US2**: T024–T027 together; then T028 ∥ T029, then T030, T031, T032.
- **US3**: T033–T036 together; then T037 ∥ T038, then T039, T040, T041.
- **Across stories**: after Foundational, US1, US2 and US3 can be developed in parallel; only
  the shared-file edits listed above must be serialized.
- **Polish**: T045–T049 together.

### Example: User Story 1

```text
Task: "T016 [US1] tests/unit/token_endpoint/test_client_credentials.py"
Task: "T017 [US1] tests/unit/tokens/test_issue_for_client.py"
Task: "T018 [US1] tests/e2e/test_backend_services.py"
Task: "T019 [US1] tests/e2e/test_authlib_interop.py (backend case)"
# then: T020 → T021 → T022 → T023
```

### Example: User Story 2

```text
Task: "T024 [US2] tests/unit/resource_servers/test_service.py"
Task: "T025 [US2] tests/unit/introspection/test_service.py"
Task: "T026 [US2] tests/e2e/test_introspection.py"
Task: "T027 [US2] tests/http/test_admin_resource_servers.py"
# then: (T028 ∥ T029) → T030 → T031 → T032
```

## Implementation Strategy

- **MVP**: Setup, Foundational, then **US1**. This gives SMART backend services: bulk-data and
  integration clients can obtain `system/` tokens.
- **Incremental delivery**:
  1. US2: resource servers can introspect (immediate revocation becomes observable).
  2. US3: clients and administrators can revoke.
  3. US4: discovery and wiring verified end to end.
  4. Polish: multi-instance, leakage, benchmark, example, docs, traceability.
- **Notes**:
  - Keep the 100% branch-coverage gate green at every checkpoint.
  - Commit after each task or logical group, referencing the task IDs.


---

## Implementation Notes (T051, 2026-12-03)

**Final validation**

| Check | Result |
|---|---|
| ruff check / ruff format --check | clean |
| mypy --strict / pyright strict | clean (294 source files) |
| pytest (default run, incl. PostgreSQL) | 5182 passed, 100% line and branch coverage |
| `alembic check` / migration round trip 0005 ↔ 0004 | clean |
| `tools/traceability.py --check` | every statement of all features linked; 004: 32/32 |
| `pytest -m benchmark` | 8 passed, 1 skipped (opt-in SC-003 test, below) |

**SC-003: measured against uvicorn workers (decision of 2026-12-03, option 1); not yet verified
(T047 left open).** The single-process measurement was replaced by
`test_sc003_200_concurrent_requests_to_uvicorn_workers`: uvicorn with several worker processes
over PostgreSQL (`tests/benchmarks/introspection_app.py`), driven over HTTP by a multi-process
load generator that opens its keep-alive connections first (`tests/benchmarks/load.py`). It
asserts p95 < 50 ms and reports a `/jwks` baseline (no database) under the same load. It runs
only with `FRACM_BENCH_SC003=1`, because it needs a host where the load generator does not share
CPUs with the server.

Measured on the development machine (12 cores, macOS, PostgreSQL in Docker Desktop):

| Measurement | p95 |
|---|---|
| One request, sequential (in-memory / PostgreSQL) | 0.3-0.4 ms / 3.7-5.0 ms |
| 200 concurrent, one process (PostgreSQL), superseded | 190-232 ms |
| 200 concurrent, 6 uvicorn workers + 4 load processes: `/jwks` baseline | 68 ms |
| 200 concurrent, 6 uvicorn workers + 4 load processes: introspection | 475 ms (p50 250 ms) |

The baseline alone exceeds 50 ms, so this machine cannot validate SC-003 in either direction: the
load generator, the workers and the Docker VM share the same cores, and macOS caps the listen
queue at 128 (`kern.ipc.somaxconn`). Next step: run the opt-in test on a Linux host with
PostgreSQL outside Docker Desktop and the load generator on separate CPUs. If it still fails
there, the measured gap is database round trips: each introspection opens two units of work
(resource-server authentication, then the token lookup), each with a pool pre-ping, BEGIN, query
and COMMIT; merging them into one is the first optimisation to try.

**Deviations from the task text**

- T001: the planned settings rule "introspection/revocation endpoint requires `issuer`" would
  reject valid feature 002 discovery-only configurations (an external introspection endpoint),
  a breaking change. `TokenInspector` enforces `issuer` instead (research R13, data-model §1).
- T013: the token's shape (two dots = JWS) decides its type, so `token_type_hint` is accepted but
  never needed; a wrong hint still finds the token (research R7).
- T021: the existing `STRICT` negotiation policy does not reject narrowing by the client's
  allowance; for backend services strict mode now rejects any dropped or narrowed scope, as US1-3
  requires. Bulk revocation counts only live grants (expired families are not revoked again).
- T040: a single `t.<jti>` grant id must name an access token without a refresh family; tokens of
  a family are revoked through their family (`f.<uuid>`).
- T048: the example does not print a resource-server credential at startup (Constitution V
  forbids logging secrets); it documents `POST /admin/resource-servers`, which returns it once.
- T050: the traceability tool reads decorators only, so the FR-002 registration rule is linked
  through a dedicated conformance test instead of a `pytest.param` mark.
- `fracm.admin._http` holds the problem-response helpers formerly private to `admin/router.py`,
  so the new route modules can share them without a circular import.
- The introspection benchmarks use no async fixtures: the session-scoped async engine pool keeps
  anyio's runner alive and broke the existing `test_mint_access_token` benchmark when run after
  it.

