---
myst:
  html_meta:
    description: "Error responses fracm produces: OAuth error codes, admin API problem types, guard and App State status codes."
---
# Errors

fracm never puts internal details, secrets or token values in an error response.

## OAuth endpoints

`/authorize`, `/token`, `/introspect`, `/revoke` and `/register` answer with the error codes of
their specifications ({rfc}`6749#section-5.2`, {rfc}`6750#section-3.1`, {rfc}`7591#section-3.2.2`):

| Code | Typical cause |
|---|---|
| `invalid_request` | a parameter is missing, repeated or malformed (for example PKCE `plain`) |
| `invalid_client` | client authentication failed (401, with `WWW-Authenticate` for HTTP Basic) |
| `invalid_grant` | the code, refresh token or assertion is invalid, expired or already used |
| `unauthorized_client` | the client may not use this grant type |
| `unsupported_grant_type` | the grant type is not enabled |
| `invalid_scope` | no requested scope can be granted |
| `access_denied` | the user refused, or a policy did |
| `login_required`, `consent_required`, `interaction_required` | `prompt=none` could not be honoured |
| `invalid_redirect_uri`, `invalid_client_metadata`, `invalid_software_statement` | dynamic registration rejected the metadata |

Errors of `/authorize` are redirected to the client only once the `client_id` and
`redirect_uri` are verified; otherwise they are shown on an error page and never redirected.
Redirected errors carry `iss` ({rfc}`9207`).

## Admin API problem types

The admin API answers errors with `application/problem+json`. The `type` is
{py:data}`fracm.web.PROBLEM_TYPE_PREFIX` followed by:

| Status | Type | Meaning |
|---|---|---|
| 400 | `invalid-json` | the body is not valid JSON |
| 400 | `invalid-client` | the client metadata failed validation; `errors` lists each problem |
| 400 | `invalid-cursor` | the pagination cursor is not one fracm issued |
| 400 | `invalid-revocation-filter` | a grant revocation names no grant, user or client |
| 400 | `unknown-profile` | the policy profile named for an initial access token does not exist |
| 400 | `invalid-launch` | an EHR launch request is invalid |
| 404 | `client-not-found`, `unknown-client` | no such client |
| 404 | `resource-server-not-found`, `grant-not-found`, `token-not-found` | no such record |
| 409 | `duplicate-client-id` | a client with this id exists |
| 409 | `not-symmetric` | only symmetric clients have secrets to rotate |
| 412 | `version-mismatch` | `If-Match` does not match the current `ETag` |
| 428 | `if-match-required` | updates need `If-Match` |

## Resource-server guard

The guard answers with a FHIR `OperationOutcome` whose diagnostics are fixed texts, and with an
RFC 6750 challenge where one applies:

| Status | When |
|---|---|
| 401 | no token, an invalid, expired or revoked token, or a token for another FHIR server (`WWW-Authenticate: Bearer error="invalid_token"`) |
| 403 | the scopes do not allow the interaction (`error="insufficient_scope"`, naming a scope that would), another patient's data, or a policy refusal |
| 413 | the body is larger than `GuardSettings.max_body_bytes` |
| 500 | your FHIR server did not acknowledge a required constraint; no response byte was sent |
| 503 | the authorization server could not be reached (fail closed) |

The reason for each refusal ({py:class}`fracm.guard.GuardEvent`) goes to your event listener, never
into the response.

## App State (experimental)

```{experimental}
```

| Status | When |
|---|---|
| 401 | missing or invalid access token |
| 403 | the request names state the app may not reach; the body never says whether it exists |
| 405 | reads by id, history and other unsupported interactions |
| 400 | the body is not a valid App State `Basic` resource |
| 412 | `If-Match` is missing or stale, or the record is missing, deleted or not reachable |
| 413 | the body is larger than `AppStateSettings.max_body_bytes` |
| 422 | the app already holds the maximum number of records for this subject |
| 503 | the authorization server could not be reached (with `Retry-After`) |
