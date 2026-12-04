---
myst:
  html_meta:
    description: "Let server-to-server SMART clients obtain short-lived system/ tokens with the client_credentials grant and private_key_jwt."
---
# Backend services

## Purpose

Backend services are clients without a user, such as a nightly export or an analytics
pipeline. They authenticate with a signed JWT (`private_key_jwt`) and receive short-lived
access tokens with `system/` scopes through the `client_credentials` grant.

## Prerequisites

- `backend_services_enabled=True` and the `client-confidential-asymmetric` capability in
  {py:class}`~fracm.config.AuthorizationServerSettings`.
- The {doc}`client registry <client-registry>` to register the service with its public key.

## Example

This example runs against the demo server and is executed by the test suite. The service
creates a key pair and registers only the public key:

```{literalinclude} ../../examples/backend_services.py
:language: python
:start-after: "# docs: start register"
:end-before: "# docs: end register"
```

For every token request it signs a fresh assertion:

```{literalinclude} ../../examples/backend_services.py
:language: python
:start-after: "# docs: start assertion"
:end-before: "# docs: end assertion"
```

and exchanges it at `/token`:

```{literalinclude} ../../examples/backend_services.py
:language: python
:start-after: "# docs: start token"
:end-before: "# docs: end token"
```

The response holds an access token valid for at most five minutes, and nothing else: no
refresh token and no ID token.

## Configuration

- {py:attr}`~fracm.config.TokenSettings.backend_access_token_lifetime`: lifetime of the access
  token, 300 s at most.
- {py:attr}`~fracm.config.AuthorizationServerSettings.allow_non_system_scopes_for_backend`:
  let backend services hold `patient/` or `user/` scopes (off by default).
- A client allowed several FHIR servers names the one it wants with `resource` (RFC 8707) or
  `aud`.
- Keys can be registered inline (`jwks`) or by URL (`jwks_uri`); see
  {doc}`client-authentication`.

## Security considerations

- Only `private_key_jwt` with RS384 or ES384 is accepted for `client_credentials`.
- Each assertion's `jti` is remembered until it expires: a replayed assertion is rejected.
- Tokens are short-lived by design; the service signs a new assertion when it needs a new
  token.
- Keep the private key in a secret store; rotate it by publishing the new public key (`jwks_uri`
  or an admin update) before using it.

## Specification references

- {spec}`backend-services.html`
- {rfc}`7523`, {rfc}`8707`

## Next steps

- {doc}`introspection-revocation`: let FHIR servers check these tokens.
