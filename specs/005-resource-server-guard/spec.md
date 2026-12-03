# Feature Specification: Resource-Server Guard

**Feature Branch**: `005-resource-server-guard`

**Created**: 2026-12-03

**Status**: Draft

**Input**: User description: "Resource-server guard"

## Clarifications

### Session 2026-12-03

- Q: Is the guard embedded in the integrator's FHIR server, a reverse proxy in front of an
  existing FHIR server, or both? → A: Embedded only. The guard runs inside the integrator's own
  FHIR application; proxying an external FHIR server is out of scope.
- Q: Are patient isolation and granular constraints enforced by checking requests only, by also
  inspecting responses, or through hooks the FHIR server implements? → A: Request checks plus
  hooks: the guard checks and narrows the request itself, and hands every constraint it cannot
  verify from the request to the FHIR server through a required interface. The guard does not
  parse FHIR responses.
- Q: When a `patient/` token creates or updates a resource, who makes sure the resource in the
  request body belongs to the patient in context? → A: The guard reads the request body on
  create, update and patch and refuses writes whose patient reference is not the context patient;
  what it cannot determine from the body becomes a required constraint, or the write is refused
  when the FHIR server has not declared support.
- Q: When a token has `user/` scopes and no user-access policy is configured, should the guard
  allow on scopes alone or refuse? → A: Refuse (fail closed). `user/` requests need a configured
  user-access policy; a deployment that trusts scopes alone must say so through its policy.
- Q: May a `patient/` token that explicitly names a resource type outside the patient compartment
  (e.g. `patient/Medication.rs`) read those resources? → A: Yes for read and search when the
  type is named explicitly; wildcards do not extend to such types; writes are refused;
  deployments may restrict further.
- Q: May the guard reuse an introspection answer for a short time, and for how long by default?
  → A: No caching by default; deployments may configure a cache window of up to 60 seconds; a
  cached answer never outlives the token's expiry, and an inactive answer is never cached as
  active.
- Q: When a search asks for some granted and some ungranted values (e.g.
  `category=laboratory,vital-signs` with only `laboratory` granted), narrow or refuse? → A:
  Narrow: drop the ungranted values and search for the allowed part; refuse only when nothing
  allowed remains.

## Context

The authorization server (features 002-004) issues SMART access tokens. Nothing yet stops a FHIR
request that presents such a token from reading or writing data the token does not cover. The
**resource-server guard** is the enforcement point that sits in front of FHIR data: for every
request it decides whether the presented token is valid for this FHIR server and whether its
granted scopes and launch context permit this exact request, and it tells the FHIR server what the
caller is allowed to see.

It builds on the earlier features:

| Feature | What it provides here |
|---|---|
| 001 | Scope parsing and the access decision (deny, allow, allow with constraints, not determinable) for a FHIR interaction |
| 002 | Discovery and the configured FHIR base URLs |
| 003 | Signed access tokens, published signing keys, launch context (patient, encounter, `fhirContext`, `fhirUser`) |
| 004 | Token introspection, revocation, resource-server registration, the token inspector |

**Actors**:

- **Client application**: a SMART app or backend service calling the FHIR API with a bearer token.
- **FHIR server**: the integrator's own FHIR application, in which the guard is embedded. It may
  run in the same process as the authorization server or separately. It implements the
  enforcement interface for constraints the guard cannot verify from the request alone.
- **Integrator / operator**: wires the guard, chooses how tokens are validated, and supplies
  policy for decisions scopes cannot make (operations, batches, `user/` permissions).
- **Authorization server**: issues the tokens and, when asked, answers introspection.

**Deployment shape**: embedded. The guard is part of the integrator's FHIR application and runs
before its request handlers. It never forwards requests to another server and never parses FHIR
responses.

**Division of enforcement**: the guard decides everything the request and the token determine
(token validity, interaction and resource type against scopes, patient named in the URL or search,
search narrowing, and the patient referenced in the body of a write). What depends on stored data (which patient a resource belongs to, which
category it has) is passed to the FHIR server as **required constraints**, which it must apply
when it reads, searches or changes data. A FHIR server that has not declared support for a kind
of constraint never receives a request that needs it: the guard refuses that request instead.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Only valid tokens for this FHIR server reach FHIR data (Priority: P1)

A FHIR server protected by the guard receives a request. The guard reads the bearer token,
confirms it was issued by the trusted authorization server for this FHIR server, has not expired
or been revoked, and belongs to an active client. Requests without such a token are rejected
before any FHIR data is touched, with the standard bearer-token error so that clients know to
obtain a new token.

**Why this priority**: Without token validation nothing else in the guard is meaningful; it is
the minimum protection a SMART-enabled FHIR server needs.

**Independent Test**: Send requests with no token, a malformed token, an expired token, a revoked
token, a token for another FHIR server, and a valid token; only the last reaches the FHIR server.

**Acceptance Scenarios**:

1. **Given** a request without credentials, **When** it reaches a protected FHIR endpoint,
   **Then** it is rejected with 401 and a challenge naming the bearer scheme and the realm.
2. **Given** a token that is malformed, expired, signed by an unknown key, issued by another
   server, issued for a different FHIR server, or revoked, **When** it is presented, **Then** the
   request is rejected with 401 and error `invalid_token`, without saying which check failed.
3. **Given** a valid token for this FHIR server, **When** it is presented, **Then** the request
   continues to the scope checks with the token's client, scopes, subject and launch context
   available to the FHIR server.
4. **Given** a token presented in the query string or the form body, **When** the deployment has
   not enabled those methods, **Then** the request is rejected; only the `Authorization` header is
   accepted by default.
5. **Given** a revoked token, **When** the guard validates tokens with revocation checking,
   **Then** the revocation takes effect immediately by default, or within the configured cache
   window (at most 60 seconds) when the deployment enables caching.
6. **Given** the capability statement and the SMART discovery document of the FHIR server,
   **When** they are requested without a token, **Then** they are served (they are public by the
   SMART specification).

---

### User Story 2 - Scopes decide what each request may do (Priority: P2)

A token's granted scopes are compared with the FHIR request: the interaction (read, search,
create, update, patch, delete, history), the resource type and the access context (`patient/`,
`user/`, `system/`). Requests the scopes do not cover are refused with an insufficient-scope
error naming the scope that would be needed.

**Why this priority**: This is the access control the scopes exist for; it turns a valid token
into least-privilege access.

**Independent Test**: With tokens holding different scope sets, issue each kind of FHIR
interaction on several resource types and compare the outcome with the scope rules of the IG.

**Acceptance Scenarios**:

1. **Given** a token with `patient/Observation.rs`, **When** it reads or searches Observations,
   **Then** the request is allowed; **When** it creates an Observation or reads a Condition,
   **Then** it is rejected with 403 `insufficient_scope`.
2. **Given** a token with `system/*.rs` from a backend service, **When** it searches any resource
   type, **Then** the request is allowed and is not limited to one patient.
3. **Given** v1 scopes (`patient/Observation.read`), **When** the same requests are made,
   **Then** the outcome is the same as for their v2 equivalents.
4. **Given** a request that scopes cannot decide (a FHIR operation such as `$export`, a batch or a
   transaction, a system-level search), **When** it is made, **Then** the integrator's policy
   decides; without a policy the request is rejected.
5. **Given** a request for a resource type or interaction the token does not cover, **When** it is
   rejected, **Then** the response names a scope that would have allowed it.

---

### User Story 3 - Patient-context tokens only see their patient (Priority: P3)

A token with `patient/` scopes is bound to the patient chosen at launch. Every request it makes
must stay within that patient's data: reading another patient, or searching without restriction
to that patient, is refused or narrowed.

**Why this priority**: Patient isolation is the main privacy guarantee of SMART patient apps; a
patient app that can read other patients' records is a data breach.

**Independent Test**: Launch with patient P1, then read P1 and P2, search Observations with and
without a patient parameter, and read an Observation that belongs to P2 through a reference FHIR
server implementing the enforcement interface; only P1's data is returned.

**Acceptance Scenarios**:

1. **Given** a `patient/` token for P1, **When** it reads `Patient/P1`, **Then** it is allowed;
   **When** it reads `Patient/P2`, **Then** it is refused without revealing whether P2 exists.
2. **Given** a `patient/` token for P1, **When** it searches a resource type in the patient
   compartment, **Then** the search the FHIR server receives is restricted to P1 (the guard adds
   the patient restriction when the client did not name the patient).
3. **Given** a `patient/` token for P1, **When** it searches naming another patient, **Then** it
   is refused.
4. **Given** a `patient/` token for P1, **When** it reads, updates or deletes a single resource
   by id, **Then** the FHIR server receives the requirement "only if the resource belongs to P1"
   and refuses the request, exactly as for a missing resource, when it belongs to another patient.
5. **Given** a `patient/` token whose grant has no patient in context, **When** it makes any
   patient-level request, **Then** it is refused.
6. **Given** a resource type outside the patient compartment (for example `Medication` or
   `Practitioner`), **When** a token holding an explicit scope for that type
   (`patient/Medication.rs`) reads or searches it, **Then** the request is allowed without a
   patient restriction; **When** the token only holds a wildcard (`patient/*.rs`) or tries to
   create, update or delete such a resource, **Then** it is refused.
7. **Given** a `patient/` token for P1, **When** it creates or updates a resource whose body
   references patient P2 (or no patient where one is required), **Then** the guard refuses the
   write with 403 before the FHIR server is called.
8. **Given** a `patient/` token for P1, **When** it sends a patch whose effect on the patient
   reference cannot be determined from the request, **Then** the FHIR server receives the
   requirement "the patched resource must still belong to P1", or the patch is refused when the
   server has not declared support for that requirement.

---

### User Story 4 - Granular scopes narrow results (Priority: P4)

SMART v2 granular scopes (for example `patient/Observation.rs?category=laboratory`) allow only
the matching subset of a resource type. The guard makes sure searches and reads return nothing
outside that subset.

**Why this priority**: Granular scopes are how SMART v2 limits sensitive categories; feature 001
reports the constraints but leaves enforcement to this feature.

**Independent Test**: With a granular scope, search with no category, with the allowed category,
and with another category, and read individual resources of each category through a reference
FHIR server implementing the enforcement interface.

**Acceptance Scenarios**:

1. **Given** `patient/Observation.rs?category=laboratory`, **When** the client searches
   Observations without a category, **Then** the search the FHIR server receives is restricted to
   the laboratory category.
2. **Given** the same scope, **When** the client searches with `category=vital-signs`, **Then**
   the request is refused with `insufficient_scope`, because it asks only for data outside the
   grant; **When** it searches with `category=laboratory,vital-signs`, **Then** the search the
   FHIR server receives asks only for `laboratory`.
3. **Given** the same scope, **When** the client reads a single Observation by id, **Then** the
   FHIR server receives the requirement "only if category is laboratory" and refuses the read when
   the resource is in another category.
4. **Given** several granular scopes for the same resource type, **When** the client searches,
   **Then** results matching any of them are returned and nothing else.
5. **Given** a constraint that can only be checked against stored data, **When** the FHIR server
   has not declared that it enforces that kind of constraint, **Then** the request is refused
   rather than allowed unchecked.

---

### User Story 5 - The FHIR server knows who is calling (Priority: P5)

After the guard allows a request, the FHIR server can read the caller's identity and grant: the
client, the user (`fhirUser`), the patient and encounter in context, the granted scopes and the
constraints to apply. Integrators use this for auditing and for decisions scopes cannot express
(for example a clinician's own access rights for `user/` scopes).

**Why this priority**: Required for auditing and for `user/` scopes, but the guard already
protects data without it.

**Independent Test**: Make allowed requests with patient, user and backend tokens and check the
access context the FHIR server receives.

**Acceptance Scenarios**:

1. **Given** an allowed request, **When** the FHIR server handles it, **Then** it can obtain the
   client id, scopes, subject, `fhirUser`, patient, encounter and `fhirContext` of the token,
   and the required constraints it must apply.
2. **Given** a `user/` scope, **When** a request is allowed by scopes, **Then** the integrator's
   user-access policy is consulted before the request proceeds; **Given** no user-access policy
   is configured, **Then** the request is refused with 403.
3. **Given** any decision, **When** it is made, **Then** an audit event records the client, the
   user if any, the interaction, the resource type and the outcome, without token values.

---

### Edge Cases

- **Clock skew.** Tokens are accepted up to 60 seconds after their expiry only if the deployment
  configures such leeway; the default is none.
- **Key rotation.** A token signed with a newly published key is accepted after a single refresh
  of the authorization server's published keys; unknown keys do not cause repeated fetches.
- **Authorization server unreachable.** When validation needs the authorization server (key
  refresh or introspection) and it cannot be reached, requests fail closed with 503, never open.
- **Several FHIR base URLs.** A token is accepted only by the FHIR base URL it was issued for.
- **Wildcards.** `patient/*.rs` covers every resource type in the patient's compartment and
  nothing outside it; shared resource types need an explicitly named scope (FR-014).
- **Conditional and chained requests.** Conditional update or delete and chained or `_include`
  searches that could reach other patients' data are refused unless the guard can prove they
  stay within the token's patient and constraints.
- **`_include` / `_revinclude`.** The guard refuses includes of resource types the scopes do not
  cover; for allowed includes, the patient and granular constraints are passed to the FHIR server
  as required constraints, which also apply to included resources.
- **Version reads and history.** `vread` and history follow the read rules; history of a resource
  belonging to another patient is refused.
- **Very large or malformed requests.** Unparsable FHIR URLs are rejected with 400 before any
  scope decision.
- **Token for a disabled client.** Refused as `invalid_token`.

## Requirements *(mandatory)*

### Functional Requirements

**Token validation**

- **FR-001**: The guard MUST accept bearer tokens in the `Authorization` header (RFC 6750 §2.1);
  form-body and query-string tokens MUST be rejected unless explicitly enabled.
- **FR-002**: The guard MUST validate tokens either locally (signature with a key the
  authorization server publishes, issuer, audience equal to this FHIR base URL, expiry) or by
  introspection, as configured per deployment; when the authorization server runs in the same
  process it MUST be able to use the token records directly.
- **FR-003**: When revocation checking is enabled, revoked tokens MUST be refused within the
  configured cache window. With introspection, answers MUST NOT be cached by default; a
  deployment MAY configure a cache window of at most 60 seconds. A cached answer MUST NOT be used
  after the token's own expiry, and a token once reported inactive MUST never be treated as
  active from cache.
- **FR-004**: Invalid tokens MUST be refused with 401, `WWW-Authenticate: Bearer` and
  `error="invalid_token"`, giving no detail about which check failed.
- **FR-005**: The FHIR capability statement and the SMART discovery document MUST remain
  reachable without a token.
- **FR-006**: When the authorization server or its keys cannot be reached and a decision depends
  on them, the guard MUST refuse the request (fail closed).

**Scope enforcement**

- **FR-007**: The guard MUST map each FHIR request to an interaction, resource type and access
  context and decide it from the granted scopes using the feature 001 rules (v1 and v2 syntax).
- **FR-008**: Requests the scopes do not permit MUST be refused with 403,
  `error="insufficient_scope"` and a `scope` attribute naming a scope that would permit them.
- **FR-009**: Requests that scopes cannot decide (operations, batch, transaction, system-level
  interactions) MUST be decided by an integrator policy; without one they MUST be refused.
- **FR-010**: Requests allowed only by `user/` scopes MUST also be confirmed by an integrator
  user-access policy; when no such policy is configured they MUST be refused (fail closed).

**Patient context**

- **FR-011**: Requests made under `patient/` scopes MUST be limited to the patient in the token's
  launch context; requests without a patient in context MUST be refused.
- **FR-012**: Patient-compartment searches MUST be restricted to the context patient whether or
  not the client names the patient (the guard adds the restriction); naming another patient MUST
  be refused.
- **FR-013**: For single-resource reads, updates and deletes by id, the guard MUST pass "belongs
  to the context patient" to the FHIR server as a required constraint; the FHIR server MUST refuse
  such requests for another patient's resource exactly as it answers for a missing resource.
  A `Patient/[id]` request for any other patient is refused by the guard itself (403) without
  looking the resource up, which likewise reveals nothing about whether it exists.
- **FR-013a**: For create, update and patch under `patient/` scopes, the guard MUST read the
  request body and refuse the write when the resource's patient reference (for the resource
  types of the patient compartment) is not the context patient. Effects it cannot determine from
  the request (for example some patch forms) MUST become a required constraint, or the write MUST
  be refused when the FHIR server has not declared support for it.
- **FR-014**: Under `patient/` scopes, read and search of a resource type outside the patient
  compartment MUST be allowed, without a patient restriction, only when the granted scopes name
  that type explicitly; wildcard scopes MUST NOT extend to such types; create, update, patch and
  delete of such types MUST be refused. Deployments MAY restrict these reads further by policy.

**Granular scopes**

- **FR-015**: Constraints from granular scopes MUST be enforced so that no resource outside the
  granted subset is returned or modified; when several granular scopes apply, their union is
  allowed. The guard MUST narrow searches itself: values outside the grant are dropped, and a
  search is refused only when nothing allowed remains; constraints that need stored data (single reads, writes, includes) MUST be
  passed to the FHIR server as required constraints.
- **FR-016**: The FHIR server MUST declare which kinds of required constraints it enforces
  (patient membership, search-parameter constraints). A request that would need an undeclared
  kind MUST be refused, never allowed unchecked.
- **FR-016a**: The guard MUST NOT parse or filter FHIR response bodies; enforcement of required
  constraints on stored data is the FHIR server's responsibility through the enforcement
  interface. Request bodies (of POST, PUT and PATCH requests to a guarded base URL) are read
  only to check writes (FR-013a), to find form-body tokens (FR-001), to read the parameters of
  `POST [type]/_search` forms, and to tell a batch from a transaction. They are forwarded
  unchanged, except that an enabled form-body token is removed and a narrowed `_search` form
  carries the narrowed parameters (FR-012, FR-015).

**Integration**

- **FR-017**: After an allowed decision the FHIR server MUST be able to obtain the caller's access
  context: client, scopes, subject, `fhirUser`, patient, encounter, `fhirContext` and the
  constraints still to apply.
- **FR-018**: Every decision MUST emit an audit event with client, user, interaction, resource
  type and outcome, never token values.
- **FR-019**: The guard MUST support protecting several configured FHIR base URLs, each accepting
  only tokens issued for it.
- **FR-020**: Integrators MUST be able to replace the request-to-interaction mapping, the policies
  and the token validation strategy through the same extension-point style as earlier features.
- **FR-021**: The guard MUST be embeddable in the integrator's FHIR application, running before its
  request handlers; acting as a network proxy to another FHIR server is out of scope.
- **FR-022**: fracm MUST ship a conformance kit (a reference FHIR server and test cases) with which
  an integrator can verify that their implementation of the enforcement interface keeps patient
  isolation and granular constraints.

### Key Entities

- **Access context**: what an allowed request carries forward: client, granted scopes, subject,
  `fhirUser`, patient, encounter, `fhirContext`, token expiry, and the constraints still to apply.
- **FHIR request descriptor**: the interaction, resource type, resource id, compartment and
  search parameters derived from an HTTP request to a FHIR base URL.
- **Access decision**: allow, allow with required constraints, refuse (with the error and the
  scope that would be needed), or needs policy.
- **Required constraint**: a condition on stored data that the FHIR server must apply: "belongs to
  patient P" or "matches one of these search-parameter constraints" (from granular scopes).
- **Enforcement capabilities**: the kinds of required constraints a FHIR server declares it
  enforces; the guard refuses requests needing anything else.
- **Validation strategy**: local signature verification, remote introspection, or in-process
  token records; introspection answers are uncached by default, with an optional cache window of
  at most 60 seconds.
- **Integrator policies**: decisions for operations, batches and transactions, `user/` access,
  and optional further restriction of shared (non-compartment) resources under `patient/` scopes.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: 100% of requests with missing, invalid, expired, revoked or foreign tokens are
  refused before any FHIR data is accessed.
- **SC-002**: In a conformance suite of scope-versus-interaction cases covering every interaction
  type and context, 100% of outcomes match the SMART App Launch scope rules.
- **SC-003**: Against the reference FHIR server of the conformance kit, no test request made with a
  patient-context token returns or changes any data of another patient.
- **SC-004**: Against the reference FHIR server of the conformance kit, no test request made with a
  granular scope returns any resource outside the granted subset.
- **SC-005**: With local validation, the guard adds less than 5 ms to the 95th-percentile latency
  of an allowed request; with introspection, revocations take effect on the next request by
  default and never later than the configured cache window (at most 60 seconds).
- **SC-006**: A FHIR server adopts the guard by mounting it in front of its handlers and applying
  the required constraints in its data access; an integrator can run the conformance kit against
  their own server by implementing only a loader for the kit's test data and a source of test
  tokens, following the documented steps.
- **SC-007**: Every SHALL and MUST of the SMART App Launch scope and launch-context rules and of
  RFC 6750 that the guard implements is linked to at least one passing test.
- **SC-008**: No token value appears in logs, events or error responses produced by the guard.

## Assumptions

- Tokens are the RS256 JWT access tokens issued by fracm (feature 003/004). Tokens from other
  authorization servers are out of scope unless validated by introspection.
- The FHIR version (R4 or R5) is configured per FHIR base URL, as in feature 002, and defines the
  resource types and patient compartment used for checks.
- Patient compartment membership follows the published FHIR CompartmentDefinition for Patient of
  the configured FHIR version.
- When the guard is wired by the authorization server in the same process, it validates against
  the token records directly (signature and revocation). A standalone guard has no default: the
  deployment must choose introspection or local signature verification explicitly, so that no
  configuration silently loses revocation checking.
- Without integrator policy, FHIR operations, batches and transactions are refused (fail closed);
  feature 001 already reports them as not determinable from scopes. The same holds for requests
  that only `user/` scopes allow.
- Shared resources outside the patient compartment (for example `Medication`, `Organization`,
  `Practitioner`) are readable under `patient/` scopes only when the scope names the type
  explicitly (clarification 2026-12-03); deployments can restrict this further.
- DPoP and mutual-TLS sender-constrained tokens are out of scope.
- A reverse proxy for external FHIR servers (for example HAPI) is out of scope (clarification
  2026-12-03); it could be built later on the same decisions.
- The guard never reads FHIR response bodies (it reads request bodies only to check writes); a FHIR server that cannot apply a kind of required
  constraint declares so and the corresponding requests are refused.
- App State (`smart-app-state`) and user-access brands are separate later features.
