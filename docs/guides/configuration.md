---
myst:
  html_meta:
    description: "How fracm's settings objects fit together, how they are validated, and where each part of a deployment is configured."
---
# Configuration

## Purpose

Every fracm component is configured with typed, frozen settings objects from
{py:mod}`fracm.config`. They are passed explicitly; fracm keeps no global state and reads no
environment variables. This guide shows how the objects fit together. Every field is listed in
{doc}`../reference/settings`.

## Prerequisites

None. Settings are plain Pydantic models and can be built anywhere, for example from your own
environment or secrets manager.

## Example

{py:class}`~fracm.config.AuthorizationServerSettings` is the root for the authorization
server. It holds the endpoint URLs, the capabilities, and one nested object per component:

```{literalinclude} ../../examples/smart_server.py
:language: python
:start-after: "# docs: start settings"
:end-before: "# docs: end settings"
```

Settings are validated when they are built. Every problem is reported at once, in one
{py:class}`~fracm.config.ConfigurationError`:

```{doctest}
>>> from fracm.config import AuthorizationServerSettings, ConfigurationError, FhirEndpointSettings
>>> try:
...     AuthorizationServerSettings(
...         token_endpoint="http://auth.example.org/token",
...         capabilities=frozenset({"launch-ehr", "sso-openid-connect"}),
...         endpoints=(FhirEndpointSettings(base_url="https://ehr.example.org/fhir"),),
...     )
... except ConfigurationError as error:
...     print(error)
invalid configuration:
- token_endpoint must be an absolute https URL: 'http://auth.example.org/token'
- endpoint 'https://ehr.example.org/fhir': enable at least one client-* capability
- endpoint 'https://ehr.example.org/fhir': launch-ehr/launch-standalone require authorization_endpoint
- endpoint 'https://ehr.example.org/fhir': sso-openid-connect requires issuer
- endpoint 'https://ehr.example.org/fhir': sso-openid-connect requires jwks_uri
```

## Configuration

| Object | Configures | Guide |
|---|---|---|
| {py:class}`~fracm.config.AuthorizationServerSettings` | URLs, capabilities, backend services, and the objects below | {doc}`authorization-server` |
| {py:class}`~fracm.config.FhirEndpointSettings` | one FHIR base URL: scopes, FHIR version, brands, associated endpoints | {doc}`discovery` |
| {py:class}`~fracm.config.TokenSettings` | token lifetimes | {doc}`tokens` |
| {py:class}`~fracm.config.SessionSettings` | sign-in sessions, transactions, launches, consent memory | {doc}`authorization-server` |
| {py:class}`~fracm.config.KeySettings` | signing-key rotation and master keys | {doc}`keys` |
| {py:class}`~fracm.config.UiSettings` | the default UI: locales, theme, templates | {doc}`ui` |
| {py:class}`~fracm.config.RegistrationSettings` | dynamic registration and its policy profiles | {doc}`dynamic-registration` |
| {py:class}`~fracm.config.JwksFetchSettings` | fetching client JWK Sets | {doc}`client-authentication` |
| {py:class}`~fracm.config.AppStateSettings` | App State (experimental) | {doc}`app-state` |
| {py:class}`~fracm.config.GuardSettings` | the resource-server guard, independent of the above | {doc}`guard` |

## Security considerations

- Secrets ({py:attr}`fracm.config.KeySettings.master_keys`, the guard's resource-server
  credential) are `SecretStr`; they never appear in `repr` or logs. Load them from a secret
  store, not from source code.
- Development switches (`allow_http_loopback`, `allow_insecure_dev_authenticator`) must stay
  off in production. See {doc}`deployment`.
- Lifetimes have upper bounds the specification or fracm's security policy requires: for
  example authorization codes live at most 60 seconds and backend-services tokens at most 300.

## Specification references

- {spec}`conformance.html`: what the discovery document derived from these settings contains.

## Next steps

- {doc}`authorization-server`: use the settings to build the server.
