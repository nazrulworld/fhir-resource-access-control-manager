---
fracm_status: experimental
myst:
  html_meta:
    description: "Serve SMART App State: a hosted FHIR Basic endpoint where apps keep small pieces of their own state, with trust, limits and retention."
---
# App State

## Purpose

SMART *Persisting App State* lets apps keep small pieces of state (preferences, encrypted keys,
configuration) in the EHR as FHIR `Basic` records, each tagged with a code the app chooses
(`system|code`) and optionally tied to one subject: a patient or the app's user.
{py:mod}`fracm.appstate` serves this endpoint and enforces who may reach what.

## Prerequisites

- The authorization server ({doc}`authorization-server`) and PostgreSQL, or your own
  {py:class}`~fracm.appstate.AppStateStore`.
- Apps holding tokens with `Basic` scopes, for example `patient/Basic.cruds`.

## Example

Enable it in the settings, here at its own address:

```{literalinclude} ../../examples/smart_server.py
:language: python
:start-after: "# docs: start settings"
:end-before: "# docs: end settings"
```

and give the server a store (the `app_state_store=SqlAppStateStore(engine)` argument in the
server region of {doc}`authorization-server`). The limits are settings:

```{doctest}
>>> from fracm.config import AppStateSettings
>>> app_state = AppStateSettings(enabled=True, url="https://ehr.example.org/appstate")
>>> app_state.max_body_bytes, app_state.max_records_per_subject, app_state.retention_grace.days
(262144, 100, 30)
```

Run the retention cleanup at least daily, for example from a scheduler:

```{code-block} python
:class: fragment
:caption: Not executed here: needs a running server; the test suite covers cleanup()

report = await server.app_state.cleanup()
```

## Configuration

- **Endpoint**: `POST /Basic`, `GET /Basic?code=&subject=` (or `subject:missing=true` for
  global state), `PUT /Basic/{id}` and `DELETE /Basic/{id}` with `If-Match`. By default it lives
  at its own address, advertised as an `associated_endpoints` entry with `smart-app-state`;
  apps use the token they hold for the FHIR server.
- **Under the FHIR base**: set `url=None` to serve `{fhir-base}/Basic`. If that base is guarded,
  add `excluded_paths=("Basic",)` to its {py:class}`~fracm.config.GuardEndpoint`, and mount
  the App State router before your FHIR application.
- **Limits**: 256 KB per body, 100 records per app and subject, text extensions only, and the
  five subject types of the specification; all configurable in
  {py:class}`~fracm.config.AppStateSettings`.
- **Your own store**: implement {py:class}`~fracm.appstate.AppStateStore` (exact matching and
  an atomic compare-and-set on the version) to keep records in your FHIR database; fracm still
  enforces every rule.
- **CORS**: browser apps calling App State from another origin need your CORS middleware on
  the App State path.

## Security considerations

Three checks must agree before any request is served:

1. The subject must be the patient in context, the token's `fhirUser`, or absent (global).
2. The app must be **trusted** with the code: set `fracm_app_state_trust` on the client through
   the admin API, or rely on the default, which is every code whose `system` has the app's
   single verified origin (its redirect URIs, or its `jwks_uri` for backend services), for
   patient and user state only, never global ({py:func}`fracm.appstate.effective_trust`).
3. The token's `Basic` scopes must allow the interaction (`patient/Basic.cruds`, or narrowed
   such as `patient/Basic.s?code=https://app.example.org/state|keys`).

Refusals never reveal whether state exists: a fixed 403, or 412 for ids the app may not reach.
Reads by id and history are not offered (405), so ids cannot be probed. When no registered app
is trusted with a code any more, its records are kept for `retention_grace` and then removed by
`cleanup()`; the period starts at the first cleanup run that sees the code orphaned.

## Specification references

- {spec}`app-state.html`

## Next steps

- {doc}`../conformance/experimental`: what "experimental" means for this API.
