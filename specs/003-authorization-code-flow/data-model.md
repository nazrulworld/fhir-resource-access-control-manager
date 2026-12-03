# Data Model: Authorization Code Flow, Launch, OIDC and Default UI

**Feature**: 003-authorization-code-flow | **Date**: 2026-12-03

## 1. Settings

New frozen Pydantic models. They are added to `AuthorizationServerSettings` as optional nested
sections, so feature 002 configurations stay valid.

### `TokenSettings`

| Field | Default | Rules |
|---|---|---|
| `access_token_lifetime` | 3600 s | 60–86400 |
| `id_token_lifetime` | 300 s | 60–3600 |
| `code_lifetime` | 60 s | 10–60. It can be set lower but never above 60 (FR-013) |
| `offline_refresh_lifetime` | 90 days | absolute lifetime |
| `offline_refresh_idle` | 30 days | must not exceed the absolute lifetime |
| `access_token_alg` | `"RS256"` | One of the `KeyProvider`'s algorithms |
| `assertion_max_lifetime` | 300 s | `private_key_jwt` `exp` horizon (fixed by the IG; may only be lowered) |

### `SessionSettings`

| Field | Default |
|---|---|
| `idle_timeout` | 30 minutes |
| `absolute_timeout` | 12 hours |
| `transaction_lifetime` | 10 minutes |
| `launch_lifetime` | 5 minutes |
| `consent_lifetime` | 90 days |
| `cookie_secure` | True (forced False only with `allow_http_loopback`) |

### `KeySettings`

| Field | Default | Rules |
|---|---|---|
| `rotation_interval` | 90 days | |
| `rsa_bits` | 3072 | ≥ 3072 |
| `master_keys` | — | `Mapping[str, SecretStr]`: id → base64 of 32 bytes. Required by `DatabaseKeyProvider` |
| `active_master_key_id` | — | Must be a key of `master_keys` |

### `UiSettings`

| Field | Default |
|---|---|
| `default_locale` | `"en"` |
| `locales` | `("en",)` |
| `product_name` | `"fracm"` |
| `logo_url` | None |
| `theme` | `Mapping[str, str]`: CSS custom properties `--fracm-*` only |
| `extra_stylesheet` | None |
| `template_dirs` | `()`: searched before the built-in templates |
| `allow_insecure_dev_authenticator` | False |

### Discovery additions (feature 002 builder)

`authorize-post` is added to `capabilities`, and `authorization_response_iss_parameter_supported:
true` is emitted when the authorization endpoint is configured.

## 2. Domain objects (frozen dataclasses)

### `AuthorizationRequest`

The validated parameters: `client_id`, `redirect_uri`, `state`, `aud` (normalised), `scope_raw`,
`code_challenge`, `nonce`, `prompt: frozenset[Prompt]`, `max_age`, `login_hint`, `launch`,
`ui_locales`, and `response_mode` (only `query`).

### `LaunchContext`

| Field | Type |
|---|---|
| `patient` | `str \| None` (a FHIR id) |
| `encounter` | `str \| None` |
| `fhir_context` | `tuple[FhirContextItem, ...]` |
| `need_patient_banner` | `bool \| None` |
| `smart_style_url` | `str \| None` |
| `intent` | `str \| None` |
| `tenant` | `str \| None` |
| `extensions` | `Mapping[str, JsonValue]` |

### `FhirContextItem`

`reference`, `canonical`, `identifier`, `type` and `role`. At least one of `reference`,
`canonical` or `identifier` is required. `role`, when present, is a non-empty URI. `reference`
has the form `Type/id`.

### `AuthenticatedUser`

`id` (stable; becomes `sub`), `auth_time`, `display_name`, `amr: tuple[str, ...]`,
`is_patient_of: str | None` (the user's own Patient id, if the user is a patient), and
`fhir_user: str | None` (an optional shortcut; otherwise `UserDirectory` is asked).

### Other domain objects

| Object | Fields |
|---|---|
| `PatientSummary` | `id`, `display_name`, `birth_date` (optional), `identifier` (optional) |
| `EncounterSummary` | `id`, `display` |
| `ConsentDecision` | `outcome` (`ASK`, `APPROVE`, `DENY`), `scope_override: ScopeSet \| None` |
| `IssuedTokens` | `access_token`, `expires_in`, `scope`, `refresh_token`, `id_token`, `context: LaunchContext` |
| `AuthorizationEvent` | `type` (`started`, `consent-given`, `consent-denied`, `code-issued`, `code-exchanged`, `code-replayed`, `token-issued`, `refresh-rotated`, `refresh-replayed`), `client_id`, `user_id`, `occurred_at`, `details` (no secrets) |

## 3. Persistence

There are two migrations: `0003_client_pre_authorized` and `0004_authorization`. All tables are
prefixed `fracm_`, all timestamps are `timestamptz`, and every digest is a SHA-256 `bytea`.

### `fracm_client` (alter)

| Column | Notes |
|---|---|
| `pre_authorized boolean NOT NULL DEFAULT false` | FR-025a |

### `fracm_signing_key`

| Column | Type | Notes |
|---|---|---|
| `kid` | text PK | RFC 7638 thumbprint |
| `alg` | text | `RS256` |
| `status` | text | CHECK in `next`, `active`, `retiring`, `retired` |
| `public_jwk` | jsonb | bare public JWK |
| `encrypted_private_key` | bytea | AES-256-GCM ciphertext followed by the tag |
| `nonce` | bytea | 12 bytes |
| `master_key_id` | text | |
| `created_at`, `activated_at`, `demoted_at`, `retire_after` | timestamptz | |

A partial unique index on `status` WHERE `status = 'active'` guarantees exactly one active key.

### `fracm_auth_session`

| Column | Type | Notes |
|---|---|---|
| `id` | uuid PK | |
| `session_digest` | bytea unique | |
| `user_id` | text | |
| `auth_time` | timestamptz | |
| `amr` | text[] | |
| `created_at` | timestamptz | |
| `last_seen` | timestamptz | |
| `idle_expires_at` | timestamptz | |
| `expires_at` | timestamptz | |
| `ended_at` | timestamptz null | |

### `fracm_authorization_transaction`

| Column | Type | Notes |
|---|---|---|
| `id` | uuid PK | |
| `browser_digest` | bytea | the transaction cookie |
| `client_id` | text FK, ON DELETE CASCADE | |
| `request` | jsonb | the validated `AuthorizationRequest` |
| `granted_scopes` | text null | |
| `context` | jsonb null | |
| `user_id` | text null | |
| `session_id` | uuid null | |
| `status` | text | `pending`, `authenticated`, `context-ready`, `completed`, `denied` |
| `created_at` | timestamptz | |
| `expires_at` | timestamptz | |

### `fracm_launch`

| Column | Type | Notes |
|---|---|---|
| `id` | uuid PK | |
| `launch_digest` | bytea unique | |
| `client_id` | text FK, ON DELETE CASCADE | |
| `user_id` | text null | |
| `context` | jsonb | |
| `created_at` | timestamptz | |
| `expires_at` | timestamptz | |
| `used_at` | timestamptz null | |

### `fracm_authorization_code`

| Column | Type | Notes |
|---|---|---|
| `id` | uuid PK | |
| `code_digest` | bytea unique | |
| `client_id` | text FK, ON DELETE CASCADE | |
| `redirect_uri` | text | |
| `code_challenge` | text | |
| `aud` | text | |
| `scopes` | text | |
| `requested_syntax` | text | |
| `context` | jsonb | |
| `user_id` | text | |
| `session_id` | uuid | |
| `auth_time` | timestamptz | |
| `nonce` | text null | |
| `created_at` | timestamptz | |
| `expires_at` | timestamptz | |
| `used_at` | timestamptz null | |

### `fracm_access_token`

| Column | Type | Notes |
|---|---|---|
| `jti` | text PK | |
| `client_id` | text | |
| `user_id` | text null | |
| `aud` | text | |
| `scopes` | text | |
| `context` | jsonb | |
| `issued_at` | timestamptz | |
| `expires_at` | timestamptz | |
| `revoked_at` | timestamptz null | |
| `code_id` | uuid null | |
| `refresh_family_id` | uuid null | |

Indexes: `(code_id)`, `(refresh_family_id)` and `(expires_at)`, the last for purging.

### `fracm_refresh_family`

| Column | Type | Notes |
|---|---|---|
| `id` | uuid PK | |
| `client_id` | text | |
| `user_id` | text | |
| `aud` | text | |
| `scopes` | text | |
| `requested_syntax` | text | |
| `context` | jsonb | |
| `kind` | text | `offline` or `online` |
| `session_id` | uuid null | |
| `code_id` | uuid | |
| `auth_time` | timestamptz | |
| `nonce` | text null | |
| `created_at` | timestamptz | |
| `absolute_expires_at` | timestamptz | |
| `revoked_at` | timestamptz null | |

### `fracm_refresh_token`

| Column | Type | Notes |
|---|---|---|
| `token_digest` | bytea PK | |
| `family_id` | uuid FK, ON DELETE CASCADE | |
| `issued_at` | timestamptz | |
| `idle_expires_at` | timestamptz | |
| `rotated_at` | timestamptz null | |

### `fracm_client_assertion_jti`

| Column | Type | Notes |
|---|---|---|
| `client_id` | text | |
| `jti` | text | |
| `expires_at` | timestamptz | |

Primary key: `(client_id, jti)`.

### `fracm_consent`

| Column | Type | Notes |
|---|---|---|
| `user_id` | text | |
| `client_id` | text FK, ON DELETE CASCADE | |
| `scopes` | text | canonical |
| `granted_at` | timestamptz | |
| `expires_at` | timestamptz | |

Primary key: `(user_id, client_id)`.

## 4. State transitions

```text
Transaction: pending ──login──▶ authenticated ──context──▶ context-ready ──consent/approve──▶ completed
                 │                     │                         └──deny──▶ denied
                 └────────── expires (10 min) / any error ─────────────────▶ (deleted)

Launch: issued ──consume (atomic, once)──▶ used        issued ──expires──▶ (purged)

Code:   issued ──redeem (atomic, once, ≤60 s)──▶ used ──redeem again──▶ replay ⇒ revoke tokens(code_id) + families(code_id)

Refresh token: current ──rotate──▶ rotated (+ new current)
               rotated ──presented again──▶ family revoked (all tokens of family invalid)
               family: active ──revoke / absolute expiry / online session end──▶ revoked

Signing key:   next ──rotate──▶ active ──rotate──▶ retiring ──retire_after passes──▶ retired (unpublished)
```

## 5. Atomic operations (multi-instance, SC-012)

| Operation | Statement shape |
|---|---|
| Consume launch | `UPDATE fracm_launch SET used_at=:now WHERE launch_digest=:d AND used_at IS NULL AND expires_at>:now RETURNING …` |
| Redeem code | Same pattern on `fracm_authorization_code`. If 0 rows, `SELECT` to tell replay from not-found |
| Rotate refresh | `UPDATE fracm_refresh_token SET rotated_at=:now WHERE token_digest=:d AND rotated_at IS NULL AND idle_expires_at>:now RETURNING family_id`. If 0 rows and the digest exists with `rotated_at` set, revoke the family |
| Record `jti` | `INSERT … ON CONFLICT DO NOTHING RETURNING 1`. No row means replay |
| Rotate signing key | `pg_advisory_xact_lock(<fracm key rotation>)`, then state updates |
