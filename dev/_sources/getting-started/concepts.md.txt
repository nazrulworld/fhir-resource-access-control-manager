---
myst:
  html_meta:
    description: "The SMART App Launch concepts fracm implements: authorization server, resource server, apps, launches, scopes and tokens."
---
# Concepts

SMART App Launch lets third-party apps use a FHIR server on behalf of a user, or as a backend
service, with OAuth 2.0 and OpenID Connect. fracm implements the server side of it.

```{figure} ../_static/smart-launch.svg
:alt: The app sends the user to fracm's /authorize, gets a code, exchanges it at /token for an access token, then calls the FHIR server, where the fracm guard checks the token.
:width: 100%

A standalone launch. fracm provides the authorization server (top) and the guard (bottom); the
FHIR server is yours.
```

## The roles

Authorization server
: Signs users in, asks for consent, and issues tokens. In fracm:
  {py:func}`fracm.server.smart_server` and the packages behind it.

Resource server
: Your FHIR server. It must accept only valid tokens and only the data their scopes allow.
  fracm's {doc}`guard <../guides/guard>` does that in front of it.

App (client)
: A SMART app registered with the authorization server: public (browser or native, no
  secret), confidential with a secret, or confidential with a key pair. Backend services are
  apps with no user.

User
: A clinician or patient who signs in. fracm never stores passwords itself: your
  {py:class}`~fracm.authz.UserAuthenticator` checks them.

## Launches

Standalone launch
: The user opens the app, which sends them to `/authorize`. The user signs in and, for
  `launch/patient`, picks a patient.

EHR launch
: The EHR opens the app with a one-time `launch` value that carries the context (patient,
  encounter) the user already chose. See {doc}`../guides/authorization-server`.

Backend services
: A server-to-server client authenticates with a signed JWT and receives `system/` scopes.
  See {doc}`../guides/backend-services`.

## Scopes

A scope says what a token allows: `patient/Observation.rs` reads and searches the launch
patient's observations; `user/*.cruds` lets the user do anything they may do themselves;
`system/` scopes are for backend services. SMART v2 adds granular scopes such as
`patient/Observation.rs?category=laboratory`. Identity and launch scopes (`openid`,
`fhirUser`, `launch/patient`, `offline_access`) ask for context instead of data. See
{doc}`../guides/scopes`.

## Tokens

The authorization server issues a short-lived **access token** (a signed JWT, RFC 9068, also
recorded so it can be revoked), an **ID token** when `openid` was granted, and a **refresh
token** for `offline_access` or `online_access`. Resource servers check access tokens in
process, by introspection, or by signature. See {doc}`../guides/tokens`.

## Where each piece lives

| Package | What it does |
|---|---|
| {py:mod}`fracm.scopes` | Parse scopes, decide access, negotiate grants. Pure Python. |
| {py:mod}`fracm.config` | Typed, validated settings for every component. |
| {py:mod}`fracm.server` | `smart_server`: wires everything below into FastAPI routers. |
| {py:mod}`fracm.discovery` | The `.well-known/smart-configuration` document. |
| {py:mod}`fracm.clients`, {py:mod}`fracm.admin` | The client registry and its admin API. |
| {py:mod}`fracm.registration` | RFC 7591/7592 dynamic registration. |
| {py:mod}`fracm.authz`, {py:mod}`fracm.ui` | `/authorize`, sessions, consent, launches and the default UI. |
| {py:mod}`fracm.tokens`, {py:mod}`fracm.token_endpoint` | Token issuance, refresh and `/token`. |
| {py:mod}`fracm.keys`, {py:mod}`fracm.jose` | Signing keys and rotation; JWK and JWKS handling. |
| {py:mod}`fracm.introspection`, {py:mod}`fracm.revocation`, {py:mod}`fracm.resource_servers` | RFC 7662, RFC 7009 and the resource servers allowed to introspect. |
| {py:mod}`fracm.guard` | The resource-server guard and its conformance kit. |
| {py:mod}`fracm.appstate` | App State (experimental). |
| {py:mod}`fracm.db`, {py:mod}`fracm.storage` | PostgreSQL storage, migrations and the storage Protocols. |

## Next steps

- {doc}`quickstart`: run a server and get your first token.
