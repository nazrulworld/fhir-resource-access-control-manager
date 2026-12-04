---
myst:
  html_meta:
    description: "The specifications fracm implements, the version of each, and which parts are supported."
---
# Supported specifications

fracm implements the server side of these specifications. Every SHALL that applies to a
component fracm provides is implemented and traced to a test ({doc}`traceability/index`).

| Specification | Version | What fracm implements | Guide |
|---|---|---|---|
| [HL7 SMART App Launch](https://hl7.org/fhir/smart-app-launch/STU2.2/) | 2.2.0 | Discovery, standalone and EHR launch, scopes v1 and v2 with granular scopes, launch context, backend services, token introspection, App State (experimental), user-access brands in discovery | {doc}`../guides/authorization-server` |
| {rfc}`6749` OAuth 2.0 | — | Authorization code, refresh token and client credentials grants; error responses | {doc}`../guides/tokens` |
| {rfc}`6750` Bearer tokens | — | `Authorization: Bearer` (query and form tokens opt-in), error challenges | {doc}`../guides/guard` |
| {rfc}`7636` PKCE | — | `S256` only; `plain` is rejected | {doc}`../guides/authorization-server` |
| {rfc}`7523` JWT client authentication | — | `private_key_jwt` with RS384 and ES384, `jti` replay protection | {doc}`../guides/client-authentication` |
| {rfc}`7591`, {rfc}`7592` Dynamic registration | — | Registration and management, initial access tokens, software statements | {doc}`../guides/dynamic-registration` |
| {rfc}`7662` Token introspection | — | For registered resource servers | {doc}`../guides/introspection-revocation` |
| {rfc}`7009` Token revocation | — | Access and refresh tokens; refresh revocation ends the grant | {doc}`../guides/introspection-revocation` |
| {rfc}`9068` JWT access tokens | — | RS256 JWT access tokens, also recorded for revocation | {doc}`../guides/tokens` |
| {rfc}`8707` Resource indicators | — | `resource` selects the FHIR server | {doc}`../guides/backend-services` |
| {rfc}`9207` Authorization server issuer identification | — | `iss` on every authorization response | {doc}`../guides/authorization-server` |
| {rfc}`8252` OAuth for native apps | — | Loopback and private-use-scheme redirect URIs | {doc}`../guides/client-registry` |
| [OpenID Connect Core 1.0](https://openid.net/specs/openid-connect-core-1_0.html) | 1.0 | ID tokens with `fhirUser`, `nonce`, `prompt`, `max_age`, `login_hint` | {doc}`../guides/tokens` |

## Not implemented

- The UserInfo endpoint (optional in SMART).
- `authorization_details` (RFC 9396) multi-server responses, experimental in SMART 2.2.0.
- DPoP and mutual-TLS sender-constrained tokens.
- Pairwise subject identifiers; `sub` is the stable user id from your authenticator.
- Encrypted ID tokens.
- Acting as a reverse proxy for an external FHIR server: the guard runs inside your ASGI FHIR
  application.
