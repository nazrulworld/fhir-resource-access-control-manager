---
myst:
  html_meta:
    description: "Build a SMART authorization server with smart_server: standalone and EHR launch, PKCE, OpenID Connect and your own users."
---
# The authorization server

## Purpose

{py:func}`fracm.server.smart_server` wires a complete SMART authorization server in one call:
discovery, `/jwks`, `/authorize` with its default UI, `/token`, and, when enabled, backend
services, introspection, revocation and App State. fracm owns the protocol, sessions, consent
memory, codes, tokens and keys. You supply the user-facing parts as small
{doc}`Protocols <../reference/protocols>`.

## Prerequisites

- PostgreSQL with the migrations applied ({doc}`../getting-started/installation`).
- An {py:class}`~fracm.config.AuthorizationServerSettings` with `issuer`, `jwks_uri`,
  `authorization_endpoint` and {py:class}`~fracm.config.KeySettings` ({doc}`configuration`).
- Implementations of {py:class}`~fracm.authz.UserAuthenticator` (check credentials) and
  {py:class}`~fracm.authz.UserDirectory` (the user's `fhirUser` and patients).

## Example

A {py:class}`~fracm.authz.UserDirectory` answers who the user is in FHIR and which patients
and encounters they may choose. The demo keeps them in memory:

```{literalinclude} ../../examples/smart_server.py
:language: python
:start-after: "# docs: start directory"
:end-before: "# docs: end directory"
```

Build the server and mount its routers. `server.lifespan` loads the UI, makes sure signing
keys exist and rotates them periodically:

```{literalinclude} ../../examples/smart_server.py
:language: python
:start-after: "# docs: start server"
:end-before: "# docs: end server"
```

```{literalinclude} ../../examples/smart_server.py
:language: python
:start-after: "# docs: start app"
:end-before: "# docs: end app"
```

### Patient picker and consent

After sign-in, a `launch/patient` request without an EHR launch shows the **patient picker**.
It lists only the patients your {py:class}`~fracm.authz.UserDirectory` returns for the user
(`search_patients`), and fracm checks the choice again with `can_access_patient`. Then the
**consent** page lists the requested access in plain language; the user may approve or deny.
A {py:class}`~fracm.authz.ConsentPolicy` decides when consent is needed (by default: unless the
same scopes were approved before and the consent is still remembered, or the client is
pre-authorized), and a {py:class}`~fracm.authz.ScopePolicy` may narrow what the user can grant.

### EHR launch

In an EHR launch, the EHR creates a one-time `launch` value carrying the context the user is
already in, then opens the app with it. Create launches in process with
`server.authz.launches.create(client_id, LaunchContext(patient="p1"), user_id=...)`
({py:meth}`fracm.authz.LaunchService.create`), or over HTTP with `POST /launches` by passing
`launch_api_authorizer` to `smart_server`. A launch value is single-use, expires after 5 minutes
({py:attr}`fracm.config.SessionSettings.launch_lifetime`) and never authenticates anyone: the
user still signs in, and a {py:class}`~fracm.authz.LaunchAuthorizer` (by default, the same user
the launch was created for) decides whether they may use it.

## Configuration

- **Flows**: standalone launch (`launch-standalone`) and EHR launch (`launch-ehr`); the
  authorization request may be a `GET` or a form `POST` (`authorize-post`).
- **Hooks**: `consent` ({py:class}`~fracm.authz.ConsentPolicy`), `scope_policy`
  ({py:class}`~fracm.authz.ScopePolicy`), `launch_authorizer`, `events`
  ({py:class}`~fracm.authz.AuthorizationEventListener`) and `negotiation_policy`.
- **OpenID Connect**: `openid` and `fhirUser` scopes produce an ID token with the `fhirUser`
  claim; `nonce`, `prompt` (`none`, `login`, `consent`, `select_account`), `max_age` and
  `login_hint` are honoured.
- **Sessions**: {py:class}`~fracm.config.SessionSettings` bounds sign-in sessions, the time to
  finish one request, and how long consent is remembered.
- **Pre-authorized clients**: clients an administrator marks `fracm_pre_authorized` skip the
  consent page.
- {py:class}`~fracm.authz.DevUserAuthenticator` keeps demo users in memory with hashed
  passwords. It is for development only and refuses to start unless
  `UiSettings.allow_insecure_dev_authenticator` is set with a loopback issuer.

## Security considerations

- PKCE is mandatory and only `S256` is accepted; `plain` is rejected.
- `aud` (or `resource`, RFC 8707) must name a configured FHIR endpoint.
- Every redirect carries `iss` (RFC 9207). Errors are redirected only after `client_id` and
  `redirect_uri` are verified; otherwise they are shown on an error page, so fracm is never an
  open redirector. Redirect URIs match exactly.
- A replayed authorization code revokes every token issued from it.
- All state lives in the shared database and every single-use operation is an atomic
  conditional update, so any number of instances can run behind a load balancer.
- The default UI sends a strict CSP, uses no JavaScript and protects every form against CSRF.

## Specification references

- {spec}`app-launch.html`: the launch flows, PKCE, `aud`, the token response.
- {spec}`app-launch.html#launch-app-ehr-launch`
- {rfc}`6749`, {rfc}`7636` (PKCE), {rfc}`9207` (`iss`), and OpenID Connect Core 1.0.

## Next steps

- {doc}`tokens`: what `/token` issues.
- {doc}`ui`: brand or replace the sign-in, patient and consent pages.
