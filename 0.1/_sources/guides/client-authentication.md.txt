---
myst:
  html_meta:
    description: "How SMART clients authenticate at fracm's token endpoint: public clients, client secrets and private_key_jwt with RS384 or ES384."
---
# Client authentication

## Purpose

Every call to `/token` (and `/revoke`) identifies the client. SMART defines three client types,
each with its own authentication method; fracm supports all of them.

## Prerequisites

Clients registered through the {doc}`admin API <client-registry>` or
{doc}`dynamic registration <dynamic-registration>`.

## Example

| Client type | `token_endpoint_auth_method` | Credential |
|---|---|---|
| `public` | `none` | PKCE only; `client_id` in the form |
| `confidential-symmetric` | `client_secret_basic` or `client_secret_post` | a secret issued once, Argon2id-hashed |
| `confidential-asymmetric` | `private_key_jwt` | a JWT signed with the client's key (RS384 or ES384) |

```{doctest}
>>> from fracm.oauth import ClientType, TokenEndpointAuthMethod
>>> [t.value for t in ClientType]
['public', 'confidential-symmetric', 'confidential-asymmetric']
>>> [m.value for m in TokenEndpointAuthMethod]
['none', 'client_secret_basic', 'client_secret_post', 'private_key_jwt']
```

An asymmetric client registers its public keys inline (`jwks`) or by URL (`jwks_uri`), and
sends a signed assertion:

```{code-block} text
:caption: The token request of an asymmetric client (the assertion is shortened)

POST /token
Content-Type: application/x-www-form-urlencoded

grant_type=client_credentials&scope=system/Observation.rs
&client_assertion_type=urn:ietf:params:oauth:client-assertion-type:jwt-bearer
&client_assertion=eyJhbGciOiJFUzM4NCIsImtpZCI6Ii4uLiJ9…
```

{doc}`backend-services` builds and sends such an assertion in a tested example.

## Configuration

- {py:attr}`~fracm.config.AuthorizationServerSettings.token_endpoint_auth_signing_alg_values_supported`:
  accepted assertion algorithms (RS384 and ES384 by default).
- {py:attr}`~fracm.config.TokenSettings.assertion_max_lifetime`: how far in the future an
  assertion's `exp` may be (at most 5 minutes).
- {py:class}`~fracm.config.JwksFetchSettings`: caching, timeouts and size limits when fetching
  a client's `jwks_uri`.
- Discovery advertises the methods derived from the `client-*` capabilities.

## Security considerations

- Assertions are single-use: every `jti` is remembered until the assertion expires and a replay
  is rejected.
- A `jku` header must equal the client's registered `jwks_uri`.
- JWK Sets are fetched with an SSRF-safe client: private, loopback and link-local destinations
  are refused unless `allow_private_networks` is set for development; responses are size- and
  time-limited, and `Cache-Control` is respected.
- Secrets are shown once when created or rotated and stored only as Argon2id hashes.

## Specification references

- {spec}`client-confidential-asymmetric.html`, {spec}`client-confidential-symmetric.html`,
  {spec}`client-public.html`
- {rfc}`7523` (JWT client assertions), {rfc}`6749#section-2.3`

## Next steps

- {doc}`backend-services`: the client-credentials grant end to end.
