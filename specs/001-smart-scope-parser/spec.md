# Feature Specification: SMART Scope Parser & Core Scope Model

**Feature Branch**: `001-smart-scope-parser`

**Created**: 2026-12-02

**Status**: Draft

**Input**: User description: "Scope parser & core models — SMART v1/v2 scope grammar, granular
query-parameter scopes, launch/openid/offline scopes, scope matching and negotiation. Pure domain
logic that the authorization server, resource-server guard, App State and introspection build on."

## Context

SMART App Launch v2.2.0 ("Scopes and Launch Context") defines how a client application says what
access it wants, and how a server says what it granted, using space-separated scope strings. Every
other fracm component depends on reading these strings correctly and consistently: the
authorization server (negotiating grants), the resource-server guard (allowing or denying FHIR
requests), token introspection (reporting the grant), and App State (`Basic` access).

The "users" of this feature are **integrators**, developers who build SMART-enabled FHIR servers
with fracm. They are joined by the other fracm components that use it internally.

## Clarifications

### Session 2026-12-02

- Q: By default, what should happen when a request contains a malformed or unsupported scope?
  → A: Lenient by default. Bad scopes are dropped and reported, and the rest are granted. Strict
  mode (reject with `invalid_scope`) is configurable.
- Q: Should a granted wildcard (`patient/*.rs`) stay a wildcard, or be expanded into resource
  types? → A: Keep `*` when the client's allowed scopes include `*` for that context. Otherwise
  grant the explicit allowed resource types it intersects with.
- Q: How should bare non-SMART scope words (e.g. `email`, `read_all`) be treated? → A: Classify
  them as unrecognised. Grant one only if it is listed in the server's supported scopes and allowed
  for the client. Otherwise treat it as invalid.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Parse and validate a scope string (Priority: P1)

An integrator receives a raw `scope` value from an authorization or token request. They hand it to
fracm and get back a structured, typed view of every scope, or a precise explanation of which
scopes are malformed and why. The structured view includes:

- the **context** (`patient`, `user`, `system`);
- the **resource type** or wildcard;
- the **permissions** (create, read, update, delete, search);
- any **granular query constraints**;
- whether the scope used **v1 or v2** syntax;
- launch-context, identity, refresh, and custom-extension scopes, each identified as such.

**Why this priority**: Nothing else in the authorization flow can work without a correct parse.
This is the minimum viable slice. It can ship and be useful even before negotiation or matching
exist.

**Independent Test**: Feed a corpus of valid and invalid scope strings taken from the SMART IG
(every example on the scopes page) and from RFC-derived edge cases. Check the structured result or
the rejection reason for each one.

**Acceptance Scenarios**:

1. **Given** the string `launch/patient patient/Observation.rs openid fhirUser offline_access`,
   **When** it is parsed, **Then** the result contains five scopes classified as:
   - a launch-context scope for `patient`;
   - a v2 resource scope (patient context, `Observation`, read + search);
   - an identity scope `openid`;
   - an identity scope `fhirUser`;
   - a refresh scope `offline_access`.
2. **Given** `patient/Observation.rs?category=http://terminology.hl7.org/CodeSystem/observation-category|laboratory`,
   **When** it is parsed, **Then** the resource scope carries one constraint: parameter `category`
   with value `http://terminology.hl7.org/CodeSystem/observation-category|laboratory`.
3. **Given** the v1 scope `user/*.read`, **When** it is parsed, **Then** it is marked as v1 syntax
   and its effective permissions are read + search on all resource types for the user context.
4. **Given** the v1 scopes `patient/Observation.write` and `patient/Observation.*`, **When** they
   are parsed, **Then** their effective permissions are create + update + delete and
   create + read + update + delete + search respectively.
5. **Given** `patient/Observation.dus` (permissions out of order), **When** it is parsed,
   **Then** it is reported as invalid with the reason "permissions not in c-r-u-d-s order".
6. **Given** `launch/relatedperson?role=https://example.org/roles/friend`, **When** it is parsed,
   **Then** it is a launch-context scope for type `relatedperson` with that role.
7. **Given** `__profilePhoto.manage` or `https://example.com/scope-name`, **When** it is parsed,
   **Then** it is classified as a custom extension scope and kept verbatim.
8. **Given** the URI form `http://smarthealthit.org/fhir/scopes/patient/*.r`, **When** it is
   parsed, **Then** it is equivalent to `patient/*.r`.

---

### User Story 2 - Decide whether a granted scope set permits a FHIR operation (Priority: P2)

A resource server (the fracm guard or an integrator's own code) holds the scope set granted to an
access token. It needs to know whether a FHIR interaction is allowed. A FHIR interaction here means
an interaction type (read, vread, history, search, create, update, patch, delete) on a resource
type, in a given access context.

The answer is one of:

- **deny**;
- **allow**;
- **allow, subject to constraints**: the set of query constraints from granular scopes that the
  request or its results must satisfy.

**Why this priority**: This is the core of "access control". It is needed by the guard, App State,
and any integrator enforcing SMART scopes. It depends only on Story 1.

**Independent Test**: Build a decision table (granted scopes × interaction × resource type ×
context) from the IG's semantics and assert the decision for every row.

**Acceptance Scenarios**:

1. **Given** granted `patient/Observation.c`, **When** asked about *read* Observation, **Then** the
   decision is deny. Write permission does not imply read.
2. **Given** granted `patient/*.rs`, **When** asked about *search* Condition in patient context,
   **Then** the decision is allow.
3. **Given** granted `user/Observation.rs`, **When** asked about *read* Observation in system
   context, **Then** the decision is deny. Contexts are not interchangeable.
4. **Given** granted `patient/Observation.rs?category=…|laboratory` only, **When** asked about
   *search* Observation, **Then** the decision is "allow, subject to constraints" with the single
   constraint `category=…|laboratory`.
5. **Given** granted `patient/Observation.rs?category=…|laboratory` and
   `patient/Observation.rs?category=…|vital-signs`, **When** asked about *search* Observation,
   **Then** the constraints are returned as alternatives: either constraint satisfies the request.
6. **Given** granted `patient/Observation.rs?category=…|laboratory` and an unconstrained
   `patient/Observation.rs`, **When** asked about *search* Observation, **Then** the decision is
   plain allow. The unconstrained grant subsumes the constrained one.
7. **Given** granted `patient/Patient.u`, **When** asked about *patch* Patient, **Then** the
   decision is allow. Update covers patch.
8. **Given** granted `patient/Observation.s`, **When** asked about *history* at type level,
   **Then** the decision is allow. Search covers type- and system-level history. **Given** granted
   `patient/Observation.r`, **When** asked about instance history or vread, **Then** the decision
   is allow.

---

### User Story 3 - Negotiate the granted scope set (Priority: P3)

During authorization, the server must compute the scope it actually grants from four inputs:

- the scopes the client requested;
- the scopes the client is registered or allowed to use;
- the scopes the server supports;
- the user's consent decisions.

On refresh, it must check that a requested scope is a subset of the original grant. The integrator
calls fracm with these inputs and receives the granted set, the list of dropped scopes with
reasons, and the space-separated string to return in the token response.

**Why this priority**: The authorization server needs this, but it can be built after parsing and
matching. Integrators can temporarily implement simple policies themselves.

**Independent Test**: Supply requested, allowed, supported, and consented sets. Assert the granted
set, the dropped scopes with reasons, and the response string.

**Acceptance Scenarios**:

1. **Given** requested `patient/*.cruds` and client-allowed `patient/*.rs`, **When** negotiated,
   **Then** the granted set is `patient/*.rs` and the drop reason is "permissions reduced by client
   policy".
2. **Given** requested `patient/Observation.read` (v1) and allowed `patient/*.rs`, **When**
   negotiated, **Then** the grant is rendered in v1 form `patient/Observation.read`. The SMART IG
   says servers SHOULD return v1 scopes when v1 scopes are requested and granted.
3. **Given** requested `user/Observation.rs` and allowed `user/Observation.rs?category=…|laboratory`,
   **When** negotiated, **Then** the granted scope is the narrower constrained scope.
4. **Given** an original grant `patient/*.rs openid fhirUser offline_access` and a refresh request
   for `patient/Observation.rs`, **When** the subset is checked, **Then** it is accepted. **Given**
   a refresh request for `patient/Observation.c`, **Then** it is rejected because it is not a
   subset.
5. **Given** requested scopes containing an unknown or malformed scope, **When** negotiated with
   the default policy, **Then** that scope is dropped and reported, and the rest are granted. With
   the "strict" policy, the whole request is rejected and the error identifies the offending
   scopes.
6. **Given** a granted set that includes any `patient/` resource scope, **When** negotiation
   completes, **Then** the result states that patient launch context is required. The IG says the
   server SHALL establish a patient in context when patient scopes are granted.
7. **Given** requested `patient/*.rs` and client-allowed `patient/Observation.rs patient/Condition.r`,
   **When** negotiated, **Then** the granted set is
   `patient/Condition.r patient/Observation.rs`. The wildcard is not kept, because the client is
   not allowed a wildcard.

---

### User Story 4 - Canonicalize and render scope sets (Priority: P4)

An integrator, or fracm itself when issuing tokens, needs a compact, deterministic scope string. It
should merge equivalent scopes (`Observation.r` + `Observation.s` → `Observation.rs`), remove
duplicates and scopes made redundant by broader ones, and keep a stable order. This keeps tokens
small (structured tokens are limited by HTTP header size) and makes test output predictable.
Integrators can also render scopes in their URI form.

**Why this priority**: This optimises size and predictability. Correctness does not depend on it.

**Independent Test**: Round-trip and factoring tests: parse, then render, then parse again must
yield an equivalent set, and rendering must be idempotent.

**Acceptance Scenarios**:

1. **Given** `patient/Observation.r patient/Observation.s patient/Observation.rs`, **When**
   canonicalized, **Then** the output is `patient/Observation.rs`.
2. **Given** `patient/*.rs patient/Observation.r`, **When** canonicalized, **Then** the output is
   `patient/*.rs`. The specific scope is subsumed. (Amended 2026-12-03, feature 005 FR-014:
   `patient/*.rs patient/Medication.rs` stays as both scopes, because a `patient/` wildcard does
   not reach resource types outside the Patient compartment at a resource server.)
3. **Given** any valid scope set, **When** it is rendered twice, **Then** both outputs are
   byte-identical regardless of input order.
4. **Given** `patient/*.r openid`, **When** rendered as URIs, **Then** the output is
   `http://smarthealthit.org/fhir/scopes/patient/*.r` and
   `http://openid.net/specs/openid-connect-core-1_0#openid`.

---

### Edge Cases

- **Empty input.** An empty or whitespace-only scope string parses to an empty set. An empty
  granted scope means nothing was granted.
- **Whitespace.** Repeated spaces, leading or trailing spaces, and tabs or newlines between scopes
  are tolerated. Only the space character is the documented separator. Other whitespace is
  normalised and reported as a warning.
- **Case.** Scopes are case-sensitive. `Patient/Observation.rs` and `patient/observation.rs` are
  invalid: the context must be lowercase and the resource type must match the FHIR type name
  exactly. Launch-context type names must be lowercase (`launch/Patient` is invalid).
- **Malformed permission suffixes.** Empty permissions (`patient/Observation.`), duplicates
  (`.rrs`), out-of-order (`.sr`), and unknown letters (`.x`) are all invalid.
- **Mixed syntax.** v1 and v2 syntax in the same request are each parsed on their own terms.
- **Malformed granular constraints.** An empty query (`patient/Observation.rs?`), a missing value
  (`?category=`), or a missing name (`?=x`) is invalid. Repeated parameters
  (`?category=a&category=b`) are kept as an AND of both constraints, as written. Values are
  compared exactly as written. Percent-encoded sequences are decoded once before comparison, so
  the encoded and literal forms are treated as equal.
- **Experimental constraints.** Search modifiers (`code:in=…`), chained parameters
  (`patient.birthdate=…`), and `_filter` are recognised and parsed but flagged experimental.
  Matching treats them as opaque constraints that the caller must enforce.
- **Unknown resource types.** `patient/Foo.rs` is invalid when resource-type validation is on.
  Validation uses the configured FHIR version (R4 or R5). It can be turned off for permissive
  servers.
- **Wildcard with constraints.** `patient/*.rs?category=x` is parsed. A constraint on a wildcard
  scope applies to every resource type, and the caller is warned that most types do not support
  that parameter.
- **Invalid launch roles.** A launch scope may have only one `role`. A second role, or any other
  query parameter on a launch scope, is invalid. A relative role name is accepted only if the IG
  defines it. Any other role must be an absolute URI.
- **Identity dependency.** `fhirUser` without `openid` is parsed, and negotiation reports that it
  has no effect without `openid`.
- **Conflicting refresh scopes.** `online_access` and `offline_access` requested together: the
  default policy grants `offline_access`, which is the broader one.
- **Length limits.** Very long scope strings (more than 100 scopes, or more than 32 KB) are parsed
  within the performance budget below. A configurable maximum count or length can reject abusive
  input.
- **Non-printable characters.** Control characters, quote characters (`"`), and backslashes
  (`\`), which RFC 6749 §3.3 excludes from scope tokens, make that scope invalid.

## Requirements *(mandatory)*

### Functional Requirements

**Parsing & classification**

- **FR-001**: The library MUST split a scope string on spaces into individual scope tokens. Each
  token MUST be validated against the RFC 6749 §3.3 scope-token character set: printable ASCII
  except space, `"` and `\`.
- **FR-002**: The library MUST classify each valid token as exactly one of:
  - SMART resource scope;
  - launch-context scope (`launch`, `launch/<type>`, `launch/<type>?role=<role>`);
  - identity scope (`openid`, `fhirUser`, `profile`);
  - refresh scope (`offline_access`, `online_access`);
  - custom extension scope (absolute URI, or a token starting with `__`);
  - unrecognised scope.
- **FR-003**: The library MUST parse SMART v2 resource scopes of the form
  `<context>/<type-or-*>.<permissions>[?<name>=<value>(&<name>=<value>)*]`:
  - context ∈ {`patient`, `user`, `system`};
  - permissions is a non-empty, in-order subsequence of `c r u d s`.
- **FR-004**: The library MUST parse SMART v1 resource scopes (`.read`, `.write`, `.*`). It MUST
  record that they used v1 syntax and expose their v2-equivalent permissions:
  - `.read` → `rs`;
  - `.write` → `cud`;
  - `.*` → `cruds`.
- **FR-005**: The library MUST accept the URI representations of SMART scopes (prefix
  `http://smarthealthit.org/fhir/scopes/`) and of OpenID scopes (prefix
  `http://openid.net/specs/openid-connect-core-1_0#`). It MUST treat each as equivalent to its
  short form.
- **FR-006**: The library MUST report every invalid token with a machine-readable reason code and
  a human-readable message. Example reason codes: `invalid-characters`, `unknown-context`,
  `invalid-permissions`, `permissions-out-of-order`, `unknown-resource-type`,
  `invalid-constraint`, `invalid-launch-scope`, `multiple-roles`. Reporting one invalid token MUST
  NOT stop the other tokens from being reported.
- **FR-007**: The library MUST validate resource types against the FHIR version configured for the
  deployment (R4 or R5). This validation MUST be switchable off. Even when it is off, a resource type MUST be `*` or match
  the shape `[A-Z][A-Za-z]*` (an uppercase letter followed by letters). Anything else is reported
  as `unknown-resource-type`.
- **FR-008**: The library MUST parse granular constraints into a de-duplicated set of (name, value)
  pairs combined with AND. Order is not significant, and rendering uses a sorted order. It MUST
  flag constraints that use experimental features (modifiers, chaining, `_filter`) as experimental.
- **FR-009**: Launch-context type names MUST be lowercase. A launch scope MUST carry at most one
  `role`, and no query parameter other than `role`.

**Authorization decisions**

- **FR-010**: Given a granted scope set, an access context (patient, user, or system), a FHIR
  interaction, and a resource type, the library MUST return one of:
  - deny;
  - allow;
  - allow-with-constraints, carrying the alternative constraint sets (an OR of ANDs) taken from
    the applicable granular scopes.
- **FR-011**: Interactions MUST map to permissions as follows:

  | Permission | Interactions |
  |---|---|
  | create | create (including conditional create) |
  | read | read, vread, instance-level history |
  | update | update, patch (including update-as-create) |
  | delete | delete (including conditional delete) |
  | search | type-level search, system-level search, type-level history, system-level history |

  Operations (`$op`) are outside this mapping. The library reports them as "not determinable from
  scopes" so that the integrator can apply its own policy.
- **FR-012**: A `*` resource scope MUST apply to every resource type, including types that do not
  exist yet. An unconstrained scope MUST subsume constrained scopes with the same context, type,
  and permissions.
- **FR-013**: Write permissions MUST NOT imply read or search, and no context MUST imply another
  context.

**Negotiation**

- **FR-014**: The library MUST compute a granted scope set from: requested scopes, the client's
  allowed scopes, the server's supported scopes, and an optional consent filter. A scope is
  granted only to the extent that it is covered by all three of requested, allowed, and supported.
  For resource scopes this is the intersection of permissions, and the narrowing of constraints
  where one side is constrained.
- **FR-014a**: A requested wildcard resource scope MUST be granted as a wildcard only when the
  client's allowed scopes contain a wildcard for the same context. Otherwise it MUST be granted as
  the explicit resource-type scopes from the allowed set that it covers, each with the intersected
  permissions. The library MUST NOT expand a wildcard into the full FHIR resource-type list on its
  own initiative.
- **FR-014b**: An unrecognised scope (a syntactically valid token that is not SMART, identity,
  refresh, launch, or a properly formatted custom extension) MUST be granted verbatim only if it
  appears in the server's supported scopes and in the client's allowed scopes. Otherwise
  negotiation MUST treat it as invalid, which means it is dropped in lenient mode or rejected in
  strict mode.
- **FR-015**: Negotiation MUST report every dropped or reduced scope with a reason code.
- **FR-016**: Negotiation MUST support two policies for malformed or unsupported requested scopes:
  - **lenient** (default): drop and report them;
  - **strict**: reject the whole request with an `invalid_scope` outcome and list the offending
    scopes.

  The policy is configurable per deployment and may be overridden per client.

  These map to the IG's "ignore / replace / reject" options.
- **FR-017**: When the requested scopes used v1 syntax, the granted scopes MUST be rendered in v1
  syntax wherever an exact v1 equivalent exists. Otherwise they MUST be rendered in v2 syntax.
- **FR-018**: The library MUST check that a refresh-time requested scope set is a subset of the
  original grant (it may be equal or narrower) and MUST reject any request that adds permissions.
- **FR-019**: The negotiation result MUST state which launch context is needed. Requirements are
  derived from the **granted** set only, so a requested scope that was dropped never creates a
  requirement:
  - patient context, when any `patient/` resource scope or `launch/patient` is granted;
  - encounter context, when `launch/encounter` is granted;
  - other `launch/<type>` contexts, as granted;
  - whether an ID token is requested (`openid`, with or without `fhirUser`);
  - whether a refresh token is requested, and of which kind (online or offline).

**Rendering**

- **FR-020**: The library MUST render a scope set deterministically and in canonical form:
  - duplicates removed;
  - same-target permissions merged (`r` + `s` → `rs`);
  - subsumed scopes removed, except an explicit `patient/` scope for a resource type outside the
    Patient compartment, which a `patient/` wildcard does not absorb (amended 2026-12-03 for
    feature 005 FR-014);
  - stable ordering: by category, then context, then resource type, then constraints.
- **FR-021**: Parse → render → parse MUST yield an equivalent scope set for every valid input.
- **FR-022**: The library MUST be able to render scopes in their URI representation.

**General**

- **FR-023**: All scope objects MUST be immutable and safely shareable across concurrent requests.
- **FR-024**: This capability MUST work standalone. It MUST NOT need a web server, a database, or
  network access, so it can be used in any resource server or offline tool.
- **FR-025**: Every SHALL, SHOULD and MAY statement on the IG's scopes page that relates to scope
  syntax or semantics MUST be traceable to at least one automated test.

### Key Entities

- **Scope token**: one raw space-separated item from a scope string, with its original text.
- **Resource scope**: a context (patient, user, system), a resource type or wildcard, a set of
  permissions (subset of c, r, u, d, s), a set of constraints (AND), a syntax version
  (v1 or v2), and an experimental flag.
- **Constraint**: a (parameter name, value) pair from a granular scope, with an experimental flag
  when it uses modifiers, chaining, or `_filter`.
- **Launch-context scope**: the launch-context type (`patient`, `encounter`, or another lowercase
  type), or the bare `launch` for EHR launch, plus an optional role.
- **Identity scope / refresh scope / custom scope**: named non-resource scopes. Custom scopes are
  kept verbatim.
- **Scope set**: an immutable collection of parsed scopes plus the invalid tokens and their
  reasons. Supports subset tests, merge, canonical rendering, and v1/v2 rendering.
- **Access decision**: deny, allow, or allow-with-constraints (alternative constraint sets), with
  the scopes that justified it.
- **Negotiation result**: the granted scope set, dropped or reduced scopes with reasons, launch
  context requirements, ID-token and refresh-token flags, and the response scope string.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: 100% of the scope examples published on the SMART App Launch v2.2.0 scopes page parse
  to the classification and permissions the IG describes.
- **SC-002**: 100% of the invalid-input cases listed under Edge Cases are rejected with the
  documented reason code, and no valid example is rejected.
- **SC-003**: Every row of the authorization decision table (at least 200 combinations of
  context × interaction × permission × wildcard × constraint) returns the expected decision.
- **SC-004**: Parsing and canonicalizing a typical request of 20 scopes takes under 1 millisecond
  on a standard developer machine. A 32 KB, 1,000-scope string is handled in under 50
  milliseconds.
- **SC-005**: For any valid scope set, the canonical rendering is never longer than the input
  rendering, and re-rendering is byte-identical (verified with property-based tests over generated
  inputs).
- **SC-006**: An integrator new to fracm can parse a scope string and ask an access question using
  only the public documentation, in under 15 minutes.
- **SC-007**: Every SHALL, SHOULD and MAY statement on the IG's scopes page has at least one linked
  test (traceability matrix complete).

## Assumptions

- The target specification is SMART App Launch v2.2.0. If a newer IG version is published, it is
  handled in a follow-up feature.
- Each deployment has a single configured FHIR version (R4 or R5), which determines the valid
  resource types.
- "Supported scopes" and "client allowed scopes" are provided by the caller. Storing them belongs
  to later features (client registry, discovery).
- Enforcing granular constraints on actual FHIR searches and results is out of scope. This feature
  only returns the constraints that must be enforced. The resource-server guard feature does the
  enforcement.
- Permissions for FHIR operations (`$export`, `$everything`, etc.) and for `Bundle` transaction or
  batch requests are decided by integrator policy. This library reports them as not determinable
  from scopes.
- `profile` is accepted as an identity scope, because OpenID Connect defines it, even though the
  SMART IG no longer lists it.
- The default negotiation policy is lenient (drop and report) rather than strict. The SMART IG
  allows either, and lenient behaviour interoperates better with existing apps.
- When `online_access` and `offline_access` are both requested, the broader `offline_access` is
  granted by default, subject to client policy.
- Percent-decoding of constraint values happens exactly once, to avoid double-decoding attacks.
