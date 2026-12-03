# Research: App State (006)

Source of truth: SMART App Launch v2.2.0, "Persisting App State (Experimental)",
https://hl7.org/fhir/smart-app-launch/STU2.2/app-state.html (read 2026-12-03). Everything below
resolves how fracm implements it; there are no open NEEDS CLARIFICATION items.

## R1. Where the code lives

- **Decision**: a new subpackage `fracm.appstate` (named in the constitution, Principle II):
  pure domain logic (`model`, `rules`, `trust`) with no FastAPI or SQLAlchemy imports; the HTTP
  layer (`router`) on FastAPI; the default stores in `fracm.appstate.memory` and
  `fracm.db.repositories.app_state`.
- **Rationale**: matches the layering of `fracm.scopes` / `fracm.guard` and lets the
  architecture test enforce it.
- **Alternatives**: putting it into `fracm.guard` (rejected: the guard deliberately has no
  storage and does not answer requests itself).

## R2. Hosting: a router at its own address, store behind a Protocol

- **Decision**: `app_state_router(service)` returns an `APIRouter` (path taken from `AppStateSettings.url`, or the FHIR base path when `url` is None) serving
  `POST /Basic`, `GET /Basic`, `PUT /Basic/{id}`, `DELETE /Basic/{id}` under the configured
  base. Mounting at `{fhir-base}` is the explicit alternative (FR-018): the integrator mounts the
  router before its FHIR application, and when the feature 005 guard wraps that path it is
  configured to pass `/Basic` to App State (`GuardEndpoint.excluded_paths`, see R10).
  `AppStateStore` is a `typing.Protocol`; fracm ships `InMemoryAppStateStore` and
  `SqlAppStateStore`.
- **Rationale**: Clarifications Q1 (Spec Q1 = C, clarify Q1 = A).
- **Alternatives**: raw ASGI app like the guard middleware (rejected: App State answers
  requests itself; a router fits the constitution's "composable routers").

## R3. Which FHIR base a token must be for

- **Decision**: App State settings list the FHIR base URLs it serves (`fhir_base_urls`; by
  default all of the server's endpoints). A token is accepted when its audience is one of them;
  that audience is "the EHR's primary FHIR server" for subject checks (R6).
- **Rationale**: tokens are issued with `aud` = a FHIR base URL (feature 003/004). An
  associated endpoint is not a FHIR base, so apps present the token they already hold for the
  FHIR server it is associated with (the page's `associated_endpoints` model). The discovery
  document of each listed base advertises the associated endpoint (FR-001).
- **Validation is one call**: `validate(token, audiences=fhir_base_urls)` (feature 005
  validators gain `audiences`). In-process: one record lookup, then `aud ∈ audiences`.
  Introspection: one call (cache key unchanged), then `aud ∩ audiences`. Local JWT: `aud` claim ∩
  audiences. A token for none of them is `invalid_token`.
- **Alternatives**: a separate audience for the App State URL (rejected: apps would need a
  second token; RFC 8707 resource indicators would be required). Calling `validate` once per base
  (rejected: N introspection calls, and "wrong audience" indistinguishable from "invalid").

## R4. Token validation and refusals

- **Decision**: reuse feature 005's `TokenValidator` implementations (`InProcessValidator` by
  default via `SmartServer.app_state()`, introspection or local JWT otherwise), the RFC 6750
  challenge (`bearer_challenge`) and the fixed-text `operation_outcome`. Header tokens only.
  Unavailable authorization server → 503 (fail closed).
- **Rationale**: FR-011 "as in feature 005"; one validation code path to review.

## R5. Trust (registry) and scopes

- **Decision**:
  - The client gains an administrator-set field `app_state_trust: tuple[StateCodeTrust, ...]`.
    Each entry is a `system` and optional `code` (None = every code of the system) plus the
    contexts it applies to (`patient`, `user`, `global`). Like `pre_authorized`, it is
    admin-only: dynamic registration and client self-update can never set it.
  - Empty trust → the origin default: the single origin (scheme, host, port) of all redirect URIs,
    or of `jwks_uri` for backend services; codes whose `system` has exactly that origin, for
    `patient` and `user` only. Several redirect origins, or none → no default trust.
  - A request is allowed only if trust allows the code in the request's context **and**
    `check_access` (feature 001) allows the interaction on `Basic` in the matching scope context
    (`patient/` for patient-subject state, `user/` for user-subject and global state), with the
    granular constraint `code=<system|code>` satisfied by one of the alternatives.
- **Rationale**: Clarification Q2 = C.
- **Alternatives**: a separate trust table (rejected: trust is a property of the client and moves
  with it; a JSON column mirrors `allowed_audiences` and `metadata`).

## R6. Subjects

- **Decision**: a subject is the absolute URL `{aud}/{Type}/{id}`. Patient context: subject must
  equal `{aud}/Patient/{launch.patient}`. User context: subject must equal the token's
  `fhirUser`, made absolute against `aud` when relative, and of a supported type (Patient,
  Practitioner, PractitionerRole, RelatedPerson, Person by default). Global: no subject. Subject
  type is taken from the path segment before the id.
- **Context of a request**: Patient-typed subject that equals the launch patient → patient
  context; subject equal to `fhirUser` → user context (a patient app whose `fhirUser` is the
  same Patient matches patient context first); no subject → global; anything else → 403.
- **Rationale**: FR-008, FR-013; normative "absolute reference" wins over the page's examples.

## R7. Versions, ETags and atomicity

- **Decision**: `meta.versionId` is a decimal string starting at `"1"`; ETags are `W/"<n>"`.
  `If-Match` accepts `W/"n"` and `"n"`. Stores implement compare-and-set: SQL
  `UPDATE … WHERE id = :id AND version = :expected` (and `DELETE … WHERE …`), memory under an
  `anyio.Lock`. A stored-record mismatch, missing record or deleted record are the same 412.
  Deletion is physical; later requests for the id find nothing → 412 (FR-004, Edge Cases).
- **Rationale**: FR-004/FR-005, SC-002.

## R8. Body handling and validation

- **Decision**: bodies are read up to `max_body_bytes` (default and minimum 262 144) before
  parsing; larger → 413 (create; the same limit applies to update). JSON is parsed with the
  standard library and validated by `fracm.appstate.rules` against the page's rules (not with
  `fhir.resources` models: they would accept and normalise more than the page allows, and the
  stored content must be byte-for-byte what was sent, SC-003). Only `resourceType`, `id`,
  `meta`, `code`, `subject`, `extension` (and `text`, `language`, `implicitRules` rejected) are
  accepted at top level; extensions must each have `url` and `valueString` only (FR-009).
  The stored document is the parsed JSON with server fields (`id`, `meta.versionId`,
  `meta.lastUpdated`) set; it is returned as stored.
- **Rationale**: FR-007–FR-010, SC-003, SC-004. The constitution's FHIR-model rule targets
  resource parsing for clinical types; recorded in Complexity Tracking.
- **Alternatives**: `fhir.resources.Basic` (rejected, see above).

## R9. Record cap and retention

- **Decision**:
  - Cap (FR-016a): on create, count stored records with the same subject (or no subject) whose
    codes the app trusts in that context (`store.count(subject, trust_filter)`); refuse with
    422 `business-rule` when the count is at the cap (default 100). Counting and inserting are
    not atomic: concurrent creates may exceed the cap by the number of concurrent requests; this
    is documented (the cap is a safety limit, not a quota).
  - Retention (FR-016): `AppStateService.cleanup(now)` lists the distinct codes in the store,
    marks codes no active client trusts (`orphaned_since`, kept in a small
    `fracm_app_state_orphan` table / memory map), clears marks for codes trusted again, and deletes
    records of codes orphaned longer than the grace period (default 30 days; 0 = immediate). The
    grace period therefore starts at the first cleanup run after trust ended; integrators run it
    at least daily (documented). Disabled clients still count as trusting (their state is
    kept); deleted clients do not.
- **Rationale**: Clarifications Q3, Q4.

## R10. Mounting under a guarded FHIR base

- **Decision**: `GuardEndpoint` gains `excluded_paths: tuple[str, ...] = ()` (relative to the
  base, for example `("Basic",)`); excluded requests pass through the guard untouched to the next
  handler, which must be the App State router (`AppStateSettings.url = None` selects this
  mounting). The README shows the order.
- **Rationale**: FR-018's explicit choice must not let the guard's general `Basic` rules (Basic
  is in the Patient compartment: `patient`, `author`) contradict App State's own rules.
- **Alternatives**: special-casing `Basic` in the guard (rejected: hidden coupling).

## R11. Discovery

- **Decision**: when App State is enabled, `smart-app-state` is added to `capabilities` of each
  served FHIR base, and when mounted at its own address an `AssociatedEndpoint(url, ("smart-app-state",))`
  is appended to that base's `associated_endpoints` (FR-001). Existing configuration support for
  `associated_endpoints` (feature 002) is reused. `smart_app_state_endpoint` (already reserved in
  `fracm.config`) is not emitted: v2.2.0 does not define it.

## R12. Events

- **Decision**: `AppStateEvent(type, client_id, user, interaction, code, subject_type, outcome,
  reason, occurred_at)`; listeners as in features 004/005. Never extension values, subjects' ids,
  or tokens (FR-017, SC-007).

## R13. Performance

- **Decision**: SQL table indexed on `(code_system, code_value, subject)`; search and count use
  it. SC-005 (p95 < 50 ms at 100 000 records) is checked by a benchmark against PostgreSQL
  (testcontainers), marked `benchmark`.

## Dependencies

No new runtime dependencies.
