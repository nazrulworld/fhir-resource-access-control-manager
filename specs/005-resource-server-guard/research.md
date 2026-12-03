# Research: Resource-Server Guard

**Feature**: 005-resource-server-guard | **Date**: 2026-12-03

Decisions build on features 001 (scopes, `check_access`), 002 (config, jose), 003 (tokens, keys)
and 004 (`TokenInspector`, introspection, resource servers). The clarifications of 2026-12-03 fix
the shape: **embedded only**, **request checks plus a required enforcement interface**, request
bodies read for writes, `user/` fail closed, explicitly named shared types readable, no
introspection caching by default (≤ 60 s opt-in), mixed searches narrowed.

## R1. Dependencies

**Decision**: no new runtime or test dependencies.

- JSON request bodies are parsed with the standard library (FR-013a needs references only, not
  validated FHIR models).
- Remote introspection and remote JWKS use `httpx` (already a runtime dependency).
- Patient-compartment data is generated at development time from HL7's published
  CompartmentDefinition resources and committed (R4).

**Alternatives considered**: parsing bodies with `fhir.resources` models. Rejected: full model
validation costs milliseconds per request (SC-005), rejects extensions some servers accept, and
the guard only needs references.

## R2. Package layout

| Module | Responsibility | Framework-free? |
|---|---|---|
| `fracm.guard.request` | Parse an HTTP request on a FHIR base URL into a `FhirRequest` (interaction, type, id, compartment, search params, conditional, operation, batch) | yes |
| `fracm.guard.validation` | `TokenValidator` Protocol; `InProcessValidator` (feature 004 `TokenInspector`), `LocalJwtValidator`, `IntrospectionValidator` | yes |
| `fracm.guard.decision` | `Guard.decide()`: scopes (feature 001 `check_access`), policies, patient context, granular constraints → `GuardDecision` | yes |
| `fracm.guard.narrowing` | Search narrowing and constraint matching (R6, R7) | yes |
| `fracm.guard.writes` | Patient references in write bodies (R8) | yes |
| `fracm.guard.context` | `AccessContext`, `RequiredConstraint`, `EnforcementCapabilities` | yes |
| `fracm.guard.policies` | Policy Protocols and fail-closed defaults | yes |
| `fracm.guard.asgi` | `GuardMiddleware`: a raw ASGI middleware (no Starlette import) | yes |
| `fracm.guard.testing` | Conformance kit: reference FHIR server and scenario runner (FR-022) | yes (httpx only) |
| `fracm.fhir.compartments` | Generated Patient-compartment table for R4 and R5 | yes |

`guard` is added to the architecture test's pure-package list. The middleware speaks raw ASGI
(`scope`, `receive`, `send`), so it works with FastAPI, Starlette or any ASGI FHIR server and
needs no web-framework import.

**Alternatives considered**: a FastAPI dependency per route. Rejected: integrators would have to
annotate every handler, and a forgotten route would be unprotected (fail open). A middleware
covering the whole FHIR base path cannot be forgotten per route (SC-006).

## R3. Request mapping (FHIR RESTful API grammar)

**Decision**: `parse_fhir_request(method, path, query, base)` covers the FHIR R4/R5 REST grammar:

| Request | Interaction |
|---|---|
| `GET [type]/[id]` | read |
| `GET [type]/[id]/_history/[vid]` | vread |
| `GET [type]/[id]/_history`, `GET [type]/_history`, `GET _history` | history (instance/type/system) |
| `GET [type]?…`, `POST [type]/_search` (form body) | search-type |
| `GET ?…`, `POST _search` | search-system |
| `GET Patient/[id]/[type]?…` | search-type within the Patient compartment |
| `POST [type]` | create (conditional when `If-None-Exist`) |
| `PUT [type]/[id]` / `PUT [type]?…` | update / conditional update |
| `PATCH [type]/[id]` / `PATCH [type]?…` | patch / conditional patch |
| `DELETE [type]/[id]` / `DELETE [type]?…` | delete / conditional delete |
| `[type]/[id]/$op`, `[type]/$op`, `$op` | operation |
| `POST` on the base with a `Bundle` | batch or transaction (from `Bundle.type`) |
| `GET metadata`, `GET .well-known/smart-configuration` | public (no token, FR-005) |

Unknown resource types (checked with the feature 001 registry for the endpoint's FHIR version)
and unparsable paths → 400 `OperationOutcome` before any scope decision. The parser is
replaceable: `Guard` takes any `RequestParser` (FR-020), defaulting to `parse_fhir_request`.

- `POST _search` bodies are form-encoded and merged with the query string (FHIR §3.1.0.10.2).
- Conditional create/update/patch/delete and `_has`, chained (`subject.name=`), reverse-chained
  and `_include:iterate` parameters under `patient/` scopes are refused unless they can be
  proven to stay within the patient (R6) (Edge Cases).
- `_include` / `_revinclude` targets are checked against scopes as reads of the target type;
  allowed includes carry the same required constraints (Edge Cases).

## R4. Token validation strategies (FR-001 to FR-006)

**Decision**: a `TokenValidator` Protocol with three implementations; each returns a
`ValidatedToken` (client, scopes, subject, `fhirUser`, launch context, `aud`, `exp`) or raises.

| Strategy | When | Revocation |
|---|---|---|
| `InProcessValidator` | authorization server in the same process | immediate (feature 004 `TokenInspector`: signature, record, client status) |
| `IntrospectionValidator` | remote authorization server | immediate by default; optional cache ≤ 60 s (FR-003) |
| `LocalJwtValidator` | remote, revocation not required | none: only at expiry; chosen explicitly |

- **Default** (spec assumption): `smart_server` deployments get `InProcessValidator`; standalone
  guards must choose explicitly (no implicit fail-open default).
- **Local JWT checks**: header `typ` `at+jwt`, RS256, `kid` from the authorization server's JWKS
  (in-process `KeyProvider` or remote `jwks_uri` fetched with feature 002's `JwksFetcher`, one
  refetch per unknown `kid`, `min_refetch_interval`), `iss`, `aud` equal to the FHIR base the
  request targets, `exp` (leeway 0 by default, configurable ≤ 60 s), `scope` present. Local JWTs
  do not carry `fhirContext` (feature 003 keeps it out of the token), so `AccessContext.fhir_context`
  is empty in this mode; documented.
- **Introspection**: RFC 7662 POST with the resource-server credential of feature 004 (Bearer).
  Responses validated: `active`, `aud` equals the targeted base. Cache keyed by SHA-256 of the
  token; entries live `min(cache_window, exp - now)`; inactive answers are never stored as active
  and are not cached at all (FR-003).
- **Fail closed**: any network error, timeout (default 2 s), 5xx or malformed answer from the
  authorization server → 503 with `Retry-After: 5` (FR-006); never 200.

**Alternatives considered**: local JWT as default for remote deployments. Rejected: feature 004
promises immediate revocation; the spec's default is introspection for remote guards.

## R5. Errors and challenges (RFC 6750 §3; FHIR OperationOutcome)

**Decision**:

| Situation | Status | `WWW-Authenticate` | Body |
|---|---|---|---|
| No credentials | 401 | `Bearer realm="<base>"` (no error code, RFC 6750 §3.1) | OperationOutcome `login` |
| Invalid / expired / revoked / foreign token | 401 | `Bearer realm="<base>", error="invalid_token"` | OperationOutcome `security`, fixed text |
| Scopes do not cover the request | 403 | `Bearer realm="<base>", error="insufficient_scope", scope="<needed>"` | OperationOutcome `forbidden` |
| Patient-context or policy refusal | 403 | none | OperationOutcome `forbidden`, fixed text that does not say whether a resource exists |
| Malformed FHIR request | 400 | none | OperationOutcome `invalid` |
| Authorization server unreachable | 503 | none | OperationOutcome `transient`, `Retry-After` |

Bodies are `application/fhir+json` `OperationOutcome`s with fixed diagnostics (no token
details). The `scope` attribute names one canonical v2 scope that would allow the request (for
example `patient/Observation.c`), rendered with feature 001's renderer (FR-008).

- `Patient/P2` read with a `patient/` token for P1 is refused by the guard itself (403): it
  refuses without looking, so it reveals nothing about P2.
- By-id reads of other compartment types cannot be decided from the URL; they become a required
  constraint and the FHIR server answers exactly as for a missing resource (FR-013).

## R6. Patient compartment and patient narrowing (FR-011 to FR-014)

**Decision**:

- `tools/gen_compartments.py` downloads `compartmentdefinition-patient.json` for FHIR 4.0.1 and
  5.0.0 from hl7.org at development time and generates `fracm/fhir/compartments.py`:
  `patient_compartment(version) -> Mapping[str, tuple[str, ...]]` (resource type → search
  parameters linking it to the patient; `{def}` for the Patient resource itself). The generated
  file records the source URLs and the download date. R4 deployments use the 4.0.1 definition.
- **Search narrowing**: for a compartment type, the client's patient-linking parameters
  (`patient`, `subject`, … with or without `:Patient`) are checked: all values must be the
  context patient (otherwise 403). If none is present, the guard adds one: `patient=<id>` when
  `patient` is a compartment parameter of the type, otherwise the first listed parameter as
  `<param>=Patient/<id>`. Adding one parameter yields a subset of the compartment, which is safe.
  `Patient/[id]/[type]` compartment searches are accepted only for the context patient.
- **Patient resource**: `GET Patient?…` is narrowed with `_id=<id>`; `Patient/<other>` → 403.
- **By-id interactions** on compartment types → required constraint `PatientMembership(<id>)`.
- **Shared types** (not in the compartment): read/search allowed without patient restriction only
  when a granted `patient/` scope names the type explicitly (not a wildcard); writes refused;
  `SharedResourcePolicy` may restrict further (FR-014).
- **No patient in context** with `patient/` scopes → 403 for every patient-level request.

**Alternatives considered**: compartment URLs (`Patient/P/Observation`) as the narrowing form.
Rejected: support varies across FHIR servers; plain search parameters are universal.

## R7. Granular constraints (FR-015, FR-016)

Feature 001 returns `ALLOW_WITH_CONSTRAINTS` with **alternatives** (OR) of constraint sets (AND).

**Decision**:

- **Searches**, rewritten by the guard when the alternatives are expressible as one FHIR query:
  - all alternatives constrain the same single parameter (`category=a` OR `category=b`) → the
    parameter is set to the allowed values; client values outside them are dropped; a search
    left with no allowed value → 403 `insufficient_scope` (clarification 5);
  - a single alternative with several parameters (`category=lab&status=final`) → each parameter
    is narrowed the same way;
  - anything else (alternatives over different parameters, modifiers such as `:not`, `:missing`,
    `:above`) cannot be expressed as one search → required constraint
    `SearchConstraint(alternatives)` when the FHIR server declares support, otherwise 403.
- **Token values**: a scope value `code` matches client `system|code` and `code`; a scope value
  `system|code` matches only that pair, and a client `code` is narrowed to `system|code`.
- **By-id reads, writes, includes** under constrained scopes → required `SearchConstraint`
  (the resource must match one alternative), or 403 when undeclared (FR-016).

## R8. Writes under `patient/` scopes (FR-013a)

**Decision**: for create, update and patch on compartment types, the guard buffers the request
body (JSON only: `application/fhir+json`, `application/json`; limit `max_body_bytes`, default
10 MiB → 413) and scans every `Reference.reference` in the resource:

- a reference to `Patient/<x>` (relative, or absolute with this FHIR base) with `x` not the
  context patient → 403;
- an absolute reference to `Patient/…` on another server → 403;
- a contained `Patient` resource → 403;
- the resource must reference `Patient/<context>` at least once (otherwise it would not be in the
  patient's compartment) → otherwise 403;
- `Patient` itself: update only of `Patient/<context>` with matching `id`; create → 403.
- **JSON Patch** (`application/json-patch+json`): operations whose `path` touches a reference to
  a patient, or that `add`/`replace` a value containing a Patient reference, are checked as
  above; `move`/`copy`/`remove` of such elements and **FHIRPath Patch** (`Parameters`) bodies are
  undecidable → required constraint `PatientMembership` on the resulting resource, or 403 when
  undeclared.
- **XML bodies** under `patient/` writes → required constraint, or 403 when undeclared.
- The buffered body is replayed unchanged to the FHIR server.

**Alternatives considered**: resolving compartment-linking elements through SearchParameter
FHIRPath expressions. Rejected for this feature: it needs a FHIRPath evaluator; the reference scan
is stricter (any other patient anywhere refuses) and suffices for isolation.

## R9. Enforcement interface (FR-016, FR-017, FR-022)

**Decision**:

- The FHIR server declares `EnforcementCapabilities(patient_membership: bool,
  search_constraints: bool)` when the middleware is created. Defaults: both False, so requests
  needing them are refused (fail closed).
- Allowed requests carry an `AccessContext` in the ASGI scope (`scope["fracm.guard"]`); helper
  `access_context(scope)` returns it (raises if the guard did not run: fail closed for handlers).
- `AccessContext.required` lists the constraints the server MUST apply; the server MUST call
  `context.acknowledge(constraint)` for each one it applied. The middleware checks before the
  response starts that every required constraint was acknowledged; otherwise it replaces the
  response with 500 OperationOutcome and emits a `CONSTRAINT_NOT_APPLIED` event. A handler that
  forgets a constraint therefore fails loudly, never leaks data.

**Alternatives considered**: trusting the declaration alone. Rejected: one forgotten handler would
silently bypass isolation; acknowledgement costs nothing and turns bugs into errors.

## R10. Policies (FR-009, FR-010, FR-014)

Protocols with fail-closed defaults:

| Policy | Decides | Default |
|---|---|---|
| `OperationPolicy` | `$operation`, batch, transaction, system-level search/history | refuse |
| `UserAccessPolicy` | requests allowed only by `user/` scopes | refuse (clarification 2) |
| `SharedResourcePolicy` | further restriction of explicitly named shared types | allow |

Each receives the `FhirRequest` and the `ValidatedToken` and returns allow / refuse (with an
optional message) and may add required constraints.

## R11. Settings and wiring (FR-019, FR-020, FR-021)

**Decision**: new optional `GuardSettings` in `fracm.config` (the guard can run without an
authorization server in the same process): `issuer`, `endpoints` (base URL + FHIR version),
`validation` (`in-process` | `introspection` | `local-jwt`), `introspection_endpoint`,
`resource_server_credential: SecretStr`, `jwks_uri`, `introspection_cache_seconds` (0–60,
default 0), `leeway_seconds` (0–60, default 0), `timeout_seconds`, `max_body_bytes`,
`allow_query_token` / `allow_form_token` (default False, FR-001).
`smart_server` gains an optional `guard_middleware()` helper building an in-process guard for its
own endpoints.

## R12. Events (FR-018, SC-008)

`GuardEventType`: `ALLOWED`, `REFUSED`, `TOKEN_REJECTED`, `UNAVAILABLE`,
`CONSTRAINT_NOT_APPLIED`; fields: client, user, interaction, resource type, base URL, outcome,
reason code. Never the token, its digest or its `jti`. Dispatch is skipped when no listener is
registered (hot path).

## R13. Testing strategy

- **Unit**: request parser (every row of R3, malformed paths), each validator (every rejection,
  cache rules, fail closed), decision table (feature 001 × contexts), narrowing (every R7 rule),
  write scanning (every R8 rule), acknowledgement enforcement.
- **Conformance kit** (`fracm.guard.testing`): an in-memory reference FHIR server implementing
  `EnforcementCapabilities(True, True)` and a scenario runner; the kit's own tests run every
  scenario against it and also against a deliberately broken server to prove the kit detects
  leaks (SC-003, SC-004, SC-006).
- **Catalogue**: `tests/conformance/guard.toml`: SMART scopes-and-launch-context rules
  (`SMART-GUARD-*`) and RFC 6750 (`RFC6750-*`), linked by `tools/traceability.py` (SC-007).
- **End to end**: `smart_server` + guard over the reference server: standalone, EHR, backend
  tokens; revocation visible immediately (in-process and introspection).
- **Benchmark**: guard overhead p95 < 5 ms with local validation (SC-005), measured per request.
- **Security**: leakage test over logs, events and error bodies (SC-008).
