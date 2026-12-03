# Contract: HTTP API

All endpoints below accept only `application/x-www-form-urlencoded` (except the admin JSON
API), reject bodies over 32 KB and repeated parameters with `invalid_request`, and every
response carries `Cache-Control: no-store` and `Pragma: no-cache`.

## `POST /token` with `grant_type=client_credentials` (backend-services.html#obtain-access-token)

| Parameter | Required | Notes |
|---|---|---|
| `grant_type` | yes | `client_credentials` |
| `scope` | yes | `system/` scopes |
| `client_assertion_type` | yes | `urn:ietf:params:oauth:client-assertion-type:jwt-bearer` |
| `client_assertion` | yes | Signed JWT (RS384 or ES384), checks as in feature 003 R11 |
| `resource` | when the client may access more than one FHIR server | RFC 8707; absolute FHIR base URL |
| `aud` | no | Alternative to `resource`; must match it when both are sent |

**Success (200)**:

```json
{"access_token": "<jwt>", "token_type": "Bearer", "expires_in": 300, "scope": "system/Observation.rs"}
```

No `refresh_token`, `id_token` or launch context parameters.

**Errors** (RFC 6749 §5.2 body `{"error", "error_description"}`):

| Error | HTTP | When |
|---|---|---|
| `invalid_client` | 401 | Any assertion failure (malformed, `typ`, alg, `kid`, `iss`≠`sub`, unknown or disabled client, signature, `aud`, `exp` missing/past/beyond 300 s, `iat`/`nbf` > 60 s ahead, `jti` missing or replayed), or a secret presented by a backend client |
| `unsupported_grant_type` | 400 | Backend services disabled |
| `unauthorized_client` | 400 | Client not registered for `client_credentials`, or not `private_key_jwt` |
| `invalid_request` | 400 | `resource`/`aud` disagree; none named while several FHIR servers are allowed; repeated parameters; non-form body |
| `invalid_target` | 400 | Named FHIR server unknown, not allowed for the client, or without `client-confidential-asymmetric` |
| `invalid_scope` | 400 | `scope` missing; nothing grantable; strict policy and any scope dropped |

## `POST {introspection_endpoint}` (RFC 7662 §2; token-introspection.html)

**Authentication** (resource servers only), one of:

- `Authorization: Basic base64(<resource_server_id>:<credential>)`
- `Authorization: Bearer <credential>`

| Parameter | Required | Notes |
|---|---|---|
| `token` | yes | Access or refresh token |
| `token_type_hint` | no | `access_token` \| `refresh_token`; a hint only, unknown values ignored |

**Responses**:

| Case | HTTP | Body |
|---|---|---|
| Caller not authenticated, disabled, or not a resource server | 401 | `{"error":"invalid_client"}`, header `WWW-Authenticate: Basic realm="introspect"`. The body is not parsed |
| `token` missing, non-form body, repeated parameters | 400 | `{"error":"invalid_request", "error_description": …}` |
| Any inactive token (unknown, malformed, expired, revoked, foreign issuer, unknown/retired key, ID token, disabled/deleted client, audience not served by the caller, rotated refresh token) | 200 | exactly `{"active":false}` (byte-identical) |
| Active access token | 200 | see below |
| Active refresh token | 200 | see below |

Active user-facing access token:

```json
{
  "active": true,
  "scope": "launch/patient patient/Observation.rs openid fhirUser",
  "client_id": "app-123",
  "exp": 1764770400, "iat": 1764766800,
  "iss": "https://auth.example.org",
  "aud": "https://fhir.example.org/r4",
  "sub": "user-42",
  "token_type": "Bearer",
  "patient": "Patient/123",
  "encounter": "Encounter/9",
  "fhirContext": [{"reference": "DiagnosticReport/5"}],
  "need_patient_banner": true,
  "fhirUser": "Practitioner/7"
}
```

Active backend token: `active`, `scope`, `client_id`, `exp`, `iat`, `iss`, `aud`,
`sub` (= `client_id`), `token_type`. No user or launch context.

Active refresh token: `active`, `scope`, `client_id`, `exp`, `iat`, `iss`, `aud`, `sub`. No
`token_type`, nothing about other tokens of the family.

## `POST {revocation_endpoint}` (RFC 7009 §2)

**Authentication**: the client's registered token-endpoint method (`none` with `client_id`,
`client_secret_basic`, `client_secret_post`, `private_key_jwt`).

| Parameter | Required | Notes |
|---|---|---|
| `token` | yes | Access or refresh token |
| `token_type_hint` | no | Hint only |
| `client_id` | public clients | |

**Responses**:

| Case | HTTP | Body |
|---|---|---|
| Client authentication fails | 401 | `{"error":"invalid_client"}` (+ `WWW-Authenticate: Basic` when Basic was used) |
| `token` missing, non-form body, repeated parameters, several auth methods | 400 | `invalid_request` |
| Own refresh token | 200 | empty; whole family and its access tokens revoked |
| Own access token | 200 | empty; that token revoked |
| Unknown, expired, already revoked, another client's token, ID token, authorization code | 200 | empty; nothing changes |

`unsupported_token_type` is never returned.

## Administrative API (mounted with `admin_router`, behind `AdminAuthorizer`)

Errors use RFC 9457 problem responses as in feature 002.

### Resource servers (when `resource_servers=` is passed)

| Method & path | Body | Response |
|---|---|---|
| `POST /resource-servers` | `{"name", "fhir_base_urls": [...]}` | 201 `{"resource_server": {...}, "credential": "frs_…"}` — credential shown once |
| `GET /resource-servers` | — | 200 `[ResourceServerView]` |
| `GET /resource-servers/{id}` | — | 200 `ResourceServerView` (ETag = version) |
| `PATCH /resource-servers/{id}` | `{"name"?, "fhir_base_urls"?}`, `If-Match` required | 200 `ResourceServerView` |
| `POST /resource-servers/{id}/rotate-credential` | `{"grace_seconds"?: 0…2592000}` (default 86400) | 200 `{"resource_server", "credential", "previous_valid_until"}` |
| `POST /resource-servers/{id}/disable` / `/enable` | — | 200 `ResourceServerView` |
| `DELETE /resource-servers/{id}` | — | 204 |

`ResourceServerView`: `id`, `name`, `fhir_base_urls`, `status`, `created_at`, `updated_at`,
`previous_valid_until`. Never a credential or digest.

Problems: `unknown-fhir-base-url` (422), `resource-server-not-found` (404),
`version-mismatch` (412), `invalid-grace` (422).

### Grants (when `grants=` is passed)

| Method & path | Body / query | Response |
|---|---|---|
| `GET /grants` | `?user_id=…` (required) `&client_id=…` (optional) | 200 `[GrantView]` |
| `POST /grants/revoke` | exactly one of `{"grant_id"}`, `{"user_id", "client_id"?}`, `{"client_id"}` | 200 `{"revoked": <int>}` |

`GrantView`: `id`, `kind` (`offline`/`online`/`access`/`backend`), `client_id`, `user_id`,
`aud`, `scopes`, `created_at`, `expires_at`.

Problems: `invalid-revocation-filter` (400), `grant-not-found` (404 for an unknown or
malformed `grant_id`; already-revoked grants return `{"revoked": 0}`).

## Discovery (`/.well-known/smart-configuration`) — changes

| Field | Present when |
|---|---|
| `grant_types_supported` contains `client_credentials` | `backend_services_enabled` |
| `token_endpoint_auth_methods_supported` contains `private_key_jwt` and `token_endpoint_auth_signing_alg_values_supported` ⊇ `RS384`, `ES384` | endpoint has `client-confidential-asymmetric` (unchanged from 002) |
| `capabilities` contains `client-confidential-asymmetric` | configured (unchanged) |
| `scopes_supported` contains `system/…` | configured per endpoint (unchanged) |
| `introspection_endpoint` | `introspection_endpoint` set (and mounted by `smart_server`) |
| `revocation_endpoint` | `revocation_endpoint` set (and mounted by `smart_server`) |
