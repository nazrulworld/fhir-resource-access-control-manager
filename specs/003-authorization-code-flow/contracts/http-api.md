# Contract: HTTP API

## `GET|POST /authorize` (app-launch.html#obtain-authorization-code)

| Parameter | Required | Notes |
|---|---|---|
| `response_type` | yes | `code` |
| `client_id` | yes | |
| `redirect_uri` | yes (may be omitted only if exactly one is registered) | Exact match |
| `state` | yes | Echoed back |
| `aud` | yes (or `resource`) | A configured FHIR base URL that the client may access |
| `scope` | yes | SMART scopes |
| `code_challenge` | yes | 43 base64url characters |
| `code_challenge_method` | yes | `S256` only |
| `launch` | when the `launch` scope is requested | An EHR-issued launch value |
| `nonce`, `prompt`, `max_age`, `login_hint`, `ui_locales` | no | OIDC |

**Outcomes:**

| Outcome | HTTP |
|---|---|
| Client or redirect invalid | 400 HTML error page. Never redirects |
| Other request errors | 302 to `redirect_uri?error=…&error_description=…&state=…&iss=…` |
| Needs user interaction | 303 to `/authorize/login`, `/authorize/patient` or `/authorize/consent`, with `?tx=<id>`. Sets the `__Host-fracm_tx` cookie |
| Success | 302 (from GET), or 303 (after a form POST), to `redirect_uri?code=…&state=…&iss=…` |

**Error codes:**

| Error | When |
|---|---|
| `invalid_request` | A missing or malformed parameter |
| `unauthorized_client` | |
| `access_denied` | |
| `unsupported_response_type` | |
| `invalid_scope` | Under the strict scope policy |
| `server_error` | |
| `login_required`, `consent_required`, `account_selection_required` | With `prompt=none` |

## UI steps (all GET + POST, HTML, CSRF-protected)

| Path | GET renders | POST fields | Next step |
|---|---|---|---|
| `/authorize/login?tx=` | sign-in form (fields from `UserAuthenticator.login_form_fields`) | form fields + `csrf` | patient, consent, or redirect |
| `/authorize/patient?tx=&q=` | patient picker (search, list) | `patient_id`, `csrf` | consent or redirect |
| `/authorize/consent?tx=` | consent (app, access list with checkboxes, patient, offline flag) | `scopes[]`, `decision=approve\|deny`, `csrf` | redirect to the app |
| `/authorize/logout` | — | `csrf` | ends the session |

All UI responses send `Cache-Control: no-store`, the CSP (research R6), `X-Frame-Options: DENY`
and `Referrer-Policy: no-referrer`.

## `POST /token` (`application/x-www-form-urlencoded`)

### Authorization code grant

| Field | Required |
|---|---|
| `grant_type=authorization_code` | yes |
| `code` | yes |
| `redirect_uri` | yes |
| `code_verifier` | yes |
| `client_id` | yes for public clients |

### Refresh token grant

| Field | Required |
|---|---|
| `grant_type=refresh_token` | yes |
| `refresh_token` | yes |
| `scope` | no (a subset) |
| `client_id` | yes for public clients |

### Client authentication (exactly one method)

| Method | How |
|---|---|
| `none` | `client_id` in the form |
| `client_secret_basic` | `Authorization: Basic` (RFC 6749 §2.3.1 form-encoding) |
| `client_secret_post` | `client_id` + `client_secret` in the form |
| `private_key_jwt` | `client_assertion_type=urn:ietf:params:oauth:client-assertion-type:jwt-bearer` + `client_assertion` |

### Responses

**200** (headers `Cache-Control: no-store` and `Pragma: no-cache`):

```json
{
  "access_token": "<JWT>", "token_type": "Bearer", "expires_in": 3600,
  "scope": "launch/patient openid fhirUser offline_access patient/*.rs",
  "refresh_token": "…", "id_token": "<JWT>",
  "patient": "123", "encounter": "456",
  "fhirContext": [{"reference": "Appointment/789"}],
  "need_patient_banner": false, "smart_style_url": "https://ehr.example.org/style.json",
  "intent": "reconcile-medications", "tenant": "org-1"
}
```

**Errors:**

| Status | Error |
|---|---|
| 400 | `invalid_request` |
| 400 | `invalid_grant` |
| 400 | `unauthorized_client` |
| 400 | `unsupported_grant_type` |
| 400 | `invalid_scope` |
| 401 | `invalid_client` (+ `WWW-Authenticate` when Basic was used) |

## `GET /jwks`

Returns `application/json` `{"keys": [...]}` with the `next`, `active` and `retiring` public keys
(`kid`, `kty`, `n`, `e`, `alg`, `use: sig`). It sends `Cache-Control: public, max-age=300` and
`Access-Control-Allow-Origin: *`.

## `POST /launches` (optional, behind the admin authorizer)

**Request:**

```json
{
  "client_id": "app-1",
  "user_id": "dr-smith",
  "patient": "123",
  "encounter": "456",
  "fhirContext": [{"reference": "Appointment/789"}],
  "need_patient_banner": false,
  "intent": "...",
  "tenant": "...",
  "smart_style_url": "https://...",
  "extensions": {"__x": 1},
  "ttl_seconds": 300
}
```

**Responses:**

| Status | Body |
|---|---|
| 201 | `{"launch": "<value>", "expires_at": "..."}` with `Cache-Control: no-store` |
| 400 | problem+json |
| 404 | unknown client |

## Discovery changes

- `capabilities` += `authorize-post`.
- New field `authorization_response_iss_parameter_supported: true`.
- `jwks_uri` points to `/jwks` (configured URL).
