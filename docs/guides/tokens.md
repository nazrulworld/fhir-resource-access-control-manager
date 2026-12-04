---
myst:
  html_meta:
    description: "The tokens fracm issues: JWT access tokens backed by revocable records, OpenID Connect ID tokens and rotating refresh tokens."
---
# Tokens

## Purpose

`/token` issues the tokens an app uses after a launch. This guide explains what each token is,
how long it lives and how refresh works.

## Prerequisites

A running authorization server ({doc}`authorization-server`).

## Example

A successful authorization-code exchange answers with (`Cache-Control: no-store`):

```json
{
  "access_token": "eyJhbGciOiJSUzI1NiIs…",
  "token_type": "Bearer",
  "expires_in": 3600,
  "scope": "fhirUser launch/patient offline_access openid patient/*.rs",
  "patient": "p1",
  "id_token": "eyJhbGciOiJSUzI1NiIs…",
  "refresh_token": "…"
}
```

The launch context (`patient`, `encounter`, `fhirContext`, `need_patient_banner`, …) comes from
the user's choices or the EHR launch. The quickstart's exchange is in
{doc}`../getting-started/quickstart`.

Lifetimes are settings with enforced bounds:

```{doctest}
>>> from fracm.config import TokenSettings
>>> TokenSettings().code_lifetime, TokenSettings().access_token_lifetime
(60, 3600)
>>> TokenSettings(code_lifetime=120)
Traceback (most recent call last):
  ...
pydantic_core._pydantic_core.ValidationError: 1 validation error for TokenSettings
code_lifetime
  Input should be less than or equal to 60 [type=less_than_equal, input_value=120, input_type=int]
    For further information visit https://errors.pydantic.dev/.../v/less_than_equal
```

## Configuration

{py:class}`~fracm.config.TokenSettings`:

| Token | Lifetime | Notes |
|---|---|---|
| Authorization code | `code_lifetime`, at most 60 s | single-use; replay revokes everything issued from it |
| Access token | `access_token_lifetime`, 1 h by default | RS256 JWT (RFC 9068) plus a database record |
| Backend-services access token | `backend_access_token_lifetime`, at most 300 s | no refresh or ID token |
| ID token | `id_token_lifetime` | when `openid` is granted; carries `fhirUser` |
| Refresh token, `offline_access` | `offline_refresh_lifetime`, idle `offline_refresh_idle` | survives sign-out |
| Refresh token, `online_access` | the user's sign-in session | ends with the session |

## Security considerations

- Access tokens are JWTs so that resource servers can check them locally, **and** records so
  that revocation and introspection take effect immediately.
- Refresh tokens rotate on every use. Presenting an old refresh token revokes the whole family.
- Codes, refresh tokens and client secrets are stored only as hashes and compared in constant
  time. Tokens are never logged.
- Revoking a refresh token ends the whole grant ({doc}`introspection-revocation`).

## Specification references

- {spec}`app-launch.html#response-5`: the token response.
- {rfc}`9068` (JWT access tokens), {rfc}`6749#section-6` (refresh).

## Next steps

- {doc}`client-authentication`: how clients authenticate at `/token`.
- {doc}`keys`: the keys that sign the tokens.
