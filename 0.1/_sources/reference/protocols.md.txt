---
myst:
  html_meta:
    description: "Every extension point of fracm: the Protocols you implement to plug in your users, consent, storage, keys and policies."
---
# Extension points

fracm is a library, not a server: everything that differs between deployments goes through a
`typing.Protocol` you implement. fracm ships a working default for most of them; replace any
default by passing your own object. Each name links to its full reference.

## Users, consent and launches

| Protocol | You implement it to |
|---|---|
| {py:class}`fracm.authz.UserAuthenticator` | sign users in: fracm renders the form, you check the credentials |
| {py:class}`fracm.authz.UserDirectory` | resolve the user's `fhirUser`, and the patients and encounters they may pick |
| {py:class}`fracm.authz.ConsentPolicy` | decide whether the user must approve the requested scopes (default {py:class}`~fracm.authz.DefaultConsentPolicy`) |
| {py:class}`fracm.authz.ScopePolicy` | narrow the scopes a user may grant (default {py:class}`~fracm.authz.IdentityScopePolicy`) |
| {py:class}`fracm.authz.LaunchAuthorizer` | decide whether a signed-in user may use an EHR launch (default {py:class}`~fracm.authz.SameUserLaunchAuthorizer`) |
| {py:class}`fracm.authz.AuthorizationEventListener` | audit sign-ins, consents, codes and launches |

## Clients and registration

| Protocol | You implement it to |
|---|---|
| {py:class}`fracm.clients.SecretHasher` | hash client secrets differently (default {py:class}`~fracm.clients.Argon2idHasher`) |
| {py:class}`fracm.clients.ListenerErrorHandler` | handle a failing client lifecycle listener |
| {py:class}`fracm.storage.ClientEventListener` | react to client creation, change, rotation or deletion |

## Storage

The default implementations live in {py:mod}`fracm.db` (PostgreSQL) and
{py:class}`fracm.storage.InMemoryStore` (tests).

| Protocol | You implement it to |
|---|---|
| {py:class}`fracm.storage.UnitOfWork` | group repository calls in one transaction |
| {py:class}`fracm.storage.ClientRepository` | store client records and secret verifiers |
| {py:class}`fracm.storage.InitialAccessTokenRepository` | store initial access tokens |
| {py:class}`fracm.storage.RegistrationTokenRepository` | store RFC 7592 registration access tokens |
| {py:class}`fracm.storage.Clock` | control time in tests (default {py:class}`~fracm.storage.SystemClock`) |

## Keys and tokens

| Protocol | You implement it to |
|---|---|
| {py:class}`fracm.keys.KeyProvider` | sign tokens with your own key management (defaults {py:class}`~fracm.keys.DatabaseKeyProvider`, {py:class}`~fracm.keys.StaticKeyProvider`) |
| {py:class}`fracm.jose.KeySetCache` | share fetched client JWK Sets between workers (default {py:class}`~fracm.jose.InMemoryKeySetCache`) |
| {py:class}`fracm.jose.KeySetProvider` | fetch client JWK Sets differently (default {py:class}`~fracm.jose.JwksFetcher`) |
| {py:class}`fracm.token_endpoint.AssertionVerifier` | verify `private_key_jwt` assertions differently (default {py:class}`~fracm.token_endpoint.PrivateKeyJwtVerifier`) |
| {py:class}`fracm.resource_servers.ResourceServerAuthenticator` | authenticate introspection callers differently |

## Resource-server guard

| Protocol | You implement it to |
|---|---|
| {py:class}`fracm.guard.TokenValidator` | validate tokens your own way (defaults {py:class}`~fracm.guard.InProcessValidator`, {py:class}`~fracm.guard.IntrospectionValidator`, {py:class}`~fracm.guard.LocalJwtValidator`) |
| {py:class}`fracm.guard.RequestParser` | map unusual URLs to FHIR interactions |
| {py:class}`fracm.guard.OperationPolicy` | allow operations, batches, transactions and system-level search |
| {py:class}`fracm.guard.UserAccessPolicy` | confirm requests allowed only by `user/` scopes |
| {py:class}`fracm.guard.SharedResourcePolicy` | restrict reads of shared types further |
| {py:class}`fracm.guard.GuardEventListener` | audit guard decisions |
| {py:class}`fracm.guard.testing.Seeder` | load the conformance kit's fixtures into your FHIR store |
| {py:class}`fracm.guard.testing.TokenSource` | issue tokens for the conformance kit |

## App State (experimental)

```{experimental}
```

| Protocol | You implement it to |
|---|---|
| {py:class}`fracm.appstate.AppStateStore` | keep App State records in your FHIR database (defaults {py:class}`~fracm.db.SqlAppStateStore`, {py:class}`~fracm.appstate.InMemoryAppStateStore`) |
| {py:class}`fracm.appstate.AppStateEventListener` | audit App State changes |

## User-access brands

| Protocol | You implement it to |
|---|---|
| {py:class}`fracm.brands.BrandStore` | keep brands, portals and endpoints in your own customer database (defaults {py:class}`~fracm.db.SqlBrandStore`, {py:class}`~fracm.brands.InMemoryBrandStore`); return a new revision after every change, direct edits included |
| {py:class}`fracm.brands.BrandEventListener` | audit brand changes and publication failures |
