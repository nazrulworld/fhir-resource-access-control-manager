# Research: Authorization Code Flow with PKCE, EHR & Standalone Launch, OIDC and Default UI

**Feature**: 003-authorization-code-flow | **Date**: 2026-12-03

These decisions build on feature 001 (scopes) and feature 002 (config, clients, jose, db). PyPI
versions were checked on 2026-12-03.

## R1. New dependencies

| Package | Version | License | Scope | Why |
|---|---|---|---|---|
| jinja2 | ≥3.1.6 | BSD-3 | runtime | Server-rendered, overridable templates (FR-024). FastAPI's `Jinja2Templates` wraps it |
| babel | ≥2.19 | BSD-3 | runtime | gettext catalogues and `Accept-Language` / `ui_locales` negotiation (FR-024a). The pure-Python runtime is `babel.support.Translations`. `.po` files are compiled to `.mo` at build time with a hatch build hook |
| python-multipart | ≥0.0.34 | Apache-2.0 | runtime | Form parsing for `POST /authorize`, the UI forms and `POST /token` |
| playwright | ≥1.65 | Apache-2.0 | test | Real-browser accessibility audit (SC-006), marked `a11y` |
| axe-playwright-python | ≥0.1.10 | Wrapper: MIT (bundled LICENSE, verified 2026-12-03); bundled axe-core 4.14.1: MPL-2.0. Test-only | test | Runs axe-core WCAG 2.1 AA rules. Test-only, so MPL-2.0 does not affect Apache-2.0 distribution |

- **No new JOSE or crypto libraries.** joserfc and cryptography (feature 002) cover RS256
  signing, RSA key generation and AES-256-GCM.
- **No session or cookie library.** Session identifiers are opaque random values that map to
  database rows (R6). No cookie signing is needed.

## R2. Package layout (new subpackages)

| Subpackage | Responsibility | Framework-free? |
|---|---|---|
| `fracm.storage` | `UnitOfWork`, `SessionProvider`, `Clock`, every repository Protocol (moved from `fracm.clients.ports`, which re-exports them), the storage record types, and the in-memory backend | yes |
| `fracm.keys` | `KeyProvider` Protocol, built-in `DatabaseKeyProvider` (encrypted, rotating), `StaticKeyProvider` (PEM/JWK supplied by the integrator), JWKS document, `jwks_router` | yes, except `router.py` |
| `fracm.tokens` | Access-token minting (RFC 9068 JWT), ID-token minting, token records, refresh-token families, `TokenService` | yes |
| `fracm.authz` | Authorization request parsing and validation, transactions, launch registry, code issuance, consent, hooks (Protocols), `AuthorizationService`, events | yes |
| `fracm.token_endpoint` | Client authentication (none, secret basic/post, `private_key_jwt`), grant handlers (`authorization_code`, `refresh_token`), `/token` router | yes, except `router.py` |
| `fracm.ui` | Jinja2 environment, templates, static CSS, translation catalogues, locale negotiation, CSRF, security headers, `ui_router` | no (web layer) |

- **Layering.** The architecture test from feature 002 is extended to cover these packages: only
  `router.py` modules and `fracm.ui` may import FastAPI or Starlette.
- **Why `token_endpoint` and `tokens` are separate.** Feature 004 (backend services,
  introspection, revocation) reuses `tokens` without the HTTP layer.

## R3. Access-token and ID-token format and signing algorithm

This settles the item deferred from clarify.

- **Decision**: Both access tokens and ID tokens are JWS-signed with **RS256**, using the active
  key from the `KeyProvider`.
- **Rationale**:
  - OIDC Core and the SMART IG require RS256 for ID tokens (*app-launch.html*, OpenID section).
  - One algorithm and one key set keep `jwks_uri` simple.
  - RS256 has the widest support among resource servers.
- **Future option**: `KeyProvider` can expose further algorithms (ES256, PS256) through
  `TokenSettings.access_token_alg`.
- **Access token header**: `typ: at+jwt` (RFC 9068 §2.1).
- **Access token claims**:
  - `iss`, `sub` (the user id, or the client id when no user), `aud` (the FHIR base URL),
    `client_id`, `scope`, `iat`, `exp`, `jti`, `auth_time`;
  - `patient` and `encounter` when present;
  - `fhirUser` when granted.

  The full `fhirContext` stays only in the token response and the token record (to keep tokens
  small). Feature 004's introspection returns it.
- **ID token claims**: `iss`, `sub`, `aud` (the client id), `exp` (default 5 minutes), `iat`,
  `auth_time`, `nonce`, `fhirUser`, `at_hash` (OIDC §3.1.3.6) and `azp`.

## R4. The built-in key provider (FR-020a/b, clarification Q2)

- **Key type**: RSA-3072 (≥3072 per FR-020b), generated with `cryptography`. `kid` is the RFC
  7638 JWK thumbprint.
- **Encryption at rest**:
  - The private key PKCS#8 DER is encrypted with **AES-256-GCM** (`cryptography` AESGCM).
  - Nonce: 96 random bits.
  - AAD: `kid || master_key_id`, which binds the ciphertext to its row.
  - Master keys: `KeyEncryptionSettings.master_keys: Mapping[str, SecretStr]` maps a master-key
    id to a base64 32-byte key, with an `active_master_key_id`. This allows master-key rotation:
    old keys decrypt, the new key encrypts, and `rewrap()` re-encrypts.
- **States**:
  - `next`: pre-published, for caches.
  - `active`: exactly one.
  - `retiring`: published, not used to sign.
  - `retired`: unpublished.
- **Rotation**:
  - `rotate()` promotes `next` to `active` (or generates one), moves `active` to `retiring`, and
    generates a new `next`.
  - A retiring key stays published until `retired_at = demoted_at + max(token lifetimes) +
    clock skew`.
  - `ensure_current()` runs at startup and on a timer. Under a database advisory lock it rotates
    when `active.created_at + rotation_interval` has passed, which keeps it multi-instance safe
    (clarification: multi-instance).
- **Fail closed**: at startup, every published key is decrypted. Any failure raises
  `KeyProviderError`, so the application cannot start (SC-010).
- **Pre-publishing**: publishing the `next` key before promotion avoids the gap where a resource
  server caches the old JWKS and then meets a token signed with an unknown key.

## R5. PKCE, codes, launches and tokens at rest

- **PKCE**:
  - Verifier: 43–128 characters from `[A-Za-z0-9-._~]`.
  - Challenge: 43 characters base64url, with no padding.
  - Check: `base64url(sha256(verifier)) == challenge`, compared in constant time.
  - Only `S256` is accepted.
- **Generated credentials**: codes, launch values, refresh tokens, transaction ids, session ids
  and CSRF secrets are produced by `secrets.token_urlsafe(32)` and stored as **SHA-256 digests**.
  This is consistent with feature 002 R5: they are 256-bit random values that need indexed
  lookup.
- **Access tokens**: only the `jti` and metadata are stored, never the JWT.
- **Single use** is enforced by conditional updates:
  - `UPDATE … SET used_at = now WHERE digest = :d AND used_at IS NULL AND expires_at > now`, with
    a row-count check;
  - the same pattern for launches and refresh rotation.

  This is atomic across instances (SC-012).
- **Code replay** (FR-016): if a redeem attempt finds `used_at` already set, every token record
  with `code_id = …` and its refresh family are revoked in the same transaction, and the result
  is `invalid_grant`.
- **`jti` replay for client assertions**: a `fracm_client_assertion_jti(client_id, jti,
  expires_at)` table with primary key `(client_id, jti)`. An insert conflict means a replay. Rows
  are purged after `expires_at`.

## R6. Sessions, transactions, CSRF and cookies (FR-022, FR-026, multi-instance)

- **Authorization session**:
  - A database row: `session_digest`, `user_id`, `auth_time`, `last_seen`, `expires_at`,
    `idle_expires_at`, `amr`, `acr`.
  - Cookie: `__Host-fracm_session` with `Secure`, `HttpOnly`, `SameSite=Lax` and `Path=/`.
    `Lax` is required because the top-level GET from the app's redirect must carry the cookie.
    When `allow_http_loopback` is set for development, the cookie is named `fracm_session` and
    is not `Secure`.
- **Transaction**:
  - Created on a valid `/authorize`; it holds every validated parameter.
  - Referenced by an opaque `tx` id in a hidden form field and in the URLs of later steps
    (login, pick, consent).
  - Expires after 10 minutes.
  - Bound to the browser through a `__Host-fracm_tx` cookie that carries a digest. Concurrent
    tabs each get their own transaction.
- **CSRF**: a per-transaction token, `HMAC-SHA256(server_secret, tx_id || form_name)`, verified
  in constant time on every POST. A missing or bad token gives 403 with an error page.
- **Security headers** on every UI response:
  - `Content-Security-Policy: default-src 'none'; style-src 'self'; img-src 'self' data:;
    form-action 'self' <registered redirect origins>; frame-ancestors 'none'; base-uri 'none'`;
  - `X-Frame-Options: DENY`;
  - `Referrer-Policy: no-referrer`;
  - `Cache-Control: no-store`.

  `form-action` must allow the client's redirect origin because the final redirect follows a
  form POST.
- **`online_access`**: the refresh family records `session_id`. Ending a session revokes the
  family. A refresh checks that the session is active.

## R7. Integrator hooks (Protocols in `fracm.authz.hooks`)

| Hook | Signature (async) | Default |
|---|---|---|
| `UserAuthenticator` | `login_form_fields(login_hint=, current_user=)` (sync), `authenticate(form, request=) -> AuthenticatedUser \| LoginFailure`, `lookup(user_id) -> AuthenticatedUser \| None` (for existing sessions; fracm owns the session cookie) | none (required) |
| `UserDirectory` | `fhir_user(user, aud=)`, `search_patients(user, query, aud=)`, `can_access_patient(user, patient_id, aud=)`, `encounters(user, patient_id, aud=)` | none (required) |
| `ConsentPolicy` | `decide(user=, client=, scopes=, remembered=) -> ConsentDecision` (`ASK` / `APPROVE` / `DENY`, with an optional `scope_override`) | `DefaultConsentPolicy`: remembered consent covering the request gives APPROVE; otherwise ASK. US4 adds pre-authorized clients |
| `LaunchAuthorizer` | `authorize(user=, client_id=, launch_user_id=, context=) -> bool`: may this signed-in user use this EHR launch? | `SameUserLaunchAuthorizer`: unbound launches, or launches bound to this user |
| `ScopePolicy` | `allowed(user=, client=, requested=) -> ScopeSet` (narrow only; intersected with the request) | `IdentityScopePolicy` |

- **Development authenticator**: `DevUserAuthenticator(users: Mapping[str, DevUser])`.
  - Passwords are hashed with Argon2id.
  - It raises at construction unless `allow_insecure_dev_authenticator=True` and the issuer is
    loopback (FR-022).

## R8. Launch creation (FR-008)

- **In-process API**: `LaunchService.create(client_id, context, *, user_id=None, ttl=300) ->
  IssuedLaunch(value, expires_at)`.
- **HTTP**: `launch_router(service, *, authorize: AdminAuthorizer)`, a protected
  `POST /launches`. It is optional, because EHRs usually call fracm in-process or over a
  back-channel.
- **Validation**:
  - `fhirContext` items per FR-012, enforced with a Pydantic model `FhirContextItem`;
  - `smart_style_url` must be https;
  - `intent` and `tenant` are free strings of at most 256 characters;
  - extension keys must be absolute URIs or start with `__` (scopes-and-launch-context.html,
    extensions).

## R9. Consent memory (FR-025, FR-025a)

- **Table**: `fracm_consent(user_id, client_id, scopes text (canonical), granted_at,
  expires_at)`, with primary key `(user_id, client_id)`. The latest consent replaces the
  previous one.
- **Coverage**: the stored `ScopeSet.covers(requested_granted)` from feature 001 decides whether
  remembered consent covers a request.
- **Revocation**: `ConsentService.revoke(user_id, client_id=None)`.
- **Pre-authorization**: a new client field, `pre_authorized: bool`. It is added with migration
  `0003`, settable through admin `PUT/PATCH`, and rejected in dynamic registration
  (`invalid_client_metadata`). It is serialised as `fracm_pre_authorized` in admin views only.

## R10. Authorization request processing order (FR-002…FR-007, Edge Cases)

1. Parse GET query or POST form. Reject duplicate parameters, and reject request bodies over
   32 KB with 413.
2. `client_id` → `ClientService.get_active` (feature 002). Failure → error **page** (no
   redirect).
3. `redirect_uri` exact match (it may be omitted only when exactly one URI is registered).
   Failure → error page.
4. From here on, errors **redirect** with `error`, `error_description`, `state` and `iss`
   (RFC 9207):
   - `response_type == code`;
   - `state` present;
   - `code_challenge` and `code_challenge_method == S256`;
   - `aud` (or `resource`) maps to a configured endpoint and is in the client's allowed
     audiences;
   - `launch` / `launch` scope consistency;
   - `prompt` and `max_age` well-formed;
   - `nonce` at most 256 characters.
5. Create the transaction, then resolve the session against `prompt` and `max_age`:
   - `prompt=none` with no session → `login_required`;
   - `prompt=none` when consent is needed → `consent_required`;
   - `prompt=none` when an account must be selected → `account_selection_required`;
   - `prompt=select_account` with a session → show the sign-in page with the "continue as" and
     "use another account" choices (`UserAuthenticator.login_form_fields(current_user=…)`);
     choosing another account ends the current session first.
6. For an EHR launch, consume the launch: atomic, client and user binding, expiry.
7. Negotiate scope (feature 001) with the client's allowed scopes, the endpoint's
   `scopes_supported`, and `ScopePolicy`.
8. Establish context: patient picker or encounter resolver as needed. A `patient/` grant with no
   patient → `access_denied`.
9. Apply the consent policy (ASK → consent page; DENY → `access_denied`).
10. Issue the code, then redirect with `code`, `state` and `iss`.

## R11. Token endpoint (FR-014…FR-018e)

- **Content type**: `application/x-www-form-urlencoded` only. Other types get 400
  `invalid_request`.
- **Client authentication**:
  - Exactly one method per request. Mixing methods, for example Basic plus `client_assertion`,
    gives `invalid_request`.
  - The method must equal the client's registered `token_endpoint_auth_method`, otherwise
    `invalid_client` (401, with `WWW-Authenticate: Basic` when Basic was attempted).
  - `private_key_jwt` checks, in order:
    1. `client_assertion_type` is the JWT-bearer URN.
    2. Read the unverified header: `typ=JWT`, `alg` advertised, `kid` present.
    3. Read the unverified `iss` and `sub`: they are equal and name an active client registered
       for `private_key_jwt`.
    4. Resolve the key with `ClientKeyResolver` (feature 002), passing `jku`.
    5. Verify the signature with joserfc, restricted to `alg`.
    6. Check claims: `aud` equals the token endpoint URL (exact, or in the list); `exp` is in
       the future and at most 300 s ahead; `iat` (if present) is at most 60 s in the future;
       `nbf` holds.
    7. Insert the `jti` into the replay table; a conflict means `invalid_client`.
- **Grants**: `authorization_code` and `refresh_token`. Anything else gives
  `unsupported_grant_type`.
- **Response**: JSON, `Cache-Control: no-store` and `Pragma: no-cache`. The `scope` value uses
  the client's request syntax (v1 or v2), per feature 001 FR-017.
- **Errors**: RFC 6749 §5.2 JSON via `fracm.web.oauth_error_response`.

## R12. Internationalisation and theming (FR-024a/b, SC-011)

- **Catalogues**: `fracm/ui/locales/<lang>/LC_MESSAGES/fracm.po`. English (`en`) ships, plus a
  pseudo-locale `x-test` that wraps every string as `⟦…⟧`, used by the SC-011 test.
- **Compilation**: `.mo` files are compiled by a hatch build hook (`babel.messages.mofile`).
  In a development checkout, missing `.mo` files are compiled **once at startup**.
- **Loading (Constitution V)**: every template is compiled, and every catalogue loaded, once at
  application startup (`UiRuntime.load`, run in a worker thread). Serving a request never
  touches the file system.
- **CPU-heavy work**: RSA key generation, private-key decryption, signing and Argon2 all run in
  `anyio.to_thread.run_sync`.
- **Template translation**: Jinja2's `i18n` extension. There is one preloaded environment per
  locale, each with its translations installed once, so concurrent renders never share state.
- **Catalogue maintenance**: `tools/i18n.py` extracts messages from the templates and from
  `fracm.i18n.N_(...)` markers and writes the `en` and `x_test` catalogues; a test fails when
  they are stale.
- **Scope descriptions**: built from feature 001's `ResourceScope`, using translated templates
  per permission (`c` "create", `r` "read", and so on) and per context, with resource type names
  shown as-is. Wildcards read "all your health records".
- **Locale negotiation**: `ui_locales` (space-separated), then `Accept-Language`, then
  `UiSettings.default_locale`, using `babel.Locale.negotiate`.
- **Theming**:
  - `/ui/static/fracm.css` defines CSS custom properties: `--fracm-color-primary`, `--fracm-bg`,
    `--fracm-font`, and so on.
  - `UiSettings.theme` (CSS variable overrides, product name, logo URL) is rendered into a small
    inline-free `/ui/theme.css`. This avoids inline styles and stays CSP-safe.
  - Integrators can also supply an extra stylesheet URL and a template directory, which is
    searched first through a Jinja2 `ChoiceLoader`.

## R13. Testing strategy

| Layer | Approach |
|---|---|
| Unit | Request validation, PKCE, `private_key_jwt` verification (every rejection path), token minting and claims, refresh rotation and family revocation, key provider (encrypt, decrypt, rotate, fail-closed, rewrap), consent coverage, scope descriptions, locale negotiation |
| Contract | The storage suite (memory and PostgreSQL), extended to sessions, transactions, launches, codes, token records, refresh families, the `jti` table, consents and keys, including concurrency tests (one success out of N) |
| End-to-end | `httpx` ASGI tests driving the browser flow: follow redirects, parse forms, carry cookies. Standalone, EHR, `prompt` variants, consent subset, deny, replay. Plus a **standard client library** test (SC-001) using **Authlib's** OAuth2 client (`AsyncOAuth2Client` with PKCE, test-only dependency) and a third-party ID-token validation |
| Multi-instance (SC-012) | Two independent app instances sharing one PostgreSQL database, with requests alternated between them |
| Accessibility (SC-006) | Playwright with axe-core against the rendered pages (marker `a11y`, runs in CI with a Chromium install step), plus an HTML test that pages carry no `<script>` |
| i18n (SC-011) | Render every page in `x-test` and assert that every visible text node is wrapped |
| Performance (SC-005) | Token exchange benchmark at 100 concurrent requests, p95 under 100 ms |
| Conformance | New catalogue `tests/conformance/app_launch.toml` (`SMART-LAUNCH-*`, `RFC7636-*`, `OIDC-*`, `RFC9207-*`) |

- **Added test-only dependencies**: `authlib` (BSD-3; client side only, to prove interoperability)
  and `playwright` with `axe-playwright-python`.
