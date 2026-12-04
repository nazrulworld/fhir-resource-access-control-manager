---
myst:
  html_meta:
    description: "Let SMART apps register themselves with RFC 7591/7592 dynamic registration, controlled by initial access tokens and policy profiles."
---
# Dynamic client registration

## Purpose

{py:mod}`fracm.registration` implements RFC 7591 registration and RFC 7592 management, so apps
can register themselves at `/register` and later read, update or delete their registration.

## Prerequisites

The client registry ({doc}`client-registry`) and `registration_endpoint` set in the settings.

## Example

Policy profiles decide what a registration may ask for. The `default` profile allows
everything the server supports; the built-in `open` profile is restrictive:

```{doctest}
>>> from datetime import timedelta
>>> from fracm.config import OPEN_PROFILE, PolicyProfile, RegistrationSettings
>>> from fracm.oauth import ClientType
>>> from fracm.scopes import render_scopes
>>> render_scopes(OPEN_PROFILE.scope_ceiling)
'openid fhirUser launch launch/patient offline_access online_access patient/*.rs'
>>> apps = PolicyProfile(
...     client_types=frozenset({ClientType.PUBLIC}),
...     scope_ceiling="launch/patient openid fhirUser patient/*.rs",
...     secret_lifetime=timedelta(days=90),
... )
>>> registration = RegistrationSettings(enabled=True, profiles={"default": PolicyProfile(), "apps": apps})
>>> sorted(registration.profiles)
['apps', 'default']
```

Mount the router next to the admin API (which issues initial access tokens):

```{literalinclude} ../../examples/minimal_server.py
:language: python
:start-after: "# docs: start app"
:end-before: "# docs: end app"
```

An administrator issues an initial access token (`POST /admin/initial-access-tokens`, naming a
profile); the app sends it as a Bearer token with its metadata to `POST /register` and receives
its `client_id`, a secret if it is symmetric, and a registration access token for RFC 7592.

## Configuration

{py:class}`~fracm.config.RegistrationSettings`:

- `initial_access_tokens` (default on): registrations need a token from the admin API.
- `open_registration` (default off): also accept registrations without one, limited by
  `open_profile`.
- `trusted_statement_issuers`: accept RFC 7591 software statements signed by these issuers;
  each names the profile applied.
- `profiles`: named {py:class}`~fracm.config.PolicyProfile` objects that limit client types,
  grant types, scopes and audiences, set secret lifetimes, require fields and fill defaults.
- `registration_access_token_rotation`: rotate the RFC 7592 token on every use.

## Security considerations

- Initial access tokens are required by default; open registration is opt-in and restricted.
- Requested metadata is narrowed to the profile, never widened: scopes beyond the ceiling are
  removed, other grant types dropped.
- Software statements are verified against the trusted issuer's keys (inline or fetched with
  the SSRF-safe fetcher).
- An RFC 7592 self-update keeps administrator-set fields (`fracm_pre_authorized`,
  `fracm_app_state_trust`); apps cannot grant them to themselves.
- Registration and initial access tokens are stored as hashes.

## Specification references

- {rfc}`7591`, {rfc}`7592`
- {spec}`app-launch.html#register-app-with-ehr`

## Next steps

- {doc}`client-authentication`: how registered clients authenticate.
