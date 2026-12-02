# Contract: Client Metadata Mapping (RFC 7591 ⇄ fracm `Client`)

| RFC 7591 field | fracm field | Rules |
|---|---|---|
| `redirect_uris` | `redirect_uris` | See spec Edge Cases. Required when `authorization_code` is present |
| `token_endpoint_auth_method` | `token_endpoint_auth_method` | Default `client_secret_basic` per RFC 7591. **fracm default:** `none` when neither `jwks` nor `jwks_uri` is given and the policy allows public clients |
| `grant_types` | `grant_types` | Default `["authorization_code"]` |
| `response_types` | derived | Only `["code"]` is accepted |
| `client_name`, `client_name#<lang>` | `client_name`, `metadata.localized` | ≤ 200 chars each |
| `client_uri`, `logo_uri`, `policy_uri`, `tos_uri` (+ `#<lang>`) | `metadata` | Absolute `https` URLs |
| `contacts` | `metadata.contacts` | ≤ 10 entries |
| `scope` | `allowed_scopes` | Parsed by feature 001, then narrowed by policy. The response reports the effective string |
| `jwks_uri` | `jwks_uri` | `https`, SSRF-checked. Mutually exclusive with `jwks` |
| `jwks` | `jwks` | Public keys only (data-model §2 rules) |
| `token_endpoint_auth_signing_alg` | `token_endpoint_auth_signing_alg` | Must be advertised in discovery |
| `software_id`, `software_version` | `metadata` | |
| `software_statement` | — | Verified and merged (research R7), never stored raw |
| `launch_uri` (SMART community extension) | `launch_uri` | https, or http loopback |
| `fhir_audiences` (fracm extension) | `allowed_audiences` | Each entry must be a configured FHIR base URL. Omitted means all permitted by policy |
| any other field | `metadata.extra` | Stored and echoed back unchanged (RFC 7591 §2) |

Mapping from client type to auth method (derived, never stored independently):

| Auth method | Client type |
|---|---|
| `none` | public |
| `client_secret_basic`, `client_secret_post` | confidential-symmetric |
| `private_key_jwt` | confidential-asymmetric |
