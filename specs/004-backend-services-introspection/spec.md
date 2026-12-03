# Feature Specification: Backend Services, Token Introspection and Revocation

**Feature Branch**: `004-backend-services-introspection`

**Created**: 2026-12-03

**Status**: Draft

**Input**: User description: "backend services, token introspection and revocation"

## Clarifications

### Session 2026-12-03

- Q: Who may call the introspection endpoint? → A: Only registered resource servers, using
  credentials an administrator issues.
- Q: Besides client-initiated revocation, should grants be revocable in bulk? → A: Yes, also an
  administrator API to revoke all grants of a user, of a client, or a single grant (no
  user-facing page in this feature).
- Q: May backend services authenticate with a client secret? → A: No; signed assertions only,
  as the IG requires.
- Q: How is the target FHIR server of a backend-service token chosen when one authorization
  server fronts several FHIR base URLs? → A: The client sends `resource` (or `aud`) when it may
  access more than one FHIR server; when it may access exactly one, that server is used.
- Q: May a resource server introspect only tokens for its own FHIR servers, or any token? →
  A: Only its own: each resource server is bound to the FHIR server URL(s) it serves, and a
  token for any other audience is reported inactive.

## Context

This feature completes the token lifecycle of the SMART App Launch v2.2.0 authorization server:

- **Backend services** (*backend-services.html*): systems with no user present obtain
  short-lived access tokens with the client credentials grant, authenticating with a signed
  client assertion.
- **Token introspection** (*token-introspection.html*, RFC 7662): a FHIR server or other
  authorized party asks whether a token is currently active and what it allows.
- **Token revocation** (RFC 7009): a client ends its own access or refresh token; revoking a
  refresh token ends the whole grant.

It builds on the earlier features:

| Feature | What it provides here |
|---|---|
| 001 | Scope parsing, negotiation and the `system/` context |
| 002 | Discovery, the client registry (backend-service clients, key resolution) |
| 003 | Token minting, revocable token records, refresh-token families, client authentication with `jti` replay protection, signing keys |

**Actors**:

- **Backend service**: an unattended system (analytics, bulk export, integration engine)
  registered as a confidential client with its own key pair.
- **SMART app**: a client from feature 003 that may revoke its own tokens.
- **Resource server**: the FHIR server, or another protected service, that introspects tokens.
  Enforcing access on FHIR requests is a later feature (the guard).
- **Integrator / operator**: wires the endpoints, registers backend services and resource
  servers, and may revoke grants administratively.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - A backend service obtains a system-level access token (Priority: P1)

A backend service registered with a public key signs a short-lived assertion, presents it to
the token endpoint with the client credentials grant and a `system/` scope request, and
receives a short-lived access token for the FHIR server. No user, browser or refresh token is
involved.

**Why this priority**: Backend services are a core SMART capability (bulk data, population
health, integrations) and the remaining grant type the server does not yet issue.

**Independent Test**: Register a backend service with a key set, request
`system/Observation.rs`, and validate the returned token against the published keys and the
discovery document.

**Acceptance Scenarios**:

1. **Given** a registered backend service with an inline key set, **When** it presents a valid
   signed assertion and requests `system/Observation.rs`, **Then** it receives an access token,
   `token_type` Bearer, `expires_in` of at most 300 seconds, and the granted `scope`, with no
   refresh token and no ID token.
2. **Given** a backend service whose keys are published at a key set URL, **When** it
   authenticates, **Then** the key is fetched (and cached) and the request succeeds.
3. **Given** a request for `system/*.rs` from a client allowed only `system/Observation.rs`,
   **When** the token is issued, **Then** the granted scope is narrowed to
   `system/Observation.rs`; under the strict scope policy the request fails with
   `invalid_scope`.
4. **Given** a request whose scopes are all outside the client's allowance, **When** it is
   processed, **Then** it fails with `invalid_scope`.
5. **Given** an assertion that is expired, replayed, wrongly addressed, or signed with an
   unknown key, **When** it is presented, **Then** the request fails with `invalid_client`.
6. **Given** a client that is not registered for the client credentials grant (for example a
   user-facing app), **When** it requests a token with that grant, **Then** it fails with
   `unauthorized_client`.
7. **Given** backend services are disabled in the configuration, **When** a client uses the
   client credentials grant, **Then** it fails with `unsupported_grant_type`, and discovery
   does not advertise the grant.
8. **Given** a request for `patient/` or `user/` scopes or for `launch`, `openid`,
   `offline_access` or `online_access`, **When** it is processed, **Then** those scopes are
   never granted to a backend service.

---

### User Story 2 - A resource server introspects a token (Priority: P2)

A FHIR server receives a request with a bearer token. It calls the introspection endpoint and
learns whether the token is active, which client it belongs to, its scope, expiry, and the
launch context (patient, encounter, `fhirContext`) and user identity it carries.

**Why this priority**: Introspection is how a FHIR server that does not validate tokens itself,
or that needs revocation to take effect immediately, decides each request.

**Independent Test**: Introspect tokens from each flow (standalone, EHR launch, refresh,
backend) and compare the response with what was issued; introspect revoked, expired and
unknown tokens and expect `active: false`.

**Acceptance Scenarios**:

1. **Given** an active user-facing access token, **When** an authorized caller introspects it,
   **Then** the response has `active: true`, `scope`, `client_id`, `exp`, `iat`, `sub`,
   `aud`, `iss`, `token_type`, and the launch context that came with the token (`patient`,
   `encounter`, `fhirContext`, and `fhirUser` when it was granted).
2. **Given** an active backend-service token, **When** it is introspected, **Then** the
   response has `active: true`, `scope`, `client_id` and `exp`, `sub` equal to the
   `client_id` (FR-006), and no user or launch context.
3. **Given** a token that is expired, revoked, malformed, signed by an unknown key, issued by
   another server, or belongs to a client that has since been disabled or deleted, **When** it
   is introspected, **Then** the response is exactly `{"active": false}` with no other detail.
4. **Given** a refresh token, **When** it is introspected, **Then** the response describes the
   grant (active state, `client_id`, `scope`, and `exp` = the moment the presented refresh
   token stops working, i.e. the earlier of its idle expiry and the grant's absolute expiry)
   without revealing other tokens of the family.
5. **Given** a caller that is not authorized to introspect, **When** it calls the endpoint,
   **Then** the request is rejected with 401 and nothing about the token is revealed.
6. **Given** a registered resource server with valid credentials, **When** it introspects any
   token issued for one of its FHIR servers, **Then** it receives the full answer (tokens for
   other FHIR servers are reported inactive, FR-008a); **Given** an ordinary client (even the token's
   own client) or a disabled resource server, **When** it calls the endpoint, **Then** it is
   rejected with 401.

---

### User Story 3 - A client revokes its tokens (Priority: P3)

When a user signs out of an app, or an app no longer needs access, it tells the authorization
server to revoke its refresh token or access token. Revoking a refresh token ends the whole
grant; revoking an access token ends that token. Introspection reflects the revocation at once.

**Why this priority**: Revocation lets apps honour sign-out and lets users end access they
granted; it completes RFC 7009 support and makes introspection meaningful.

**Independent Test**: Issue tokens, revoke them through the revocation endpoint, and confirm
that refresh fails and introspection reports the tokens inactive.

**Acceptance Scenarios**:

1. **Given** a client's refresh token, **When** the client revokes it, **Then** the response
   is 200, every refresh token of that grant stops working, and every access token issued from
   the grant is reported inactive by introspection.
2. **Given** a client's access token, **When** the client revokes it, **Then** the response is
   200 and introspection reports that token inactive; other tokens of the grant are unaffected.
3. **Given** a `token_type_hint` that is wrong or missing, **When** a token is revoked,
   **Then** the server still finds and revokes it.
4. **Given** an unknown, expired or already revoked token, **When** it is revoked, **Then** the
   response is 200 (no information is revealed).
5. **Given** a token that belongs to another client, **When** a client tries to revoke it,
   **Then** the response is 200 and the token is **not** revoked.
6. **Given** a client that fails authentication, **When** it calls the revocation endpoint,
   **Then** the response is 401 `invalid_client`.
7. **Given** an administrator, **When** they revoke all grants of a user, all grants of a
   client, or a single grant through the administrative API, **Then** every affected refresh
   token and access token is reported inactive at once, remembered consent for the affected
   user and client is removed, and the response states how many grants were revoked.
8. **Given** a caller without administrator authorization, **When** it calls the bulk
   revocation API, **Then** it is rejected and nothing is revoked.

---

### User Story 4 - Operators and resource servers discover and trust the endpoints (Priority: P4)

Discovery advertises the token, introspection and revocation endpoints, the supported grant
types and client authentication methods, and the backend-service capabilities, so that SMART
backend clients and resource servers configure themselves without manual setup.

**Why this priority**: Correct metadata is required for interoperability, but it is small and
depends on the stories above.

**Independent Test**: Fetch the discovery document with backend services, introspection and
revocation enabled and disabled, and compare it with the IG field table.

**Acceptance Scenarios**:

1. **Given** backend services are enabled, **When** discovery is fetched, **Then** it lists
   `client_credentials` in `grant_types_supported`, `private_key_jwt` with RS384 and ES384,
   the `client-confidential-asymmetric` capability, and `system/` scopes when configured.
2. **Given** introspection and revocation are served, **When** discovery is fetched, **Then**
   it includes `introspection_endpoint` and `revocation_endpoint`; when they are not served,
   the fields are absent.

---

### Edge Cases

- **Clock skew.** Assertions whose `iat` or `nbf` is slightly in the future (up to 60 s) are
  accepted; the 300-second maximum `exp` horizon still applies.
- **Assertion replay across instances.** The same assertion presented to two server instances
  succeeds at most once.
- **Key rotation by the backend service.** A new key published at the client's key set URL is
  found by a single refetch when an unknown key id is seen; repeated unknown key ids do not
  cause a fetch storm.
- **Audience.** A backend service allowed several FHIR servers that names none gets
  `invalid_request`; naming a server it may not access gets `invalid_target`; `resource` and
  `aud` that disagree get `invalid_request`.
- **Scope request omitted.** A backend-service request without `scope` fails with
  `invalid_scope`, because the IG requires the client to request scopes.
- **Very many scopes.** Scope strings up to the existing 32 KB request limit are processed;
  larger bodies are rejected.
- **Introspecting a token for a different FHIR server.** A resource server bound to other FHIR
  servers receives `{"active": false}`, so it learns nothing about tokens meant for others.
  Refresh tokens are reported to a resource server only if their grant's audience is one of
  its FHIR servers.
- **Signing key retired.** A token signed with a key that is no longer published is reported
  inactive.
- **Disabled client.** Disabling a client makes all its tokens inactive at introspection and
  stops new tokens; re-enabling it does not revive revoked grants but does revive grants that
  were never revoked and have not expired.
- **Revocation of an ID token or authorization code.** These are not revocable token types;
  the response is 200 and nothing changes (`unsupported_token_type` is not used, because
  unknown strings must not be distinguishable).
- **Introspection or revocation request with repeated parameters or a non-form body.**
  Rejected with `invalid_request`.

## Requirements *(mandatory)*

### Functional Requirements

**Backend services**

- **FR-001**: The system MUST support the client credentials grant for clients registered as
  backend services, when backend services are enabled in the configuration.
- **FR-002**: Backend services MUST authenticate with a signed client assertion
  (`private_key_jwt`), verified exactly as in feature 003 (key resolution, algorithm,
  audience, expiry horizon, `jti` replay protection). Client secrets MUST NOT be accepted for
  the client credentials grant, and registration MUST reject backend-service clients that
  are not asymmetric.
- **FR-003**: The client MUST request scopes. The granted scope MUST be the intersection of the
  requested scopes, the client's allowed scopes and the server's supported scopes, using the
  existing negotiation rules (lenient by default, `invalid_scope` under the strict policy or
  when nothing remains).
- **FR-004**: A backend service MUST NOT be granted `patient/` or `user/` scopes (unless the
  deployment's existing opt-in allows them), nor launch, identity or refresh scopes.
- **FR-004a**: Each backend-service token MUST be bound to exactly one FHIR server (its
  audience). The client MAY name it with `resource` or `aud` (when both are sent they MUST
  match); it MUST name it when it is allowed more than one FHIR server, otherwise the request
  fails with `invalid_request`. A named server that is unknown or not allowed for the client
  fails with `invalid_target`. When the client is allowed exactly one FHIR server, that server
  is used if none is named. Scopes are negotiated against the chosen server's supported scopes.
- **FR-005**: Backend-service access tokens MUST expire after at most 300 seconds (configurable
  lower), MUST NOT be accompanied by a refresh token or ID token, and MUST carry no user
  subject or launch context.
- **FR-006**: Backend-service access tokens MUST use the same format, signing keys and
  revocable records as user-facing tokens, with the client as the subject.

**Introspection**

- **FR-007**: The system MUST provide an introspection endpoint following RFC 7662 and the
  SMART token introspection page, accepting a form-encoded `token` and optional
  `token_type_hint`.
- **FR-008**: Only registered **resource servers** MAY call the endpoint. An administrator
  registers a resource server and receives its credential once; only a verifier of the
  credential is stored. Credentials can be rotated (with a grace period) and resource servers
  disabled. Any other caller, including ordinary clients, MUST be rejected with 401 without
  revealing anything about the token.
- **FR-008a**: Each resource server MUST be bound at registration to one or more of the
  configured FHIR server URLs. Introspection of a token whose audience is not one of them MUST
  return exactly `{"active": false}`, indistinguishable from any other inactive token.
- **FR-009**: For an active access token, the response MUST include `active`, `scope`,
  `client_id`, `exp`, `iat`, `iss`, `aud`, `token_type`, and, when applicable, `sub`,
  `fhirUser`, `patient`, `encounter`, `fhirContext` and the other launch context parameters
  issued with the token.
- **FR-010**: A token MUST be reported active only if its signature verifies with a published
  key of this server, it has not expired, it has not been revoked (individually or through its
  grant or authorization code), and its client is still active. Otherwise the response MUST
  be exactly `{"active": false}`.
- **FR-011**: Refresh tokens MUST be introspectable, reporting the grant's state, client,
  scope and expiry.
- **FR-012**: Introspection responses MUST NOT be cached by intermediaries.

**Revocation**

- **FR-013**: The system MUST provide a revocation endpoint following RFC 7009 for access
  tokens and refresh tokens, authenticated with the same client authentication methods as the
  token endpoint (public clients by `client_id`).
- **FR-014**: Revoking a refresh token MUST revoke its whole grant: every refresh token of the
  family and every access token issued from it.
- **FR-015**: Revoking an access token MUST revoke that token only.
- **FR-016**: A client MUST NOT be able to revoke another client's tokens; such requests, and
  requests for unknown, expired or already revoked tokens, MUST return 200 without effect.
- **FR-017**: `token_type_hint` MUST be treated as a hint only.
- **FR-018**: Revocations MUST take effect immediately on every server instance and MUST be
  visible to introspection at once.
- **FR-018a**: Administrators MUST be able to revoke, through the administrative API (behind
  the existing administrator authorizer), all grants of a user, all grants of a client
  (optionally limited to one user), or a single grant identified by the administrative views.
  Each such revocation MUST revoke the affected refresh-token families and access tokens,
  delete the matching remembered consent, and report the number of grants revoked.
- **FR-018b**: The administrative API MUST let an administrator list a user's active grants
  (client, scopes, kind, creation and expiry times) without exposing token values.
- **FR-019**: Revocation and introspection MUST emit audit events that identify the outcome and
  the requesting party (the revoking client or administrator, or the calling resource server)
  and, for active tokens, the token's client, but never contain token values.

**Discovery and configuration**

- **FR-020**: Discovery MUST advertise `client_credentials`, `introspection_endpoint` and
  `revocation_endpoint` only when the corresponding features are enabled and served.
- **FR-021**: Integrators MUST be able to mount each endpoint independently, through the same
  one-call server wiring as feature 003 or individually.

### Key Entities

- **Backend-service grant**: a client credentials issuance; client, granted system scopes,
  issue and expiry times. It has no user, session, launch context or refresh token.
- **Resource server**: a registered party allowed to introspect; identifier, display name,
  the FHIR server URL(s) it serves (one or more of the configured endpoints), status
  (active/disabled), credential verifier(s) with rotation grace, creation time.
- **Grant**: what a user (or backend service) has authorized for a client: a refresh-token
  family or a standalone access token, with its scopes, kind and lifetime. Grants are the unit
  of administrative listing and revocation.
- **Revocation**: the act of ending an access token or a grant; who requested it (client or
  administrator), what was revoked, when. The time is recorded on the existing token records
  and refresh families (`revoked_at`); the requester and what was revoked are recorded in the
  audit events (FR-019).
- **Introspection result**: the active flag plus the token's metadata as listed in FR-009.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: A backend service built with an independent, widely used OAuth client library
  obtains a token with a signed assertion and uses it (the token verifies against the
  published keys and introspects as active), with no fracm-specific code.
- **SC-002**: 100% of the assertion rejection cases (expired, future-dated beyond tolerance,
  replayed, wrong audience, unknown key, wrong algorithm, wrong client) fail with
  `invalid_client` and issue no token.
- **SC-003**: Introspection answers within 50 ms at the 95th percentile under 200 concurrent
  requests.
- **SC-004**: After a revocation, 100% of subsequent introspection requests for the affected
  tokens, on any server instance, report them inactive.
- **SC-005**: Inactive responses are byte-for-byte identical whatever the reason (expired,
  revoked, unknown, foreign), so callers cannot learn why a token is inactive.
- **SC-006**: Revocation never reveals whether a token exists: responses for valid, foreign,
  unknown and already revoked tokens are indistinguishable.
- **SC-007**: Every SHALL and MUST of the backend services and token introspection pages, and
  of RFC 7662 and RFC 7009 that the server implements, is linked to at least one passing test.
- **SC-008a**: An administrator can cut off all of a user's access to every app in a single
  request, effective on every instance immediately.
- **SC-008**: No token, assertion or credential value appears in logs, events or stored
  records produced by these endpoints.

## Assumptions

- Backend-service clients are registered through the existing administrative API or dynamic
  registration (feature 002), with the client credentials grant, `system/` scopes and a key
  set.
- The access token lifetime for backend services defaults to 300 seconds, the IG's maximum
  recommendation; deployments may lower it.
- Access tokens remain self-contained signed tokens. A FHIR server that validates them locally
  sees revocations only when they expire; immediate revocation requires introspection (or the
  later guard feature, which can combine both).
- Introspection of refresh tokens is supported because RFC 7662 allows it, but resource
  servers are expected to introspect access tokens.
- Authorization codes and ID tokens are not revocable token types.
- Resource-server credentials are opaque secrets issued by fracm (stored as verifiers);
  resource servers authenticate to the introspection endpoint with them.
- A user-facing "connected apps" page for self-service revocation is out of scope for this
  feature.
- Enforcing access on FHIR requests (the resource-server guard) is out of scope and will be
  specified separately.
- Bulk data export itself is out of scope; this feature provides the tokens it needs.
