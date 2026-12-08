---
myst:
  html_meta:
    description: "Serve the SMART .well-known/smart-configuration document for every FHIR base URL, with caching, CORS and capability checks."
---
# Discovery

## Purpose

Every SMART FHIR server publishes `{fhir-base}/.well-known/smart-configuration`, telling apps
where to authorize, which scopes and client types are supported, and what the server can do.
{py:mod}`fracm.discovery` builds the document from your settings and serves it.

## Prerequisites

An {py:class}`~fracm.config.AuthorizationServerSettings` with at least one FHIR endpoint.

## Example

Build the document without a server, for example in a test:

```{doctest}
>>> from fracm.config import AuthorizationServerSettings, FhirEndpointSettings
>>> from fracm.discovery import build_smart_configuration
>>> settings = AuthorizationServerSettings(
...     issuer="https://auth.example.org",
...     token_endpoint="https://auth.example.org/token",
...     authorization_endpoint="https://auth.example.org/authorize",
...     capabilities=frozenset({"launch-standalone", "client-public",
...         "context-standalone-patient", "permission-patient", "permission-v2"}),
...     endpoints=(FhirEndpointSettings(
...         base_url="https://ehr.example.org/fhir",
...         scopes_supported="launch/patient patient/*.rs"),),
... )
>>> document = build_smart_configuration(settings, settings.endpoints[0])
>>> document["capabilities"]
['authorize-post', 'client-public', 'context-standalone-patient', 'launch-standalone', 'permission-patient', 'permission-v2']
>>> document["code_challenge_methods_supported"]
['S256']
>>> document["grant_types_supported"], document["token_endpoint_auth_methods_supported"]
(['authorization_code'], ['none'])
```

Serve it for every configured endpoint by mounting the router, as the minimal example does:

```{literalinclude} ../../examples/minimal_server.py
:language: python
:start-after: "# docs: start app"
:end-before: "# docs: end app"
```

## Configuration

- {py:attr}`~fracm.config.AuthorizationServerSettings.capabilities` applies to every endpoint;
  {py:attr}`~fracm.config.FhirEndpointSettings.capabilities` overrides it for one endpoint.
- Grant types and client authentication methods are derived from the capabilities (and
  `backend_services_enabled`); add others with `extra_grant_types` and `extra_auth_methods`.
- `introspection_endpoint`, `revocation_endpoint`, `registration_endpoint` and
  `management_endpoint` are advertised only when set. Set them only for endpoints you mount.
- `discovery_max_age` sets `Cache-Control: max-age`.
- User-access brands: `user_access_brand_bundle` and `user_access_brand_identifier`. With
  brands enabled they are derived from the published Brand Bundle ({doc}`brands`); set them
  in the endpoint settings only for a bundle published elsewhere.
- `associated_endpoints` lists endpoints sharing this authorization (experimental).

All settings are listed in {doc}`../reference/settings`.

## Security considerations

- Every URL must be absolute `https`. `allow_http_loopback` relaxes this for `localhost` only,
  for development.
- Settings are validated when built, and every problem is reported at once: for example a
  launch capability without an `authorization_endpoint`, or `sso-openid-connect` without
  `issuer` and `jwks_uri`.
- The document is public, cacheable (strong `ETag`, `Cache-Control`) and served with CORS so
  browser apps can read it.

## Specification references

- {spec}`conformance.html`: the discovery document and capabilities.
- {rfc}`8414`: OAuth 2.0 authorization server metadata.

## Next steps

- {doc}`client-registry`: register the apps that will use these endpoints.
