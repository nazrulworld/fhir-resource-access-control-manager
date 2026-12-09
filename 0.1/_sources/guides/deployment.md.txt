---
myst:
  html_meta:
    description: "A production checklist for fracm deployments: TLS, secrets, authentication, workers, key rotation, scheduled jobs, CORS and logging."
---
# Deployment checklist

## Purpose

The demo servers trade safety for convenience. This page lists what to change before real
users and real patient data reach a fracm deployment.

## Prerequisites

A working configuration ({doc}`configuration`) and a database ({doc}`database`).

## Example

Production settings use `https` everywhere; the loopback exception is off by default and
plain HTTP is refused:

```{doctest}
>>> from fracm.config import AuthorizationServerSettings, ConfigurationError, FhirEndpointSettings
>>> try:
...     AuthorizationServerSettings(
...         token_endpoint="http://localhost:8000/token",
...         capabilities=frozenset({"client-public"}),
...         endpoints=(FhirEndpointSettings(base_url="https://ehr.example.org/fhir"),),
...     )
... except ConfigurationError as error:
...     print(error)
invalid configuration:
- token_endpoint must be an absolute https URL: 'http://localhost:8000/token'
```

## Configuration

Before going live:

1. **TLS everywhere.** All URLs are `https`; `allow_http_loopback` is off. Terminate TLS at your
   proxy and forward the original scheme and host to the application.
2. **Your own authentication.** Replace {py:class}`~fracm.authz.DevUserAuthenticator` with a
   {py:class}`~fracm.authz.UserAuthenticator` backed by your identity provider, and keep
   `allow_insecure_dev_authenticator` off.
3. **Admin API.** Protect it with a real authorizer (SSO, mutual TLS, network restrictions),
   not a static token. Mount it where only administrators can reach it.
4. **Secrets.** Load master keys and resource-server credentials from a secret store. Keep old
   master key ids until no key encrypted under them remains.
5. **Database.** Run `python -m fracm.db upgrade` and `check` in the deployment pipeline. Use a
   dedicated database user.
6. **Workers.** Any number of instances may share the database. Each runs `server.lifespan`,
   which checks keys and rotates them; rotation is safe to run concurrently.
7. **Scheduled jobs.** If App State is enabled, run `server.app_state.cleanup()` at least daily.
8. **Shared JWKS cache.** With several workers, plug a shared
   {py:class}`~fracm.jose.KeySetCache` so client keys are not fetched once per worker.
9. **CORS.** Discovery is served with CORS. Browser apps calling `/token`, App State or your
   FHIR server from another origin need your CORS middleware on those paths.
10. **Monitoring.** Subscribe {py:class}`~fracm.authz.AuthorizationEventListener`,
    {py:class}`~fracm.guard.GuardEventListener` and App State listeners to your audit log.

## Security considerations

- fracm never logs secrets, tokens or assertions; keep your own logging of request bodies and
  `Authorization` headers off for fracm's paths.
- Default lifetimes are deliberately short (codes ≤ 60 s, backend tokens ≤ 300 s, access tokens
  1 h); lengthen them only with a reason.
- Review {doc}`../conformance/security` and {doc}`../conformance/deviations` with your security
  team.

## Specification references

- {spec}`app-launch.html#considerations-for-pkce-support`
- {rfc}`6819` (OAuth 2.0 threat model), {rfc}`9700` (OAuth 2.0 security best current practice)

## Next steps

- {doc}`../conformance/security`: the security model in detail.
