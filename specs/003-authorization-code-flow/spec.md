# Feature Specification: Authorization Code Flow with PKCE, EHR & Standalone Launch, OIDC and Default UI

**Feature Branch**: `003-authorization-code-flow`

**Created**: 2026-12-03

**Status**: Draft

**Input**: User description: "Authorization code flow with PKCE, EHR and standalone launch, OIDC and the default UI"

## Clarifications

### Session 2026-12-03

- Q: Should `private_key_jwt` and the refresh-token grant be part of this feature? → A: Yes.
  Both are included, so every SMART client type can complete the code flow and receive
  `offline_access` or `online_access`. Backend services (`client_credentials`), introspection and
  revocation stay in the next feature.
- Q: How are the server's signing keys managed? → A: Through a key-provider interface with a
  built-in provider. The built-in provider generates RSA keys, stores the private keys encrypted
  under an operator-supplied master key, and rotates them on a schedule with an overlap period.
  Integrators can plug in a KMS- or HSM-backed provider instead.
- Q: How ambitious should the default UI be? → A: Production-grade: WCAG 2.1 AA, translatable
  text with English shipped, CSS theming hooks, and no JavaScript required.
- Q: In an EHR launch, how does fracm know who the user is? → A: The user must have an
  independently authenticated session: fracm's own, or one the integrator's authenticator
  recognises from the EHR's session or SSO. A user bound to the launch must match that session.
  Holding the launch value never authenticates anyone.
- Q: Must fracm work as several instances behind a load balancer? → A: Yes, by default. All
  transient state (sessions, transactions, codes, launches, the `jti` replay record, tokens,
  consents and keys) lives in the shared database behind storage interfaces. In-memory
  implementations exist for tests and single-process development.
- Q: Should clinicians see a consent page in an EHR launch? → A: Only if the client is not
  pre-authorized. Administrators can mark a client as pre-authorized, a new client setting. For
  such clients, consent is skipped for scopes within the client's allowed scopes, in any launch
  mode. Otherwise consent is shown. `prompt=consent` always forces the page.

## Context

This feature completes the user-facing half of a SMART App Launch v2.2.0 authorization server
(*app-launch.html*, *scopes-and-launch-context.html*). It covers:

- the **authorization endpoint**;
- the **authorization code** and its exchange at the **token endpoint**;
- **PKCE**;
- **EHR launch** and **standalone launch**, with their launch context (patient, encounter,
  `fhirContext`, banner, style, intent, tenant);
- **OpenID Connect** identity (`openid fhirUser` → ID token);
- a **default, overridable web UI** for sign-in, consent and patient selection.

It builds on the earlier features:

| Feature | What it provides here |
|---|---|
| 001 | Scope parsing and negotiation |
| 002 | Discovery, the client registry, client secrets and key resolution |

**Actors**:

- **End user**: a patient or clinician who signs in and authorizes an app.
- **SMART app (client)**: public, confidential-symmetric or confidential-asymmetric.
- **EHR**: the integrator's system. It starts EHR launches and knows the user's current context.
- **Integrator / operator**: wires fracm into their server and plugs in user authentication,
  consent policy and the patient-picker data source.
- **Resource server**: the FHIR server. It consumes access tokens. Enforcement belongs to a
  later feature (the guard).

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Standalone launch: an app obtains patient-scoped access with PKCE (Priority: P1)

A patient opens a SMART app outside the EHR. The app discovers the server and sends the user to
the authorization endpoint. The request carries:

- `response_type=code`, `client_id`, `redirect_uri` and `state`;
- `aud` (the FHIR base URL);
- PKCE `code_challenge` with `S256`;
- `scope=launch/patient openid fhirUser patient/*.rs offline_access`.

The user signs in, picks a patient if needed (patients may act for others), and approves the
requested access. fracm then:

1. Redirects back with a one-time **authorization code** and the original `state`.
2. Exchanges the code at the token endpoint, after checking the PKCE verifier.
3. Returns an access token, the **granted** scope, `patient`, `expires_in` and an `id_token`
   containing `fhirUser`.

**Why this priority**: This is the core SMART flow that most consumer apps use. On its own it
delivers a working authorization server for standalone apps.

**Independent Test**: Run a scripted public client end to end with a test user, using the
provided UI or a test authenticator. Then verify every field of the token response, the
`id_token` signature and claims, and that the code is single-use.

**Acceptance Scenarios**:

1. **Given** a registered public client and a signed-in user with one patient, **When** the app
   completes the flow, **Then**:
   - the token response contains `access_token`, `token_type: Bearer`, `expires_in`, `scope`
     (negotiated per feature 001), `patient` and `id_token`;
   - the response carries `Cache-Control: no-store` and `Pragma: no-cache`.
2. **Given** a request without `code_challenge`, or with `code_challenge_method=plain`, **When**
   it reaches the authorization endpoint, **Then** the user is redirected back with
   `error=invalid_request`, and no sign-in is attempted.
3. **Given** a valid code, **When** it is exchanged with a wrong `code_verifier`, **Then** the
   token endpoint returns `invalid_grant`. **When** the code is exchanged a second time, even
   correctly, **Then** the result is `invalid_grant`, and tokens already issued from that code
   are revoked.
4. **Given** a request whose `redirect_uri` does not exactly match a registered URI, or whose
   `client_id` is unknown or disabled, **When** it is received, **Then** an error page is shown
   to the user and fracm **never redirects**, so it cannot act as an open redirector.
5. **Given** an `aud` that is not one of the client's permitted FHIR base URLs, **When** the
   request is received, **Then** the user is redirected back with `error=invalid_request`.
6. **Given** a user who can access several patients, **When** `launch/patient` is requested,
   **Then** a patient picker is shown, and the chosen patient is returned as `patient`.
7. **Given** the request is sent as an HTTP POST form instead of GET, **When** it is processed,
   **Then** it behaves identically. The IG requires both.

---

### User Story 2 - EHR launch: an app launched from the EHR receives the EHR's context (Priority: P2)

A clinician working in the EHR launches an app. The flow is:

1. The EHR asks fracm to **create a launch** recording the current context: patient, encounter,
   additional `fhirContext` items, `need_patient_banner`, `smart_style_url`, `intent` and
   `tenant`.
2. fracm returns an opaque, single-use, short-lived `launch` value.
3. The EHR opens the app's launch URL with `iss` and `launch`.
4. The app sends `launch=…` together with the `launch` scope to the authorization endpoint.
5. fracm resolves the context and binds it to the authorization.
6. The token response returns that context.

**Why this priority**: EHR-embedded apps are the second canonical SMART pattern. The context
plumbing builds on Story 1's code flow.

**Independent Test**: Create a launch with a known context, run the EHR-launch flow, and assert
that the token response carries exactly that context. Then try to reuse the launch value, use an
expired one, or use one created for a different client, and confirm each fails.

**Acceptance Scenarios**:

1. **Given** a launch created with `patient=123`, `encounter=456`,
   `fhirContext=[{"reference":"Appointment/789"}]` and `need_patient_banner=false`, **When** the
   app completes the flow with `scope=launch openid fhirUser patient/*.rs`, **Then** the token
   response contains exactly those values.
2. **Given** an unknown, expired or already-used `launch` value, **When** it is used, **Then**
   the app is redirected with `error=invalid_request`.
3. **Given** a launch created for client A, **When** client B uses it, **Then** the request is
   rejected.
4. **Given** a launch created for user U, **When** a different user signs in to complete the
   authorization, **Then** the request is rejected.
5. **Given** the EHR has already authenticated the user and the integrator's authenticator
   recognises that session, **When** the authorization starts, **Then** the user is not asked to
   sign in again.
6. **Given** a launch whose patient context the client is not entitled to (no `patient/` scopes
   granted), **When** tokens are issued, **Then** `patient` is still returned as context. Access
   control is enforced by scopes, not by hiding context.
7. **Given** a valid `launch` value opened in a browser with no authenticated session, **When**
   the authorization starts, **Then** the user must sign in. Possessing the launch value alone
   grants nothing, and the signed-in user must match the launch's user binding.

---

### User Story 3 - Sign in with OpenID Connect and identify the user (Priority: P3)

An app requests `openid fhirUser`. After authorization the token response includes an
**ID token**:

- signed with RS256, verifiable with the keys published at the server's `jwks_uri`;
- `iss` equal to the discovery `issuer`;
- `aud` equal to the `client_id`;
- `sub` stable per user;
- `nonce` echoed when the app sent one;
- `fhirUser` set to the user's FHIR resource URL (Patient, Practitioner, PractitionerRole,
  RelatedPerson or Person).

fracm publishes its current and previous signing public keys at `jwks_uri`.

**Why this priority**: Required for the `sso-openid-connect` capability and for apps that need
the user's identity. It depends on Stories 1 and 2 for the flow.

**Independent Test**: Validate an issued ID token with a standard OIDC library against the
published key set and discovery metadata. Then rotate the signing key, confirm that tokens signed
with the previous key still validate during the overlap period, and confirm that a new token
uses the new key.

**Acceptance Scenarios**:

1. **Given** `openid fhirUser` is granted, **When** tokens are issued, **Then** the ID token
   contains `iss`, `sub`, `aud`, `exp`, `iat`, `auth_time` and `fhirUser`, plus `nonce` if it
   was sent.
2. **Given** only `openid` is granted, **When** tokens are issued, **Then** an ID token without
   `fhirUser` is returned.
3. **Given** neither scope is granted, **When** tokens are issued, **Then** no ID token is
   returned.
4. **Given** the operator rotates the signing key, **When** a client fetches `jwks_uri`, **Then**
   both the new key and the previous key, still within its overlap period, are present. New
   tokens carry the new `kid`.
5. **Given** a request with `prompt=none` and no active session, **When** it is processed,
   **Then** the app receives `error=login_required` without seeing any UI.

---

### User Story 4 - Default, replaceable sign-in, consent and patient-picker UI (Priority: P4)

The integrator gets working pages for sign-in, consent (listing the requested access in plain
language, with an option to approve a subset) and patient selection. Every page can be
re-skinned or replaced. All user-specific behaviour comes from integrator-supplied components:
user authentication, the patient list, consent policy, and the user's `fhirUser` reference.

**Why this priority**: It gives integrators a working demo quickly. Production deployments
usually customise or replace it, and the flow logic does not depend on it.

**Independent Test**: Run Story 1 using only the default pages and a sample authenticator.
Override one template and confirm the override is used. Replace the authenticator with a custom
one and confirm sign-in delegates to it.

**Acceptance Scenarios**:

1. **Given** the default UI, **When** the consent page is shown, **Then** it lists the app name,
   the requested FHIR access in human-readable form ("Read and search your Observations"), the
   patient, and whether long-term (offline) access is requested.
2. **Given** the user unticks some requested access and approves, **When** tokens are issued,
   **Then** the granted scope excludes the unticked items.
3. **Given** the user denies, **When** the decision is submitted, **Then** the app receives
   `error=access_denied` with its `state`.
4. **Given** an integrator template override for the consent page, **When** consent is shown,
   **Then** the override is rendered.
5. **Given** the user previously approved the same client for the same or broader access,
   **When** they authorize again, **Then** consent is not asked again, unless the app sent
   `prompt=consent`.
6. **Given** any page form, **When** it is submitted without a valid anti-forgery token, or the
   page is framed by another origin, **Then** the submission is rejected or framing is blocked.
7. **Given** a client an administrator marked as pre-authorized, **When** a clinician launches
   it from the EHR, **Then** no consent page is shown and the negotiated scopes are granted.
   **When** the app sends `prompt=consent`, **Then** the page is shown.

---

### User Story 5 - Confidential asymmetric clients and long-lived access with refresh tokens (Priority: P5)

A confidential app registered with a public key (feature 002) authenticates at the token
endpoint with a signed `private_key_jwt` assertion. An app granted `offline_access` keeps
working for weeks by exchanging its refresh token for new access tokens without involving the
user. Each refresh rotates the refresh token. If an old refresh token is ever replayed, which
signals theft, the whole chain is revoked.

**Why this priority**: The IG recommends asymmetric authentication, and most real apps need
`offline_access`. It extends the token endpoint built in Story 1.

**Independent Test**:

1. Register an asymmetric client with a JWK Set URL.
2. Complete the code flow using a signed assertion.
3. Refresh twice.
4. Replay the first refresh token.
5. Confirm the family is revoked and that later refreshes fail.

**Acceptance Scenarios**:

1. **Given** an asymmetric client, **When** it exchanges a code with a valid RS384 or ES384
   assertion (`iss`=`sub`=`client_id`, `aud`=token URL, `exp` ≤ 5 min, unique `jti`), **Then**
   tokens are issued.
2. **Given** a reused `jti`, an `exp` more than 5 minutes ahead, a wrong `aud`, a `jku`
   differing from the registered URL, an unknown `kid`, or `alg=none`, **When** presented,
   **Then** the response is `invalid_client` (HTTP 401).
3. **Given** a symmetric client registered for `client_secret_basic`, **When** it sends its
   secret in the form body instead, **Then** the response is `invalid_client`.
4. **Given** `offline_access` was granted, **When** the app refreshes, **Then** it receives a new
   access token, a new refresh token, the same launch context, and the same or a narrower
   requested scope. A broader scope request gets `invalid_scope`.
5. **Given** a refresh token that was already rotated, **When** it is presented again, **Then**
   the response is `invalid_grant`, and the newest refresh token of that family also stops
   working.
6. **Given** `online_access` was granted, **When** the user's session ends, **Then** the refresh
   token stops working.
7. **Given** the client has been disabled, **When** it refreshes, **Then** the request fails.

---

### Edge Cases

- **Error delivery.** Errors detected before the client and redirect URI are validated are shown
  on an error page and never redirected. Errors detected afterwards are redirected with `error`,
  `error_description`, `state` and `iss` (RFC 9207, so that apps can detect mix-up attacks).
- **Duplicated or missing parameters.** A repeated parameter is an `invalid_request`. A missing
  `state` is an `invalid_request`, because SMART requires `state`.
- **`aud` and `resource`.** `aud` must match a configured FHIR base URL exactly, after
  normalisation. If both `aud` and `resource` (RFC 8707) are present they must agree.
- **Scope outcomes.** An unsupported or invalid scope follows the feature 001 negotiation policy.
  If nothing remains granted, the user still sees the consent page explaining that no data
  access is requested, unless only identity scopes remain.
- **Patient context.** Any granted `patient/` scope requires a patient to be established (IG
  SHALL). If none can be established, the authorization fails with `access_denied`, plus an
  explanation to the user.
- **`launch` misuse.** A `launch` parameter without the `launch` scope, or the `launch` scope
  without a `launch` parameter, is an `invalid_request` and never a silent grant.
- **Code lifetime and replay.** Authorization codes live at most 60 seconds and are single-use.
  Replaying a code revokes every token issued from it. A code is bound to client, redirect URI,
  PKCE challenge, `aud`, granted scope, launch context, user and nonce, and a mismatch on any of
  these yields `invalid_grant`.
- **Session handling.** Sessions expire after inactivity and have an absolute maximum.
  `max_age` forces re-authentication when the last sign-in is older. `prompt=login` always
  forces it.
- **Concurrent tabs.** Two in-progress authorizations for the same user do not interfere. Each
  has its own transaction identifier.
- **Clock skew and time zones.** All times are UTC. Expiry checks allow no skew for codes, and
  60 seconds for externally produced times.
- **Large scope requests.** Requests of up to 32 KB arriving via POST are accepted. Larger ones
  are rejected with HTTP 413 and an error page. They are never redirected, because the request
  is refused before the client and redirect URI are validated.
- **Signing keys.** Losing or corrupting the active signing key must fail closed: no unsigned or
  `alg=none` tokens are ever issued.

## Requirements *(mandatory)*

### Functional Requirements

**Authorization endpoint**

- **FR-001**: The system MUST expose an authorization endpoint that accepts both HTTP GET (query
  parameters) and HTTP POST (form body), and MUST advertise `authorize-post`.
- **FR-002**: The system MUST validate the client before anything else. The client must be
  active, and `redirect_uri` must exactly match a registered URI (it may be omitted only when
  exactly one is registered). On failure it MUST render an error page and MUST NOT redirect.
- **FR-003**: The system MUST require `response_type=code`, `state`, `aud`, `code_challenge` and
  `code_challenge_method=S256`. It MUST reject `plain` and any other method.
- **FR-004**: The system MUST check `aud` against the configured FHIR base URLs and the client's
  allowed audiences (feature 002, FR-034). It MAY also accept `resource` as a synonym.
- **FR-005**: The system MUST negotiate scopes with feature 001's `negotiate`, using:
  - the client's allowed scopes;
  - the endpoint's `scopes_supported`;
  - the user's consent decision;
  - the integrator's policy hook.

  It MUST report the granted set, which may be narrower than requested.
- **FR-006**: The system MUST return errors to the client per RFC 6749 §4.1.2.1 (redirect with
  `error`, `error_description`, `state`). It MUST also include `iss` (RFC 9207) in both success
  and error redirects, and advertise `authorization_response_iss_parameter_supported`.
- **FR-007**: The system MUST support the OpenID Connect parameters `nonce`, `prompt` (`none`,
  `login`, `consent`, `select_account`), `max_age` and `login_hint`. `prompt=none` MUST never
  show UI.
  - With `prompt=select_account`, the sign-in page MUST be shown even when a session exists.
    It offers "continue as <current user>" or "use another account"; the second choice ends the
    current session.
  - `prompt=none` combined with a state that would need account selection returns
    `account_selection_required`.

**EHR launch and launch context**

- **FR-008**: The system MUST provide a way, as an in-process API and an optional protected HTTP
  endpoint, for the EHR to **create a launch**. A launch records:
  - the client it is for;
  - an optional user;
  - patient, encounter and `fhirContext` items (reference, canonical or identifier, with
    optional type and role);
  - `need_patient_banner`, `smart_style_url`, `intent`, `tenant`;
  - integrator extension fields.

  It returns an opaque, unguessable, single-use `launch` value that expires after a configurable
  lifetime (default 5 minutes).
- **FR-009**: When `launch` is presented, the system MUST resolve it, verify it is unused,
  unexpired and issued for this client (and for this user, if bound), and bind its context to
  the authorization. Its contents MUST be returned in the token response. Unsolicited context is
  permitted by the IG.
- **FR-010**: For standalone launch, the system MUST establish requested context through
  integrator hooks. `launch/patient` uses a patient picker, unless the user has exactly one
  patient. `launch/encounter` uses an encounter resolver.
- **FR-011**: The system MUST establish a patient in context whenever a `patient/` scope is
  granted (IG SHALL). Otherwise it MUST fail the authorization with `access_denied`.
- **FR-012**: The system MUST validate `fhirContext` items: at least one of `reference`,
  `canonical` or `identifier`; `role` absent or a non-empty URI; `reference` relative, as in
  `Type/id`.

**Authorization code and token exchange**

- **FR-013**: The system MUST issue authorization codes that are:
  - unguessable;
  - stored only as non-reversible digests;
  - valid for at most 60 seconds (configurable, lower only);
  - single-use;
  - bound to the client, redirect URI, PKCE challenge, `aud`, granted scope, launch context,
    user, authentication time and nonce.
- **FR-014**: The token endpoint MUST support `grant_type=authorization_code` with `code`,
  `redirect_uri` and `code_verifier`. It MUST verify that `SHA-256(code_verifier)` matches the
  stored challenge (RFC 7636 §4.6) and that the verifier has 43–128 characters from the allowed
  set.
- **FR-015**: The token endpoint MUST authenticate clients:
  - **public clients**: by `client_id` with no secret;
  - **confidential-symmetric clients**: by `client_secret_basic` or `client_secret_post`,
    whichever is registered, using feature 002's secret verification;
  - **confidential-asymmetric clients**: by `private_key_jwt` (RFC 7523,
    client-confidential-asymmetric.html). The assertion is signed with an advertised algorithm
    (RS384 and/or ES384), uses `typ` JWT and carries `kid`. `iss` and `sub` must equal
    `client_id`. `aud` must be the token endpoint URL. `exp` may be at most 5 minutes in the
    future. `jti` must not have been seen within the assertion lifetime (replay protection). The
    key is resolved with feature 002's key resolver (`jku` rules). Any failure yields
    `invalid_client` (HTTP 401).

  A client MUST use its registered method and no other.
- **FR-016**: Replaying an authorization code MUST fail with `invalid_grant` and MUST revoke all
  tokens issued from that code.
- **FR-017**: Token responses MUST include:
  - `access_token`, `token_type=Bearer`, `expires_in` (default 1 hour, never longer than
    configured) and the space-separated granted `scope`;
  - the launch context: `patient`, `encounter`, `fhirContext`, `need_patient_banner`,
    `smart_style_url`, `intent`, `tenant` and extension fields;
  - `id_token` when `openid` was granted.

  They MUST carry `Cache-Control: no-store` and `Pragma: no-cache`.
- **FR-018**: Access tokens MUST be signed JWTs following the JWT access-token profile
  (RFC 9068). Claims: `iss`, `sub`, `aud` (the FHIR base URL), `client_id`, `scope`, `iat`,
  `exp`, `jti`, plus the patient and encounter context. A token record MUST be persisted so that
  tokens can be revoked and introspected later. Raw token values MUST NOT be stored.

**Refresh tokens**

- **FR-018a**: When `offline_access` or `online_access` is granted (feature 001 negotiation,
  subject to the `permission-offline` / `permission-online` capabilities and the client's allowed
  scopes), the token response MUST include a `refresh_token`. Refresh tokens are:
  - unguessable;
  - stored only as digests;
  - bound to the client, user, `aud`, granted scope and launch context.
- **FR-018b**: The token endpoint MUST support `grant_type=refresh_token`, authenticating the
  client exactly as for the code exchange.
  - The new access token's scope is the original grant, or a requested subset checked with
    feature 001's `check_refresh_scope`. A broader request gets `invalid_scope`.
  - The launch context from the original grant is returned again.
  - An `id_token` is returned again when `openid` is in scope.
- **FR-018c**: Refresh tokens MUST be rotated on every use: a new refresh token is issued and the
  old one is invalidated. Reusing an already-rotated refresh token MUST revoke the whole token
  family (RFC 9700 §4.14.2) and return `invalid_grant`.
- **FR-018d**: Lifetimes:
  - `offline_access` refresh tokens expire after a configurable absolute lifetime (default 90
    days) and a sliding idle lifetime (default 30 days).
  - `online_access` refresh tokens are valid only while the user's authorization session is
    active (default: session lifetime) and are revoked when the session ends.
- **FR-018e**: A refresh request for a disabled or deleted client, or for a client whose
  credentials no longer verify, MUST fail. The family stays usable if the client is later
  re-enabled and the tokens have not expired.

**OpenID Connect and signing keys**

- **FR-019**: ID tokens MUST be signed with RS256. They MUST contain `iss`, `sub`, `aud`, `exp`,
  `iat`, `auth_time`, `nonce` (when sent), and `fhirUser` when `fhirUser` is granted.
  `fhirUser` is an absolute or relative URL to a Patient, Practitioner, PractitionerRole,
  RelatedPerson or Person, supplied by the integrator.
- **FR-020**: The system MUST publish its signing public keys at `jwks_uri`, as bare JWKs with
  `kid`, `use` and `alg`, and MUST keep retired keys published until every token they signed has
  expired.
- **FR-020a**: Signing MUST go through a **key-provider interface**, which supplies the active
  signing key and all published public keys. Integrators MAY plug in providers backed by a KMS
  or HSM, in which case fracm never sees private key material.
- **FR-020b**: fracm MUST ship a **built-in key provider** that:
  - generates RSA keys of at least 3072 bits;
  - stores private keys only encrypted, with authenticated encryption under an operator-supplied
    master key that is never stored with the data;
  - supports a master-key identifier so the master key itself can be rotated;
  - rotates the active key on a configurable schedule (default 90 days) or on demand;
  - keeps the previous key published for an overlap period at least as long as the longest
    token lifetime it signed;
  - refuses to start if the master key is missing or cannot decrypt the stored keys (fail
    closed).
- **FR-021**: The system MUST support the `sso-openid-connect` discovery requirements (feature
  002). A UserInfo endpoint is out of scope; the IG makes it optional.

**Sessions, users and UI**

- **FR-022**: The system MUST delegate user authentication to an integrator-provided
  authenticator. It MUST maintain its own authorization session in a secure, HTTP-only,
  SameSite cookie with idle and absolute timeouts, honouring `prompt` and `max_age`. A
  development-only authenticator MAY ship but MUST refuse to run unless explicitly enabled.
  In an EHR launch, the user MUST have an independently authenticated session. Either fracm
  holds one, or the integrator's authenticator recognises the EHR's existing session (for
  example, a shared SSO cookie) without prompting. When the launch is bound to a user, that user
  MUST equal the authenticated user. Possessing a `launch` value MUST NEVER authenticate or
  impersonate a user.
- **FR-023**: The system MUST obtain the user's `fhirUser` reference, accessible patients,
  encounters and consent policy through integrator hooks.
- **FR-024**: The system MUST ship default sign-in, consent, patient-picker and error pages that
  are server-rendered, accessible (WCAG 2.1 AA) and localisable, and that work without
  JavaScript. Each page MUST be individually overridable. Scope descriptions MUST be generated
  from feature 001's scope model.
- **FR-024a**: All UI text MUST come from translation catalogues. The locale is selected from
  the OIDC `ui_locales` parameter, then `Accept-Language`, then the configured default. English
  ships, and integrators can add catalogues without code changes.
- **FR-024b**: The UI MUST be themeable through CSS custom properties (colours, typography,
  logo, product name). A complete stylesheet override is also possible.
- **FR-025**: The consent page MUST let the user approve a subset of requested resource scopes.
  The system MUST remember consent per user, client and granted scope set, and MUST NOT ask
  again for an equal or narrower request unless `prompt=consent` is sent. Users MUST be able to
  revoke remembered consent through an integrator-callable API.
- **FR-025a**: A client MAY be marked **pre-authorized** by an administrator. This is a new
  client-registry setting, settable only through the administrative interface and never through
  dynamic registration. For a pre-authorized client the consent page is skipped, and every
  negotiated scope within the client's allowed scopes is approved. `prompt=consent` still shows
  the page. The integrator's consent policy hook may override the decision in either direction.
- **FR-026**: Every form MUST be protected against cross-site request forgery. Pages MUST send
  headers that forbid framing by other origins, plus a restrictive content security policy.

**General**

- **FR-026a**: Correctness MUST NOT depend on request affinity. Every piece of state used across
  requests MUST be held in shared storage reached through storage interfaces:
  - authorization transactions and sessions;
  - launches and authorization codes;
  - client-assertion `jti` records;
  - access-token records and refresh-token families;
  - consents and signing keys.

  Single-use and replay checks (code redemption, launch consumption, `jti`, refresh rotation)
  MUST be atomic across concurrent instances. Relational and in-memory implementations MUST
  both be provided.
- **FR-027**: Authorization outcomes (authorization started, consent given or denied, code
  issued, code exchanged, code replayed, token issued) MUST be emitted as events without secrets,
  for auditing.
- **FR-028**: All behaviour MUST be available as composable building blocks:
  - a framework-free authorization service;
  - mountable routers for `/authorize`, `/token`, `/jwks` and the UI;
  - storage interfaces with in-memory and relational implementations;
  - integrator hooks.
- **FR-029**: Every SHALL and SHOULD in app-launch.html and scopes-and-launch-context.html that
  concerns the authorization server, and every key MUST in RFC 7636 and OIDC Core §3.1 that
  fracm implements, MUST be traceable to automated tests.

### Key Entities

- **Authorization request (transaction)**: one in-progress authorization. It holds the validated
  parameters, the client, `aud`, PKCE challenge, nonce, requested scopes, resolved launch
  context, user and consent decision. It is short-lived and identified by an opaque transaction
  id carried across pages.
- **Launch**: EHR-created context. It is single-use, expiring and client-bound, with an optional
  user binding.
- **Launch context**: patient, encounter, `fhirContext` items, banner, style, intent, tenant and
  extensions.
- **Authorization code**: a single-use, short-lived binding of the transaction's outcome. It is
  stored as a digest.
- **Access token record**: `jti`, client, user, `aud`, scope, context, issue and expiry times,
  revocation status, and the code it came from.
- **ID token**: a signed identity assertion. It is not stored.
- **Signing key**: a key pair with `kid`, algorithm, status (active, retiring or retired),
  validity window and, for the built-in provider, the encrypted private key with its master-key
  identifier.
- **Refresh token family**: a chain of rotated refresh tokens, stored as digests. It is bound
  to client, user, `aud`, scope, context and kind (offline or online), with absolute and idle
  expiry, and has a revocation status for the whole family.
- **Client assertion record**: a seen `jti` per client, kept until the assertion would have
  expired. It is used for replay protection.
- **Authorization session**: the signed-in user's server-side session, with authentication time
  and expiry.
- **Consent grant**: a remembered approval per user, client and scope set, with an optional
  expiry.
- **Client pre-authorization**: an administrator-controlled flag on a registered client (an
  extension to the feature 002 client record) that waives the consent page.
- **Integrator hooks**: authenticator, `fhirUser` resolver, patient lister and picker data,
  encounter resolver, consent policy, and launch authorizer.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: A standard OAuth 2.0 + PKCE client library completes the standalone flow against
  a fracm server with no fracm-specific code. A standard OIDC library validates the ID token.
- **SC-002**: 100% of the authorization-server SHALL statements in app-launch.html and
  scopes-and-launch-context.html, and the RFC 7636 MUSTs, are covered by passing tests.
- **SC-003**: Every negative case in Edge Cases is rejected the documented way. No case
  redirects to an unregistered URI, and no case issues a token without a valid PKCE verifier.
- **SC-004**: A returning user with remembered consent completes authorization in a single
  redirect round-trip, without seeing a page.
- **SC-005**: The token endpoint responds in under 100 ms at the 95th percentile at 100
  concurrent exchanges on a typical deployment, excluding the integrator's hooks.
- **SC-006**: The default UI passes an automated accessibility audit with no WCAG 2.1 AA
  violations, and renders correctly without JavaScript.
- **SC-007**: After a signing-key rotation, 100% of tokens issued before the rotation remain
  verifiable until they expire, and 100% issued after use the new key.
- **SC-008**: No authorization code, access token, refresh token, client secret or session
  identifier appears in logs, events or stored records (only digests).
- **SC-009**: Each SMART client type (public, confidential-symmetric, confidential-asymmetric)
  completes the code flow and at least one refresh cycle with a standard client library.
  Replaying a rotated refresh token revokes its family in 100% of trials.
- **SC-010**: With the built-in key provider, no unencrypted private key material is present in
  the database. Starting without the correct master key fails before any request is served.
- **SC-011**: Every user-visible string in the default UI comes from a translation catalogue.
  A test locale is used to prove that 100% of strings change with the locale.
- **SC-012**: With two server instances sharing one database and requests alternated between
  them, every flow in this spec succeeds. Concurrent attempts to redeem the same code, launch,
  `jti` or refresh token succeed exactly once.

## Assumptions

- **Target IG.** The target is SMART App Launch v2.2.0. The experimental `authorization_details`
  (RFC 9396) multi-server response is out of scope for this feature.
- **Out of scope here.** Backend services (`client_credentials`), token introspection,
  revocation endpoints and resource-server enforcement are later features. Access tokens here are designed so that those features can use
  them (stored records, `jti`).
- **Integrator responsibilities.** fracm does not manage user accounts, passwords or MFA. The
  integrator's authenticator does, and the shipped development authenticator is for demos only.
- **Defaults.** Code lifetime is 60 seconds. Launch lifetime is 5 minutes. Access tokens live 1
  hour. The session idle timeout is 30 minutes and the absolute maximum 12 hours. Remembered
  consent lasts 90 days.
- **Patient picker.** It shows only patients the integrator's hook returns for the signed-in
  user, plus the user's own Patient record when the user is a patient.
- **UI language.** English is the default. Integrators can supply translations and templates.
- **Persistence.** Persistence uses the same relational database and migration mechanism as
  feature 002, with new tables for codes, launches, tokens, consents and signing keys.
- **ID tokens.** They are only ever signed (RS256), never encrypted. Pairwise subject
  identifiers are out of scope: `sub` is a stable per-user identifier from the integrator.
- **Token type.** DPoP and sender-constrained tokens are out of scope.
- **Discovery.** Discovery (feature 002) gains `authorization_response_iss_parameter_supported`
  and `authorize-post`. `jwks_uri` points to the endpoint this feature adds.
- **Default UI.** The UI is production-grade:
  - WCAG 2.1 AA;
  - all user-facing text in translation catalogues, with English shipped and the locale chosen
    from `ui_locales`, then `Accept-Language`, then the default;
  - theming through CSS custom properties and an overridable stylesheet and logo;
  - every page and partial individually overridable;
  - no JavaScript required.
