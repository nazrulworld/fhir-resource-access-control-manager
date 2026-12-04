# Feature Specification: App State

**Feature Branch**: `006-app-state`

**Created**: 2026-12-03

**Status**: Draft

**Input**: User description: "App State"

> **Experimental.** SMART App Launch v2.2.0 marks `smart-app-state` as experimental
> (app-state.html). Per the constitution (Principle I), everything this feature exposes MUST be
> clearly marked experimental in the API and in the documentation.

## Clarifications

### Session 2026-12-03

- Q: Does fracm host the App State endpoint and its storage, or does the integrator's FHIR server
  store `Basic` records with fracm only enforcing the rules? → A: Both. fracm ships a hosted App
  State endpoint with its own store by default (advertised as an associated endpoint), and the
  store sits behind a replaceable interface so an integrator can keep the records in their own
  FHIR database while fracm still enforces every rule.
- Q: How does an app become trusted with a state code? → A: Both registry and scopes. The client
  registry records which codes each app may reach per context (patient, user, global); with
  nothing recorded, the default is codes whose `system` matches the app's verified origin, for
  patient and user state only, never global. The token's `Basic` scopes must also permit the
  interaction.
- Q: By default, where is the hosted App State endpoint mounted: at its own address or under the
  FHIR base URL? → A: At its own address by default (for example
  `https://ehr.example.org/appstate`), advertised in `associated_endpoints`; mounting under the
  FHIR base remains possible as an explicit choice.
- Q: What does an app get back when it asks for state it may not reach? → A: A 403 with one fixed
  message, decided from the request (code, subject, token) before the store is consulted, so it
  is the same whether or not records exist.
- Q: What happens to an app's stored state when the app is removed from the client registry? → A:
  It is kept for a configurable grace period (default 30 days) and then removed by a cleanup run;
  only records whose codes no registered app is trusted with are removed, and records whose code
  becomes trusted again within the period are kept.
- Q: Is there a default limit on how many state records one app can store? → A: Yes: 100
  records per app per subject, and 100 global records per app, configurable but never below 1;
  creates beyond the cap are refused.

## Overview

SMART apps often need somewhere to keep small pieces of their own state that belong to the EHR
rather than to the app's own backend: a clinician's display preferences, a patient's encrypted
access keys, or a hospital-wide configuration of the app. The SMART App Launch "Persisting App
State" capability (`smart-app-state`) defines a standard place for this: state records stored as
FHIR `Basic` resources, each tagged with a code the app chooses, optionally tied to one subject
(a patient, practitioner or other person), and protected by the EHR's access control.

This feature lets a fracm-based deployment offer that capability: advertise it, store and return
app state records with the concurrency rules the specification requires, and make sure each app
can read and change only the state it is trusted with, for the patient or user in context.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - An app keeps a user's preferences in the EHR (Priority: P1)

A clinician-facing app saves the clinician's display preferences in the EHR, reads them back at
the next launch, updates them later, and deletes them, without running its own storage.

**Why this priority**: This is the basic round trip of the capability (create, search, update,
delete for one subject). Everything else refines who may do it.

**Independent Test**: With a token for the app whose user is `Practitioner/b`, create a state
record for that practitioner, find it by code and subject, update it with the version it was
given, and delete it; every step returns what the specification requires.

**Acceptance Scenarios**:

1. **Given** an app trusted with the state code `https://myapp.example.org|display-preferences`
   for its user, **When** it creates a state record with that code, subject `Practitioner/b`
   (its own user) and one text extension, **Then** the record is stored and returned with a new
   id and version, and the response carries that version as an `ETag`.
2. **Given** that stored record, **When** the app searches by the same code and subject, **Then**
   it gets a result list containing exactly that record, unchanged (extensions returned exactly
   as sent).
3. **Given** that stored record, **When** the app updates it while presenting the current
   version, **Then** the update is stored with a new version and returned with the new `ETag`.
4. **Given** that stored record, **When** the app updates or deletes it presenting an older
   version, or without presenting a version, **Then** the request fails with "precondition
   failed" (412) and nothing changes.
5. **Given** that stored record, **When** the app deletes it presenting the current version,
   **Then** it is removed (200 or 204) and later searches no longer return it; later changes by
   the same id fail as a precondition failure.

---

### User Story 2 - Each app reaches only the state it is trusted with (Priority: P1)

The EHR administrator needs to know that an app can only read and change the state codes it has
been trusted with, and only for the subjects its token's context allows, so one app cannot read
another app's stored secrets or a different patient's state.

**Why this priority**: The specification requires that only authorized apps can perform these
interactions; without this, the capability is a data leak between apps and patients.

**Independent Test**: Register two apps with different trusted codes; issue tokens for patient
`a` and patient `c`; verify every combination of app, code, subject and token context is allowed
or refused exactly as the trust and scope rules say.

**Acceptance Scenarios**:

1. **Given** app A trusted with `https://a.example.org|keys` and app B with
   `https://b.example.org|keys`, **When** app B searches, creates, updates or deletes state with
   A's code, **Then** it is refused, and the response does not reveal whether such state exists.
2. **Given** a patient-context token for patient `a`, **When** the app works with state whose
   subject is `Patient/a`, **Then** it is allowed (within its trusted codes and scopes); **When**
   the subject is `Patient/c` or the token has no patient in context, **Then** it is refused.
3. **Given** a user token whose user is `Practitioner/b`, **When** the app works with state whose
   subject is its own user, **Then** it is allowed; **When** the subject is another user,
   **Then** it is refused.
4. **Given** global state (no subject) such as `https://myapp.example.org|hospital-config`,
   **When** an app not explicitly trusted with global state for that code reads or changes it,
   **Then** it is refused; an app trusted with it (an administrative app) may.
5. **Given** a token whose scopes narrow `Basic` access to one code (for example
   `patient/Basic.s?code=https://myapp.example.org|encrypted-phr-access-keys`), **When** the app
   tries any other code or a change the scope does not allow (a create with `.s` only), **Then**
   it is refused.
6. **Given** any request without a valid access token issued by this authorization server,
   **When** it reaches the App State endpoint, **Then** it is refused before any state is read.

---

### User Story 3 - The capability is discoverable (Priority: P2)

An app developer learns from the server's SMART configuration that App State is supported and
where to send App State requests.

**Why this priority**: Apps decide whether to use the capability from discovery; without it the
feature is invisible, but it is a small addition once storage and access work.

**Independent Test**: Enable App State and fetch `.well-known/smart-configuration`; disable it and
fetch again.

**Acceptance Scenarios**:

1. **Given** App State is enabled, **When** the SMART configuration is fetched, **Then**
   `capabilities` contains `smart-app-state`.
2. **Given** App State is served at a location other than the FHIR base URL, **When** the SMART
   configuration is fetched, **Then** it contains an `associated_endpoints` entry with that
   absolute URL and the capability `smart-app-state`.
3. **Given** App State is not enabled, **When** the SMART configuration is fetched, **Then**
   neither appears.

---

### User Story 4 - Malformed or oversized state is rejected (Priority: P2)

The EHR operator needs state records to stay within the shape and size the specification allows,
so that the store cannot be abused as general-purpose or clinical storage.

**Why this priority**: The specification constrains the record shape and size; enforcing it
protects the store and keeps behaviour interoperable.

**Independent Test**: Send creates and updates that break each shape rule and check each is
rejected with nothing stored.

**Acceptance Scenarios**:

1. **Given** a create whose body exceeds the configured size limit (256 KB by default), **When**
   it is sent, **Then** it is rejected and nothing is stored.
2. **Given** a create that includes an id or a version, has zero or several codings in its code,
   has a relative or non-EHR subject reference, a subject of an unsupported type, or extensions
   of a type other than text, **When** it is sent, **Then** it is rejected with a FHIR error
   whose fixed text names the rule broken, never echoing the submitted values.
3. **Given** an update whose id differs from the URL, or that changes the subject or the code of
   the stored record, **When** it is sent, **Then** it fails as a precondition failure (412) and
   nothing changes.

---

### User Story 5 - Integrators keep control of the store (Priority: P3)

An integrator chooses where state records are stored, how long they are kept, and the limits that
apply, and can remove an app's state when the app is deregistered.

**Why this priority**: Needed for production operation; the defaults are usable without it.

**Independent Test**: Configure a different size limit and record limit, store state for an app,
deregister the app, and check the limits apply and its state is kept during the grace period and
removed after it.

**Acceptance Scenarios**:

1. **Given** a configured size limit above 256 KB, **When** a create within it is sent, **Then**
   it is accepted; the limit cannot be set below the specification's 256 KB.
2. **Given** the default cap, **When** an app holding 100 records for `Patient/a` creates
   another for `Patient/a`, **Then** it is refused with 422; a create for `Patient/c` is still
   accepted.
3. **Given** an app is deleted from the client registry and no other app is trusted with its
   codes, **When** the cleanup run happens within the grace period (30 days by default), **Then**
   its state records are kept; **When** it happens after the grace period, **Then** they are
   removed; **When** an app trusted with those codes is registered within the period, **Then**
   they are kept.
4. **Given** the deployment's limits, **When** an integrator reads the documentation, **Then**
   the size limit, record limits, supported subject types and retention rule are stated.

### Edge Cases

- **Concurrent updates.** Two updates presenting the same version: exactly one succeeds; the
  other fails with 412.
- **Deleted state.** Updates or deletes of a deleted record by id fail as precondition failures,
  never recreating it.
- **Weak ETags.** Versions are returned as weak ETags (`W/"<version>"`), as in the
  specification's examples. `If-Match` values `W/"n"` and `"n"` naming the current version are
  accepted; any other value, including malformed ones, is a precondition failure (412).
- **Search without code.** A search must name exactly one code; searches without a code, with
  several codes, or with other parameters are refused rather than answered broadly.
- **Search for another app's code.** Refused with the same 403 whether or not records exist, so
  the answer never reveals other apps' state.
- **Update or delete by the id of another app's record.** Answered exactly like a missing or
  deleted record (412); the record is not changed.
- **Reading by id.** The specification does not require `GET /Basic/[id]`; it is not offered
  (only search returns state), so ids cannot be probed.
- **Subject absent vs. present.** `subject:missing=true` returns only global records; a subject
  search never returns global records.
- **One record per code and subject.** The cap (FR-016a) never goes below 1, so the
  specification's minimum of one record per code and per (code, subject) always holds; creates
  beyond the cap are refused with 422 and nothing is stored.
- **Token from a different FHIR base URL.** Refused like any token not issued for this
  endpoint.
- **Patient-context state from a user token with no patient.** Refused (the specification allows
  rejecting it as unauthorized).
- **Example inconsistencies in the specification.** The IG's examples mix relative and absolute
  subjects and show a Patient subject turning into a Practitioner; the normative text (absolute
  subject reference, subject and code never change) is followed.

## Requirements *(mandatory)*

### Functional Requirements

**Discovery**

- **FR-001**: When App State is enabled, the SMART configuration MUST list `smart-app-state` in
  `capabilities`; when it is served at a location distinct from the FHIR base URL, the
  configuration MUST also contain an `associated_endpoints` entry with that absolute URL and
  `capabilities: ["smart-app-state"]`. When disabled, fracm adds neither; a deployment whose App
  State runs on another server may still list `smart-app-state` and its own
  `associated_endpoints` entry in its configuration (feature 002).

**Interactions**

- **FR-002**: The App State endpoint MUST support: create (`POST /Basic`), update
  (`PUT /Basic/[id]`), delete (`DELETE /Basic/[id]`), search by code and subject
  (`GET /Basic?code={system|code}&subject={reference}`) and search for global state
  (`GET /Basic?code={system|code}&subject:missing=true`). Any other interaction or search form
  MUST be refused.
- **FR-003**: Create MUST assign the id and version, store the subject, the code and every
  top-level extension exactly as sent, and return the stored record with its version as an
  `ETag` and its location.
- **FR-004**: Update and delete MUST require `If-Match` with the current version; a missing or
  stale version, an update whose id differs from the URL, or an update that changes the subject or
  the code MUST fail with 412 and change nothing. Delete success returns 200 or 204.
- **FR-005**: Concurrent changes to the same record MUST be serialised so that at most one change
  per version succeeds.
- **FR-006**: Search MUST match the code exactly (`system|code` of the record's single coding) and
  the subject exactly, and return a FHIR search result of the matching records.

**Record shape**

- **FR-007**: A state record MUST be a FHIR `Basic` with exactly one coding in `code`; an id or
  version sent on create MUST be rejected.
- **FR-008**: The subject MUST be absent (global state) or an absolute reference to a resource on
  the EHR's primary FHIR server; Patient, Practitioner, PractitionerRole, RelatedPerson and Person
  MUST be supported as subject types; a deployment MAY allow more and MUST document them.
- **FR-009**: Extensions MUST be limited to text values unless the deployment documents a broader
  set; values are stored and returned unmodified and never interpreted.
- **FR-010**: A create or update body larger than the configured limit MUST be rejected (the
  page sets the limit for create; applying it to update is a stricter reading); the default and
  minimum limit is 256 KB.

**Access control**

- **FR-011**: Every App State request MUST carry an access token issued by this authorization
  server for one of the FHIR base URLs App State serves; requests without a valid token MUST be refused before any state is
  read (as in feature 005).
- **FR-012**: An app MUST only reach state codes it is trusted with, separately for three
  contexts: the patient in context, the app's user, and global state. Trust is recorded per app
  in the client registry by an administrator. When nothing is recorded for an app, it is trusted
  with codes whose `system` matches its verified origin (the origin of its registered redirect
  URIs, or of its key set URL for backend services) for patient and user state only, never for
  global state. Trust and the token's scopes (FR-014) MUST both permit a request.
- **FR-013**: State with a patient subject MUST be reachable only when that patient is the patient
  in the token's context; state with a user subject only when it is the token's `fhirUser`;
  global state only for apps trusted with global state for that code (administrative apps).
  Requests for another patient's or user's state, and patient state from a token without a
  patient in context, MUST be refused.
- **FR-014**: The token's `Basic` scopes MUST also permit the interaction (search `s`, create
  `c`, update `u`, delete `d`) under the feature 001 rules, including granular `?code=` scopes;
  `patient/` scopes cover patient-subject state, `user/` scopes cover user-subject and global
  state.
- **FR-015**: Requests for codes or subjects an app may not reach MUST be refused with 403 and one
  fixed message, decided from the request alone (the code and subject in the search or in the
  create or update body, and the token) before the store is consulted, so the answer is the same
  whether or not records exist. An update or delete by id whose stored record the app may not
  reach (its stored code or subject is not reachable) MUST be answered exactly like a missing
  record (412), so ids reveal nothing either.

**Operation**

- **FR-016**: The deployment MUST be able to configure the size limit, an optional cap on records
  per app (FR-016a), the supported subject types and the retention grace period. When no registered app is
  trusted with a state code any more (for example because its app was removed from the client
  registry), its records MUST be kept for the grace period (default 30 days, configurable, 0
  meaning immediate removal) and then removed by a cleanup run that the integrator schedules;
  records whose code becomes trusted again within the period MUST be kept.
- **FR-016a**: A create MUST be refused (422, FHIR issue `business-rule`) when the app would then
  hold more than the record cap for that subject: by default 100 records per app per subject and
  100 global records per app, configurable but never below 1. An app's records for a subject are
  the stored records of that subject whose codes the app is trusted with in that context.
- **FR-017**: Every App State change and every refusal MUST emit an audit event with client, user,
  interaction, code and outcome, never extension values or token values.
- **FR-018**: fracm MUST provide a hosted App State endpoint with its own store. By default it is
  mounted at its own address, distinct from the FHIR base URL and advertised per FR-001; mounting
  it under the FHIR base URL (`{fhir-base}/Basic`) MUST be an explicit configuration choice, in
  which case App State requests are answered by the App State endpoint and not passed to the
  integrator's FHIR handlers. The store MUST be
  replaceable through an interface, so that an integrator can keep the records in their own FHIR
  database; every rule of FR-002 to FR-017 MUST be enforced by fracm regardless of which store is
  used, and the store MUST provide the version check of FR-004 and FR-005 atomically.
- **FR-019**: Everything this feature exposes (settings, routers, classes, documentation) MUST be
  marked experimental.

### Key Entities

- **App state record**: a `Basic` resource with id, version, exactly one code (`system|code`), an
  optional subject (absolute reference) and text extensions; owned by the code, not by an app.
- **State-code trust**: which state codes an app may reach, separately for patient, user and
  global context, recorded in the client registry; the origin-based default applies when none is
  recorded.
- **App state store**: where records are kept; fracm's own (memory, PostgreSQL) by default, or an
  integrator-provided store with the same guarantees (exact matching, atomic version checks).
- **App State settings**: enabled or not, endpoint location, size limit, record cap, supported
  subject types, retention rule.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: In a suite covering every combination of app, code trust, subject type and token
  context, 100% of requests are allowed or refused as the trust and scope rules say; no request
  ever returns or changes state of a code or subject the app may not reach.
- **SC-002**: Under concurrent updates of the same record, exactly one change per version
  succeeds in 100% of runs; the others fail with 412.
- **SC-003**: Every state record returned by search is byte-for-byte the content the app stored
  (code, subject, extensions), plus the server-assigned id and version.
- **SC-004**: 100% of malformed or oversized creates and updates are rejected with nothing stored.
- **SC-005**: A create, search, update or delete completes within 50 ms at the 95th percentile on
  the reference deployment with 100 000 stored records.
- **SC-006**: Every SHALL of the App State page that this feature implements is linked to at
  least one passing test.
- **SC-007**: No extension value or token value appears in logs, events or error responses.

## Assumptions

- Scope is SMART App Launch v2.2.0 `app-state.html` only; the `Basic` resource exists in both
  FHIR R4 and R5, and both versions supported by fracm are handled.
- The app's state codes are app-defined (`system|code`); the specification defines no code
  system. The recommended default trust is codes whose `system` matches the app's verified
  origin.
- `GET /Basic/[id]` and history are not offered: the specification requires only search, and
  offering reads by id would let ids be probed.
- Patient state from a user token without a patient in context is refused rather than decided
  by extra policy (the specification allows this).
- Token validation, scope evaluation and refusal responses reuse features 001, 004 and 005.
- The default store uses the same database layer as the other fracm stores (memory for tests,
  PostgreSQL for production), with a new migration that also adds the registry's state-code
  trust.
- An app's verified origin is the scheme, host and port of its registered redirect URIs (all
  must share one origin for the default to apply) or, for backend services, of its key set URL;
  apps without a single verified origin get no default trust.
- Retention default: state lives while an app trusted with its code is registered, plus a 30-day
  grace period after the last such app is removed.
- Encryption of stored values is the app's responsibility; the store keeps values opaque.

## Out of Scope

- Interpreting stored values, or using them in the EHR.
- Clinical data: apps must not use App State for data that has a FHIR domain model; the server
  cannot tell and does not try.
- State tied to more than one subject (for example a user-and-patient pair); the specification
  allows at most one subject.
- User-access brands and other later features.
