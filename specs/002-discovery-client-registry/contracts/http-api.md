# Contract: HTTP API

Paths are relative to wherever the integrator mounts each router. Every JSON body is UTF-8.

## 1. Discovery

### `GET {fhir-base-path}/.well-known/smart-configuration`

| Aspect | Contract |
|---|---|
| Auth | None |
| Request headers | `Accept` is ignored. `If-None-Match` is optional |
| 200 | `Content-Type: application/json`, `Cache-Control: public, max-age=<n>`, `ETag: "<sha256>"`, `Access-Control-Allow-Origin: *` |
| 304 | When `If-None-Match` matches the ETag |
| Body | SMART configuration (example below). Unset optional fields are omitted |

The route also answers `OPTIONS` with `204`, `Access-Control-Allow-Origin: *`,
`Access-Control-Allow-Methods: GET` and `Access-Control-Allow-Headers: Accept, If-None-Match`.

Example (patient standalone + EHR launch, symmetric and asymmetric clients, backend services, OIDC,
registration):

```json
{
  "issuer": "https://auth.example.org",
  "jwks_uri": "https://auth.example.org/.well-known/jwks.json",
  "authorization_endpoint": "https://auth.example.org/authorize",
  "token_endpoint": "https://auth.example.org/token",
  "registration_endpoint": "https://auth.example.org/register",
  "grant_types_supported": ["authorization_code", "client_credentials", "refresh_token"],
  "token_endpoint_auth_methods_supported": ["client_secret_basic", "none", "private_key_jwt"],
  "token_endpoint_auth_signing_alg_values_supported": ["ES384", "RS384"],
  "response_types_supported": ["code"],
  "scopes_supported": ["openid", "fhirUser", "launch", "launch/patient", "offline_access", "patient/*.rs", "system/*.rs"],
  "code_challenge_methods_supported": ["S256"],
  "capabilities": [
    "client-confidential-asymmetric", "client-confidential-symmetric", "client-public",
    "context-ehr-patient", "context-standalone-patient", "launch-ehr", "launch-standalone",
    "permission-offline", "permission-patient", "permission-v2", "sso-openid-connect"
  ]
}
```

All arrays are emitted sorted. The one exception is `scopes_supported`, which uses feature 001's
canonical render order. This keeps the ETag deterministic.

## 2. Administrative API

The router-level dependency `authorize(request) -> AdminPrincipal` is required. Errors use
`application/problem+json` (RFC 9457) with
`type = "urn:fracm:problem:<code>"`, `title`, `status`, `detail`, and `issues: [{field,
code, message}]` for validation errors.

| Method & path | Request | Success | Errors |
|---|---|---|---|
| `POST /clients` | `ClientCreate` | 201 `ClientView` + `client_secret` (symmetric only, once). `Location` header and `ETag: "<version>"` | 400 validation, 409 `duplicate-client-id` |
| `GET /clients?status=&client_type=&limit=50&cursor=` | — | 200 `{items: [ClientView], next_cursor}` | 400 bad cursor |
| `GET /clients/{client_id}` | — | 200 `ClientView` + `ETag` | 404 |
| `PUT /clients/{client_id}` | `ClientCreate` (full replace), `If-Match` required | 200 `ClientView` | 400, 404, 412 version mismatch, 428 missing `If-Match` |
| `PATCH /clients/{client_id}` | JSON Merge Patch (RFC 7396) of `ClientCreate`, `If-Match` required | 200 | 400, 404, 412, 428 |
| `POST /clients/{client_id}/disable` | — | 200 `ClientView` | 404 |
| `POST /clients/{client_id}/enable` | — | 200 `ClientView` | 404 |
| `POST /clients/{client_id}/rotate-secret` | `{grace_period_seconds?: int ≤ 604800}` | 200 `{client_secret, client_secret_expires_at}` + `Cache-Control: no-store` | 404, 409 not a symmetric client |
| `DELETE /clients/{client_id}` | — | 204 | 404 |
| `POST /initial-access-tokens` | `{profile?, max_uses?: int ≥ 1, expires_in: int seconds, description?}` | 201 `{id, token, expires_at, max_uses, profile}` + `no-store` | 400 unknown profile |
| `GET /initial-access-tokens` | — | 200 list (never includes token values) | |
| `DELETE /initial-access-tokens/{id}` | — | 204 (revokes) | 404 |

`ClientView` contains every client field from data-model §2 except verifiers. Key material is
shown as `jwks` (public) or `jwks_uri`.

## 3. Dynamic Client Registration (RFC 7591)

### `POST /register`

| Aspect | Contract |
|---|---|
| Auth | `Authorization: Bearer <initial access token>`. Optional if open registration is enabled or a trusted `software_statement` is present |
| Request | `Content-Type: application/json`. RFC 7591 §2 metadata (see client-metadata.md) |
| 201 | Registered metadata + `client_id`, `client_id_issued_at`, [`client_secret`, `client_secret_expires_at` (0 = never)], `registration_access_token`, `registration_client_uri`. Headers `Cache-Control: no-store`, `Pragma: no-cache` |
| 400 | `{"error": "invalid_redirect_uri" \| "invalid_client_metadata" \| "invalid_software_statement" \| "unapproved_software_statement", "error_description": "..."}` |
| 401 | `{"error": "invalid_token"}` + `WWW-Authenticate: Bearer error="invalid_token"` |
| 415 | Non-JSON body |

## 4. Client Configuration (RFC 7592)

`registration_client_uri` is `{register}/{client_id}`. Every call needs `Authorization: Bearer
<registration_access_token>`. A bad or missing token, or an unknown client, always returns 401,
so it never reveals whether a client exists.

| Method | Success | Notes |
|---|---|---|
| `GET` | 200 current metadata (no `client_secret` unless the policy echoes it; fracm never echoes it) | |
| `PUT` | 200 updated metadata | Full replacement. Must include `client_id`. Must not include `registration_access_token`, `registration_client_uri`, `client_secret_expires_at` or `client_id_issued_at` (400 `invalid_client_metadata`). Policy narrowing applies again. A token rotation is returned when enabled |
| `DELETE` | 204 | The token is invalidated and a `deleted` event is emitted |
