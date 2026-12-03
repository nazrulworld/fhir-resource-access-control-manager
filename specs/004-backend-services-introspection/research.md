# Research: Backend Services, Token Introspection and Revocation

**Feature**: 004-backend-services-introspection | **Date**: 2026-12-03

These decisions build on features 001 (scopes), 002 (config, clients, jose, db) and 003 (keys,
tokens, token endpoint, storage). They reuse that code wherever possible; the existing pieces
are named so that tasks can extend them rather than duplicate them.

What already exists and is reused unchanged:

| Existing piece | Used for |
|---|---|
| `AuthorizationServerSettings.backend_services_enabled`, `introspection_endpoint`, `revocation_endpoint`, `allow_non_system_scopes_for_backend` | Feature switches and URLs |
| `grant_types_supported()` adds `client_credentials` when backend services are enabled; `discovery/document.py` already emits `introspection_endpoint` / `revocation_endpoint` when set | US4 discovery |
| `clients/validation.py` codes `backend-requires-asymmetric`, `backend-scope-not-system` | FR-002 and FR-004 at registration |
| `PrivateKeyJwtVerifier` (R11 of 003: alg, `kid`, `jku`, `aud`, `exp` horizon, 60 s skew, `jti` table) | FR-002, SC-002 |
| `ClientKeyResolver` + `JwksFetcher` (one refetch on unknown `kid`, `min_refetch_interval`) | Key rotation edge case, no fetch storm |
| `ClientAuthenticator` | Client authentication at `/revoke` (FR-013) |
| `mint_access_token`, `AccessTokenRecord`, `KeyProvider.public_keys()` | FR-006, FR-010 |
| `TokenService._revoke_family`, `revoke_by_family`, `ConsentRepository.delete` | FR-014, FR-018a |

## R1. Dependencies

**Decision**: no new runtime or test dependencies.

**Rationale**: joserfc verifies our own RS256 tokens; the hashing helpers in
`fracm.clients.secrets` cover credential digests; Authlib (already a test dependency since 003)
provides the independent client for SC-001 (`AsyncOAuth2Client` with `PrivateKeyJWT` auth and
the `client_credentials` grant).

**Alternatives considered**: a separate RFC 7662 client library for tests. Rejected: httpx
plus the RFC is enough, and Authlib already covers the interoperability need.

## R2. Package layout

| Subpackage / module | Responsibility | Framework-free? |
|---|---|---|
| `fracm.tokens.inspection` (new module) | `TokenInspector`: identifies a presented token string as one of *our* access tokens (verified JWT + record) or refresh tokens (digest lookup), and evaluates whether it is active. Shared by introspection and revocation | yes |
| `fracm.tokens.service` (extended) | `issue_for_client()` (backend tokens), `revoke_access_token()`, `revoke_grant()` | yes |
| `fracm.token_endpoint.client_credentials` (new) | `ClientCredentialsGrant`: audience selection (FR-004a), scope negotiation (FR-003/004), dispatch from `GrantHandler` | yes |
| `fracm.resource_servers` (new) | `ResourceServer` model, `ResourceServerService` (register, rotate credential, disable, verify), credential format | yes |
| `fracm.introspection` (new) | `IntrospectionService` (authenticate the resource server, inspect, build the RFC 7662 response), `introspection_router` | yes, except `router.py` |
| `fracm.revocation` (new) | `RevocationService` (RFC 7009 client revocation) and `GrantAdministration` (list and bulk-revoke grants), `revocation_router` | yes, except `router.py` |
| `fracm.admin` (extended) | Optional resource-server and grant routes in new modules `admin/resource_servers.py` and `admin/grants.py`; `admin_router()` gains optional keyword arguments | web layer |

- `introspection`, `revocation` and `resource_servers` are added to the architecture test's
  list of pure packages.
- **Why `TokenInspector` lives in `fracm.tokens`**: the later guard feature needs the same
  "is this our token and is it active" logic without HTTP.

**Alternatives considered**: one `fracm.lifecycle` package for both endpoints. Rejected: the two
endpoints have different callers (resource servers vs. clients) and authentication, and
integrators may mount only one (FR-021).

## R3. Client credentials grant flow

**Decision**: `GrantHandler.handle()` dispatches `grant_type=client_credentials` to
`ClientCredentialsGrant.handle(form, client)`, which runs these checks in order:

1. `settings.backend_services_enabled` is false → `unsupported_grant_type` (US1-7).
2. `GrantType.CLIENT_CREDENTIALS not in client.grant_types` → `unauthorized_client` (US1-6).
3. `client.token_endpoint_auth_method is not PRIVATE_KEY_JWT` → `unauthorized_client`.
   Registration already prevents this; the check is defence in depth for FR-002, so a secret
   can never obtain a backend token even if stored data is inconsistent.
4. Audience selection (R4).
5. `scope` missing or empty → `invalid_scope` (edge case).
6. Scope negotiation (R5).
7. `TokenService.issue_for_client()` (R6).

Client authentication itself happens before the grant in `ClientAuthenticator`, which already
routes `client_assertion` to `PrivateKeyJwtVerifier`; every assertion failure is
`invalid_client` with 401 (SC-002). No change is needed there.

**Alternatives considered**: a separate `/token` router for backend services. Rejected: the IG
uses the same token endpoint, and discovery advertises one `token_endpoint`.

## R4. Audience selection (FR-004a, RFC 8707)

**Decision**:

- Read `resource` (RFC 8707 §2) and `aud` from the form. Each is normalised with
  `settings.endpoint_for()`. If both are present and normalise to different endpoints →
  `invalid_request`. Repeated `resource` values are already rejected by the form parser
  (one token = one audience).
- **Candidates** are the configured endpoints whose effective capabilities include
  `client-confidential-asymmetric`, intersected with `client.allowed_audiences` (empty means
  every endpoint, as in FR-034 of 002).
- Named endpoint that is not configured, not a candidate, or not an absolute URL →
  `invalid_target` (RFC 8707 §2, HTTP 400).
- Nothing named: exactly one candidate → use it; otherwise → `invalid_request`
  ("resource is required when the client may access several FHIR servers").

**Rationale**: matches the clarification; `invalid_target` is the RFC 8707 error for a
resource the client may not access.

## R5. Scope negotiation for backend services (FR-003, FR-004)

**Decision**:

1. `negotiate(scope, allowed=client.allowed_scopes, supported=endpoint.scopes_supported,
   options=NegotiationOptions(policy=<server policy>))`. The policy is the same
   `negotiation_policy` that `AuthorizationService` receives (lenient by default; strict
   raises `InvalidScopeError` → `invalid_scope`).
2. **Backend filter** on the result: always drop `launch`, `launch/*`, `openid`, `fhirUser`,
   `profile`, `offline_access` and `online_access`; drop `patient/` and `user/` resource scopes
   unless `allow_non_system_scopes_for_backend` is set. Under the strict policy any such drop
   is `invalid_scope`; under lenient they are silently removed (US1-8).
3. Empty result → `invalid_scope` (US1-4).

The filter is a small pure function in `client_credentials.py` with one test per scope family.
Registration (002) already keeps non-system scopes out of a backend client's allowance, so in
practice step 1 removes them; step 2 guards the opt-in case and unrecognized forms.

**Alternatives considered**: a `ScopePolicy` hook call. Rejected: `ScopePolicy` is defined in
terms of an `AuthenticatedUser`, and there is no user. Integrators restrict backend clients
through their registered allowance.

## R6. Backend-service tokens (FR-005, FR-006)

**Decision**: `TokenService.issue_for_client(client, *, aud, scopes, syntax)`:

- mints through `mint_access_token` with `sub = client_id`, no `auth_time`, `patient`,
  `encounter` or `fhirUser` (RFC 9068 §2.2: for client credentials `sub` is the client);
- lifetime is the new `TokenSettings.backend_access_token_lifetime` (default 300,
  `ge=60, le=300`) — Constitution V ceiling enforced by the settings model;
- stores an `AccessTokenRecord` with `user_id=None`, empty `context`, no `code_id`, no
  `refresh_family_id`;
- returns `IssuedTokens` with an empty `LaunchContext`, no refresh or ID token;
- dispatches an `AuthorizationEvent(TOKEN_ISSUED, details={"grant_type": "client_credentials",
  "aud": …})`.

## R7. Token inspection (shared by introspection and revocation)

**Decision**: `TokenInspector.inspect(token, *, hint) -> InspectedToken | None`, where
`InspectedToken` is either `InspectedAccessToken(record, claims, client_active)` or
`InspectedRefreshToken(token_record, family, client_active)`.

- **Shape dispatch**: a value with exactly two dots is an access token (compact JWS), anything
  else a refresh token (`secrets.token_urlsafe(32)` never contains a dot). Because the shapes
  cannot overlap, `token_type_hint` is accepted but not needed (FR-017: a wrong or unknown hint
  still finds the token). *Refined during implementation*: the plan had the hint reorder two
  lookups; shape dispatch gives the same results with one lookup instead of two on a miss,
  which matters for SC-003. Values longer than 8 KB are treated as unknown.
- **Access token**: parse the header without trusting it; require `typ` `at+jwt` (this makes
  ID tokens non-revocable and never active, edge case); find the `kid` in
  `KeyProvider.public_keys()` (next, active, retiring — a retired key is absent, so the token
  is inactive); verify RS256 with joserfc; require `iss == settings.issuer`; read `jti`;
  load the record and the client's status in **one** query
  (`access_tokens.inspect(jti)`).
- **Refresh token**: `token_digest(value)` → `refresh_tokens.inspect(digest)` returns the token
  record, its family and the client's status in one query.
- The imported verification `KeySet` is cached in the inspector, keyed by the tuple of
  published `kid`s, so it is rebuilt only when `public_keys()` changes (the database provider
  already caches that list with its refresh interval).
- **Activity rules** (FR-010, FR-011) are evaluated in pure functions with an explicit `now`:
  - access: signature ok, `exp > now`, `record.revoked_at is None`, `client_active`;
  - refresh: `rotated_at is None`, `idle_expires_at > now`, family not revoked,
    `family.absolute_expires_at > now`, `client_active`.

`client_active` comes from a join on the client table (`status = 'active'`), so a deleted client
(no row) and a disabled client are both inactive, and re-enabling a client revives grants that
were never revoked (edge case).

**Rationale**: one shared component guarantees introspection and revocation agree on what
"our token" means; the single-query lookups keep SC-003 within budget.

**Alternatives considered**: trusting the record alone without verifying the JWT. Rejected:
FR-010 requires a valid signature with a published key, and the edge case "signing key retired"
is only detectable that way.

## R8. Introspection endpoint (FR-007 … FR-012, RFC 7662, token-introspection.html)

**Decision**:

- `POST {introspection_endpoint}`, `application/x-www-form-urlencoded`, 32 KB limit and the
  repeated-parameter check of the token endpoint (shared helper moved to
  `fracm.web.forms`).
- **Order**: authenticate the resource server first (R9); any failure → 401
  `{"error":"invalid_client"}` with `WWW-Authenticate: Basic realm="introspect"` and **no body
  parsing**, so nothing about the token can leak (US2-5, US2-6). Then validate the form
  (`token` missing, non-form body, repeated params → 400 `invalid_request`).
- **Audience binding** (FR-008a): an active token whose `aud` (access) or family `aud`
  (refresh) is not one of the resource server's `fhir_base_urls` is reported inactive.
- **Active access-token response**: `active`, `scope`, `client_id`, `exp`, `iat`, `iss`,
  `aud`, `sub`, `token_type: "Bearer"`, then the launch context from the record via
  `LaunchContext.to_token_response()` (`patient`, `encounter`, `fhirContext`,
  `need_patient_banner`, `smart_style_url`, `intent`, `tenant`, …), and `fhirUser` only when
  the granted scope contains `fhirUser` (token-introspection.html). Backend tokens therefore
  carry `sub = client_id` and no context (US2-2).
- **Active refresh-token response**: `active`, `client_id`, `scope`, `iat` (token issue),
  `exp`, `iss`, `aud`, `sub` (the user). No `token_type`, nothing about other tokens of the
  family (US2-4). `exp` is `min(idle_expires_at, family.absolute_expires_at)` — the moment the
  presented token stops working, which is the RFC 7662 meaning of `exp`; the grant cannot outlive
  it from the caller's point of view. This is our reading of "the `exp` of the grant" in US2-4.
- **Inactive response**: a module-level constant `b'{"active":false}'` returned through one
  function with fixed headers, so every inactive reason is byte-identical (SC-005).
- **Headers** on every response: `Cache-Control: no-store`, `Pragma: no-cache` (FR-012).

## R9. Resource-server registry and credentials (FR-008, FR-008a)

**Decision**:

- `ResourceServer`: `id` (`rs_` + 22 url-safe chars), `name`, `fhir_base_urls`
  (non-empty, each a configured endpoint), `status` (active/disabled), `created_at`,
  `updated_at`, `version`.
- **Credential**: `frs_` + 43 url-safe chars (256 bits from `secrets`), shown once at
  creation and rotation. Only its SHA-256 digest (`token_digest`) is stored. Two slots:
  `credential_digest` and `previous_digest` + `previous_valid_until` for rotation grace
  (default 24 h, 0 to cut over immediately; max 30 days).
- **Why SHA-256 and not Argon2id**: the credential is a 256-bit random value, so a slow hash adds
  no protection against guessing but would cost tens of milliseconds per introspection and break
  SC-003. This is the same reasoning as registration access tokens in 002. Lookup is by the
  indexed digest; the Basic-auth id is then compared with `hmac.compare_digest`.
  The digest lookup satisfies Constitution V's constant-time rule in substance: the database
  compares SHA-256 outputs, which an attacker cannot steer byte by byte, so index timing reveals
  nothing usable about the stored credential.
- **Authentication accepted** (RFC 7662 §2.1 leaves the method open):
  - `Authorization: Basic base64(id:credential)` (the common FHIR-server configuration);
  - `Authorization: Bearer <credential>`.
  Anything else, a disabled server, an expired previous credential, or an id/credential mismatch
  → 401.
- The `frs_` prefix lets secret scanners recognise leaked credentials.
- Ordinary clients are not resource servers and cannot introspect (US2-6): the registries are
  separate tables, so a client secret or assertion never authenticates here.

**Alternatives considered**:

- Making resource servers a client type in the client registry. Rejected: they have no grants,
  redirect URIs or scopes, and mixing them would let a misconfigured client introspect.
- mTLS or `private_key_jwt` for resource servers. Deferred: opaque credentials were chosen in
  clarification; the `ResourceServerAuthenticator` Protocol allows another method later.

## R10. Revocation endpoint (FR-013 … FR-018, RFC 7009)

**Decision**:

- `POST {revocation_endpoint}`, same form rules as `/token`; client authentication through
  the existing `ClientAuthenticator` (public clients by `client_id`; 401 `invalid_client`
  with `WWW-Authenticate` when Basic was used, US3-6). Disabled clients fail authentication.
- `TokenInspector.inspect()` with the hint. Then:
  - not ours / unknown / ID token / code → 200, no change (US3-4, edge case);
  - `client_id` differs from the authenticated client → 200, no change (FR-016);
  - access token → `access_tokens.revoke(jti, now)` (that token only, FR-015);
  - refresh token (even an already-rotated one of the same client's family) →
    `revoke_family` + `access_tokens.revoke_by_family` in one unit of work (FR-014).
- The response is always `200` with an empty body and `Cache-Control: no-store` for every
  token outcome (SC-006). Activity is **not** required: revoking an expired token is a
  successful no-op.
- `unsupported_token_type` is never returned (edge case).
- Event `TOKEN_REVOKED` with `details={"kind": "access"|"refresh", "by": "client"}` only when
  something was actually revoked; the event never contains the token or its digest.
- **CORS** for browser-based public apps is left to the integrator, exactly as for `/token`.

## R11. Administrative grant listing and bulk revocation (FR-018a, FR-018b, SC-008a)

**Decision**: `GrantAdministration` (framework-free) with routes added to the admin router when
`grants=` is passed to `admin_router()`:

- `GET /grants?user_id=…[&client_id=…]` → active grants of a user. A **grant** is either a
  refresh family (`kind` `offline`/`online`) or an active access token with no family (`kind`
  `access` for user tokens, `backend` for client-credentials tokens). Grant ids are opaque and
  typed: `f.<family uuid>` or `t.<jti>`. Neither is a credential. No token values or digests
  are returned.
- `POST /grants/revoke` with JSON `{"grant_id"}` **or** `{"user_id"[, "client_id"]}` **or**
  `{"client_id"}`. Any other combination → 400 problem `invalid-revocation-filter`. In a single
  unit of work it revokes matching families (+ their access tokens), standalone access tokens,
  and deletes matching consent (`consents.delete(user_id, client_id)` and a new
  `consents.delete_for_client(client_id)`). Response `{"revoked": <grants>}`.
- Behind the existing `AdminAuthorizer` (US3-8).
- Event `GRANTS_REVOKED` with `details={"by": "admin", "actor": <principal>, "user_id"?,
  "client_id"?, "count"}`.
- New indexes (migration 0005): `access_token(user_id)`, `access_token(client_id)`,
  `refresh_family(user_id)`, `refresh_family(client_id)`, `consent(client_id)` — needed for
  bulk revocation to stay fast.

**Rationale**: atomic, database-backed revocation is visible to every instance on the next
introspection (FR-018, SC-004, SC-008a) because introspection never caches records.

## R12. Events and audit (FR-019, SC-008)

**Decision**: extend `AuthorizationEventType` with `TOKEN_INTROSPECTED`, `TOKEN_REVOKED` and
`GRANTS_REVOKED`; backend issuance reuses `TOKEN_ISSUED`. Introspection events carry
`details={"resource_server_id", "active"}`, so the calling resource server is always
identified (FR-019); `client_id` is the token's client when active and the empty string
otherwise (the token's client must not be disclosed for inactive tokens). Revocation events
carry the requester (`by: "client"` with the client id, or `by: "admin"` with the `actor`), so
who revoked what is recorded in the audit trail while the records keep `revoked_at`.
Events are dispatched after commit through the existing `dispatch()` (listener errors logged,
never undone). Introspection dispatch is skipped entirely when no listener is registered, to
keep the hot path cheap.

A security test (`tests/security/test_lifecycle_leakage.py`) captures logs, events and every
stored row during all flows of this feature and asserts that no token, assertion, credential or
digest-hex appears (SC-008).

## R13. Wiring and configuration (FR-020, FR-021)

**Decision**:

- `TokenSettings.backend_access_token_lifetime` (new, default 300, `le=300`).
- `TokenInspector` raises `ConfigurationError` when `issuer` is unset (needed to verify our
  tokens), as `TokenService` already does. A settings-level rule was rejected during
  implementation: discovery-only deployments (feature 002) may advertise an *external*
  introspection or revocation endpoint without an issuer, and must stay valid.
- `smart_server()` gains `resource_servers: ResourceServerService | None` and builds one when
  `introspection_endpoint` is set; it mounts `introspection_router` when
  `introspection_endpoint` is set and `revocation_router` when `revocation_endpoint` is set.
  Discovery already emits a field exactly when its URL is configured, so advertised = served
  for one-call wiring. Integrators mounting routers individually are told in the docs to set
  the URL only when they mount the router.
- `SmartServer` exposes `resource_servers`, `inspector`, `revocation` and `grants` for the
  admin router and for the later guard feature.

## R14. Testing strategy

- **Unit**: `client_credentials` (each audience and scope branch, every error), `inspection`
  (every activity rule, hint ordering, shape dispatch, retired key, foreign issuer, ID token),
  resource-server credentials (rotation grace boundaries, disabled, mismatch), response builders
  (byte-identical inactive).
- **Contract** (memory + PostgreSQL): new repository methods — `inspect`, `revoke`, bulk
  revoke filters, grant listing, resource-server CRUD and digest lookup.
- **E2E** (`httpx.AsyncClient`): backend flow with inline JWKS and `jwks_uri` (mock transport),
  Authlib interoperability (SC-001), introspection of tokens from standalone, EHR, refresh and
  backend flows, revocation scenarios US3-1 … US3-8, two-instance revocation visibility
  (SC-004, `postgres` marker).
- **Conformance**: new catalogue `tests/conformance/backend_services.toml` with statements
  `SMART-BACKEND-*` (backend-services.html), `SMART-INTROSPECT-*`
  (token-introspection.html), `RFC7662-*`, `RFC7009-*`, `RFC8707-*` (only the parts
  implemented), checked by `tools/traceability.py` (SC-007).
- **Benchmark**: `tests/benchmarks/test_introspection_perf.py` asserts single-request latency on
  both backends, and SC-003 (p95 < 50 ms at 200 concurrent requests) against uvicorn worker
  processes over PostgreSQL, driven by a multi-process HTTP load generator
  (`tests/benchmarks/load.py`). *Decided during implementation*: a single-process ASGI
  measurement only measures one core's throughput, so SC-003 is measured against a multi-worker
  deployment. That test is opt-in (`FRACM_BENCH_SC003=1`) because it needs a host where the load
  generator does not share CPUs with the server; results are in tasks.md.
- **Security**: leakage test (R12), byte-identical inactive and revocation responses
  (SC-005, SC-006), assertion replay across two instances.
