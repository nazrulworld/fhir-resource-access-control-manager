# Data Model: SMART Discovery & Client Registry with Dynamic Registration

**Feature**: 002-discovery-client-registry | **Date**: 2026-12-02

## 1. Configuration (in memory, validated at startup)

### `Capability` (StrEnum, SMART v2.2.0 conformance.html)

| Group | Members |
|---|---|
| Launch modes | `launch-ehr`, `launch-standalone`, `authorize-post` |
| Client types | `client-public`, `client-confidential-symmetric`, `client-confidential-asymmetric` |
| Single sign-on | `sso-openid-connect` |
| Launch context | `context-banner`, `context-style` (EXP), `context-ehr-patient`, `context-ehr-encounter`, `context-standalone-patient`, `context-standalone-encounter` |
| Permissions | `permission-offline`, `permission-online` (EXP), `permission-patient`, `permission-user`, `permission-v1`, `permission-v2` |
| Other | `smart-app-state` (EXP) |

Extension capabilities must be absolute URIs.

### `AuthorizationServerSettings` (frozen)

| Field | Type | Rules |
|---|---|---|
| `issuer` | `AnyHttpsUrl \| None` | Required if any endpoint enables `sso-openid-connect` |
| `authorization_endpoint` | `AnyHttpsUrl \| None` | Required if any endpoint enables `launch-ehr` or `launch-standalone` |
| `token_endpoint` | `AnyHttpsUrl` | Required |
| `jwks_uri` | `AnyHttpsUrl \| None` | Required with `sso-openid-connect` |
| `registration_endpoint`, `introspection_endpoint`, `revocation_endpoint`, `management_endpoint` | `AnyHttpsUrl \| None` | Omitted from discovery when `None`. `registration_endpoint` is required iff `registration.enabled` |
| `backend_services_enabled` | `bool` (default `False`) | Adds `client_credentials`. Requires `client-confidential-asymmetric` on at least one endpoint |
| `token_endpoint_auth_signing_alg_values_supported` | `tuple[str, ...]` (default `("RS384", "ES384")`) | Must include RS384 or ES384 if asymmetric auth is enabled. Allowed values are RS256/384/512, PS256/384/512, ES256/384/512 |
| `extra_grant_types`, `extra_auth_methods` | `tuple[str, ...]` | Additive only (FR-008) |
| `response_types_supported` | `tuple[str, ...]` (default `("code",)`) | |
| `discovery_max_age` | `int` seconds (default 3600) | ≥ 0 |
| `endpoints` | `tuple[FhirEndpointSettings, ...]` | ≥ 1. `base_url` values must be unique after normalisation (FR-035) |
| `registration` | `RegistrationSettings` | See below |
| `jwks_fetch` | `JwksFetchSettings` | See R6 defaults |

### `FhirEndpointSettings` (frozen)

| Field | Type | Rules |
|---|---|---|
| `base_url` | `AnyHttpsUrl` | Normalised: scheme and host lowercase, no trailing slash, no query or fragment |
| `capabilities` | `frozenset[Capability \| URI]` | The SMART capability-set rules are checked: client-type, launch and context prerequisites |
| `scopes_supported` | `ScopeSet \| None` | Parsed with feature 001. Invalid scopes are a configuration error |
| `fhir_version` | `FhirVersion` (default `R4`) | |
| `user_access_brand_bundle`, `user_access_brand_identifier` | optional | Advertised only when configured |
| `associated_endpoints` | `tuple[AssociatedEndpoint, ...]` | EXP. Each has `url` and `capabilities` |
| `extensions` | `Mapping[str, JsonValue]` | Keys must not collide with standard fields |

Derived properties (read-only):
- `grant_types_supported`, sorted, is the union of:
  - `authorization_code` iff `launch-ehr` or `launch-standalone` is enabled;
  - `refresh_token` iff `permission-offline` or `permission-online` is enabled;
  - `client_credentials` iff `backend_services_enabled`;
  - `extra_grant_types`;
- `token_endpoint_auth_methods_supported`
  (`client-public` → `none`, symmetric → `client_secret_basic`, asymmetric → `private_key_jwt`,
  plus any extras);
- `code_challenge_methods_supported = ("S256",)`.

### `RegistrationSettings` (frozen)

| Field | Default | Notes |
|---|---|---|
| `enabled` | `False` | |
| `initial_access_tokens` | `True` | Model (a), the default |
| `open_registration` | `False` | Model (b) |
| `open_profile` | `"open"` | The built-in restrictive profile name |
| `trusted_statement_issuers` | `()` | `TrustedIssuer(iss, jwks or jwks_uri, algorithms, profile)` |
| `profiles` | `{"default": PolicyProfile(), "open": OPEN_PROFILE}` | |
| `registration_access_token_rotation` | `False` | Rotate the token on each RFC 7592 PUT |

### `PolicyProfile` (frozen)

| Field | Type |
|---|---|
| `client_types` | `frozenset[ClientType]` |
| `grant_types` | `frozenset[GrantType]` |
| `scope_ceiling` | `ScopeSet` (`*` scopes allowed) |
| `audience_ceiling` | `frozenset[str] \| None` (None means all configured endpoints) |
| `secret_lifetime` | `timedelta \| None` |
| `require` | `frozenset[str]`: metadata fields that must be present |
| `defaults` | `Mapping[str, JsonValue]` |

---

## 2. Client registry (persisted)

### Enumerations

| Enum | Values |
|---|---|
| `ClientType` | `public`, `confidential-symmetric`, `confidential-asymmetric` |
| `TokenEndpointAuthMethod` | `none`, `client_secret_basic`, `client_secret_post`, `private_key_jwt` |
| `GrantType` | `authorization_code`, `refresh_token`, `client_credentials` |
| `ClientStatus` | `active`, `disabled` |
| `RegistrationOrigin` | `administrative`, `dynamic` |

### Allowed combinations (FR-012)

| ClientType | Auth method | Grant types | Redirect URIs |
|---|---|---|---|
| public | none | `authorization_code` (+ `refresh_token`) | ≥ 1 |
| confidential-symmetric | client_secret_basic \| client_secret_post | `authorization_code` (+ `refresh_token`) | ≥ 1 |
| confidential-asymmetric | private_key_jwt | any non-empty subset; `client_credentials` alone means a backend service | ≥ 1 iff `authorization_code` is present |

Backend-services clients (those with `client_credentials`) may hold only `system/` resource
scopes. The exceptions are non-resource scopes, and any scopes allowed under the operator flag
`allow_non_system_scopes_for_backend`.

### Table `fracm_client`

| Column | Type | Notes |
|---|---|---|
| `client_id` | text PK | `[A-Za-z0-9._~-]{1,255}` |
| `client_type` | text | ClientType |
| `token_endpoint_auth_method` | text | |
| `grant_types` | text[] | Sorted, unique |
| `redirect_uris` | text[] | Validated (spec Edge Cases). Order is preserved |
| `launch_uri` | text null | https, or http loopback |
| `allowed_scopes` | text | Canonical scope string (feature 001 `render_scopes`) |
| `allowed_audiences` | text[] | Normalised base URLs. Empty means all |
| `jwks_uri` | text null | Asymmetric only. Mutually exclusive with `jwks` |
| `jwks` | jsonb null | Public JWK Set only |
| `token_endpoint_auth_signing_alg` | text null | Optional; restricts algorithms |
| `secret_verifier` | text null | Argon2id PHC; symmetric only |
| `secret_expires_at` | timestamptz null | |
| `previous_secret_verifier` | text null | Grace period |
| `previous_secret_valid_until` | timestamptz null | |
| `client_name` | text null | ≤ 200 chars |
| `metadata` | jsonb | Localised names (`client_name#xx`), `logo_uri`, `client_uri`, `policy_uri`, `tos_uri`, `contacts`, `software_id`, `software_version`, unknown RFC 7591 fields |
| `status` | text | ClientStatus |
| `origin` | text | RegistrationOrigin |
| `created_at`, `updated_at` | timestamptz | |
| `version` | integer | Optimistic concurrency (`version_id_col`) |

Indexes: `(status, client_type)`, `(created_at, client_id)` for keyset pagination.

### Table `fracm_registration_access_token`

| Column | Type | Notes |
|---|---|---|
| `client_id` | text PK, FK → `fracm_client` ON DELETE CASCADE | One per client |
| `token_digest` | bytea unique | SHA-256 |
| `issued_at` | timestamptz | |

### Table `fracm_initial_access_token`

| Column | Type | Notes |
|---|---|---|
| `id` | uuid PK | |
| `token_digest` | bytea unique | SHA-256 |
| `description` | text null | |
| `profile` | text | Must name a configured PolicyProfile when used |
| `max_uses` | integer | ≥ 1 (default 1) |
| `uses` | integer | Default 0. Consumption is atomic and conditional |
| `expires_at` | timestamptz | Required |
| `revoked_at` | timestamptz null | |
| `created_at` | timestamptz | |
| `created_by` | text null | Admin principal id |

### Domain objects (Python, frozen dataclasses)

| Object | Fields |
|---|---|
| `Client` | Mirrors `fracm_client`. Secrets are absent. `allowed_scopes: ScopeSet`. `metadata: ClientMetadataExtras` |
| `ClientDraft` | Input for create and update. Validated by `validate_client(draft, settings) -> Client \| raises ClientValidationError(issues)` |
| `IssuedSecret` | `value: Secret`, `expires_at`. Returned once |
| `Secret` | A `str` wrapper whose repr and str are masked |
| `ClientEvent` | `type: ClientEventType` (created, updated, disabled, enabled, secret-rotated, deleted), `client_id`, `actor`, `changed_fields: frozenset[str]`, `occurred_at` |
| `ClientValidationIssue` | `field`, `code: ClientValidationCode`, `message` |

### `ClientValidationCode` (StrEnum, stable)

| Group | Codes |
|---|---|
| Redirect URIs | `invalid-redirect-uri`, `redirect-uri-fragment`, `redirect-uri-insecure`, `redirect-uri-wildcard` |
| Grant and type rules | `missing-redirect-uri`, `invalid-grant-type`, `grant-type-combination`, `auth-method-mismatch`, `auth-method-not-supported`, `backend-requires-asymmetric`, `backend-scope-not-system` |
| Keys | `jwks-and-jwks-uri`, `missing-keys`, `keys-not-allowed`, `invalid-jwks`, `private-key-material`, `weak-key`, `unsupported-key-type`, `duplicate-kid`, `missing-kid`, `no-usable-key`, `unsafe-jwks-uri` |
| Other fields | `invalid-scope`, `invalid-audience`, `invalid-launch-uri`, `invalid-metadata-uri`, `invalid-signing-alg`, `invalid-client-id`, `duplicate-client-id`, `client-type-immutable`, `field-too-long`, `invalid-field`, `missing-required-field` |

### State transitions

```text
          create                 disable
  ∅ ───────────────▶ active ◀──────────────▶ disabled
                       │         enable         │
                       └────────┬───────────────┘
                                │ delete (terminal; cascades registration token,
                                ▼          emits `deleted`)
                                ∅
```

Secret rotation: `active|disabled` → same state. The new verifier becomes current, and the old
verifier moves to "previous" until `previous_secret_valid_until`.

---

## 3. Key resolution (in memory)

| Object | Fields / behaviour |
|---|---|
| `KeySource` | `JwksUri(url)` or `InlineJwks(keyset)` |
| `CachedKeySet` | `keyset`, `fetched_at`, `expires_at`, `last_refetch_attempt` |
| `KeyResolution` | Result: `keys: tuple[Key, ...]`, or a failure `KeyResolutionError(code)` with code `jku-mismatch`, `jku-not-allowed`, `keys-unavailable`, `key-not-found` or `client-unavailable` |
| `ClientKeyResolver.resolve(client_id, *, kid, alg, jku=None)` | Follows IG steps 1–3. Returns the single candidate key whose `kid` matches and whose `kty` fits `alg`. Zero or several matches is a failure |
