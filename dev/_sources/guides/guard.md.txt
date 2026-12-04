---
myst:
  html_meta:
    description: "Protect your FHIR server with fracm's resource-server guard: token validation, scopes, patient context, granular constraints and a conformance kit."
---
# Protecting a FHIR server with the guard

## Purpose

{py:mod}`fracm.guard` enforces SMART tokens and scopes in front of your own FHIR application.
It is raw ASGI middleware, so it works with FastAPI, Starlette or any ASGI server, and it covers
whole FHIR base paths, so no route can be forgotten.

## Prerequisites

- A FHIR server written as an ASGI application.
- Either the fracm authorization server in the same process, or the address of an
  authorization server to introspect against or whose keys to trust.

## Example

When the authorization server runs in the same process, `server.guard()` validates tokens
against its records directly, so revocation is immediate. The demo protects its in-memory FHIR
server this way:

```{literalinclude} ../../examples/smart_server.py
:language: python
:start-after: "# docs: start guard"
:end-before: "# docs: end guard"
```

A FHIR server in another process configures {py:class}`~fracm.config.GuardSettings` and a
validator instead:

```{doctest}
>>> from pydantic import SecretStr
>>> from fracm.config import GuardEndpoint, GuardSettings
>>> from fracm.guard import EnforcementCapabilities, Guard, GuardMiddleware, IntrospectionValidator
>>> settings = GuardSettings(
...     issuer="https://auth.example.org",
...     endpoints=(GuardEndpoint(base_url="https://ehr.example.org/fhir"),),
...     validation="introspection",
...     introspection_endpoint="https://auth.example.org/introspect",
...     resource_server_credential=SecretStr("credential-from-the-admin-api"),
... )
>>> guard = Guard(settings=settings, validator=IntrospectionValidator(settings=settings))
>>> async def fhir_app(scope, receive, send): ...
>>> app = GuardMiddleware(
...     fhir_app,
...     guard=guard,
...     capabilities=EnforcementCapabilities(patient_membership=True, search_constraints=True),
... )
```

### Required constraints

Some rules need stored data: does this Observation belong to the launch patient? Is it in the
granted category? The guard hands these to your FHIR server as required constraints in
{py:func}`fracm.guard.access_context`. Apply each one in your data access, then acknowledge
it. The conformance kit's reference server shows both halves:

```{literalinclude} ../../src/fracm/guard/testing/server.py
:language: python
:pyobject: ReferenceFhirServer._allowed
```

```{literalinclude} ../../src/fracm/guard/testing/server.py
:language: python
:pyobject: ReferenceFhirServer.__call__
```

A constraint left unacknowledged turns the response into a 500 before any byte leaves. A
server that did not declare a kind of constraint in {py:class}`~fracm.guard.EnforcementCapabilities`
never receives a request that needs it: the guard refuses it instead.

### Conformance kit

{py:func}`fracm.guard.testing.run_conformance` runs scenarios against your guarded application
and reports every case where data of another patient or category leaked. Implement a
{py:class}`~fracm.guard.testing.Seeder` that loads its fixtures into your store and a
{py:class}`~fracm.guard.testing.TokenSource` that issues tokens, then run it in your test
suite.

## Configuration

- **Validation** ({py:attr}`~fracm.config.GuardSettings.validation`): `in-process`
  (immediate revocation), `introspection` (no caching by default; `introspection_cache_seconds`
  up to 60) or `local-jwt` (signature check; revocation seen only at expiry).
- **Tokens** come from `Authorization: Bearer`. `allow_query_token` and `allow_form_token` are
  off by default.
- **Policies**: {py:class}`~fracm.guard.OperationPolicy` (operations, batches, transactions,
  system-level search), {py:class}`~fracm.guard.UserAccessPolicy` (requests allowed only by
  `user/` scopes) and {py:class}`~fracm.guard.SharedResourcePolicy`. Without a policy, those
  requests are refused.
- **Excluded paths**: {py:attr}`~fracm.config.GuardEndpoint.excluded_paths` passes paths such as
  App State's `Basic` through untouched.
- **Events**: {py:class}`~fracm.guard.GuardEventListener` receives every decision with its
  reason.

## Security considerations

- Every failure answers 401 with an RFC 6750 challenge; an unreachable authorization server
  answers 503: the guard fails closed.
- Refusals are 403 `insufficient_scope` naming a scope that would allow the request.
  Diagnostics are fixed texts; reasons go only to your event listener.
- `patient/` searches are narrowed to the launch patient; other patients named in the URL,
  the search or a write body are refused. Shared types are readable only when a scope names
  them.
- Request bodies are read up to `max_body_bytes`; larger bodies are refused.

## Specification references

- {spec}`scopes-and-launch-context.html`
- {rfc}`6750`, {rfc}`7662`

## Next steps

- {doc}`introspection-revocation`: register the FHIR server for introspection.
- {doc}`../reference/errors`: every status the guard returns.
