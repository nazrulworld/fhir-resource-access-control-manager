# Feature Specification: SMART Discovery & Client Registry with Dynamic Registration

**Feature Branch**: `002-discovery-client-registry`

**Created**: 2026-12-02

**Status**: Draft

**Input**: User description: "discovery and client registry with dynamic registration"

## Clarifications

### Session 2026-12-02

- Q: Which dynamic-registration access models should be supported, and which is the default?
  → A: All three. Initial access tokens are the default. Open registration is an explicit
  opt-in with a restrictive policy. Signed software statements are verified against trusted
  issuers.
- Q: Should one deployment serve multiple FHIR base URLs? → A: Yes. Several FHIR base URLs, each
  with its own discovery document, share one authorization server and one client registry.
  Clients can be restricted to particular base URLs. Full tenant isolation is out of scope.

## Context

Before a SMART app can do anything, it needs two things:

- **Discovery.** The app learns how to talk to the server by fetching the SMART configuration
  document at `{fhir-base}/.well-known/smart-configuration` (SMART App Launch v2.2.0,
  *conformance.html*).
- **Registration.** The server knows the app as a registered **client**. A client record holds
  its identity, its redirect URIs, how it authenticates, its keys and the scopes it may use.

This feature gives integrators building a SMART server with fracm:

1. A conformant discovery document, generated from their configuration and checked for
   consistency.
2. A durable **client registry**. It stores public, confidential-symmetric and
   confidential-asymmetric clients, including backend-services clients.
3. An **administrative API** for managing clients.
4. **Dynamic client registration** (RFC 7591) and client self-management (RFC 7592), which the
   SMART IG encourages for distributing public keys.

The client registry also supplies the "client-allowed scopes" that scope negotiation
(feature 001) needs. Later features (authorization endpoint, token endpoint, client
authentication, introspection) read client records from it.

**Actors**:

- **Integrator / operator**: the developer or administrator deploying a SMART server built with
  fracm.
- **App developer**: registers an app manually or programmatically.
- **SMART app (client)**: reads discovery and authenticates as a registered client.
- **Other fracm components**: authorization server, token endpoint and guard. They read the
  registry and configuration.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Publish a conformant SMART discovery document (Priority: P1)

An integrator describes their server once: base URLs, enabled capabilities, endpoints, supported
scopes and authentication methods. fracm then serves the SMART configuration document at the
required well-known location. If the configuration is inconsistent, fracm refuses to start and
explains the problem. For example, enabling `launch-standalone` without an authorization
endpoint, or `sso-openid-connect` without an issuer and key set URL, is an error.

**Why this priority**: SMART clients discover everything else from this document. On its own, a
correct document already lets apps and conformance tools interrogate the server.

**Independent Test**: Configure a server, fetch `{fhir-base}/.well-known/smart-configuration`,
and validate the response against every SHALL in the IG's conformance page. Then supply invalid
configurations and assert that each one is rejected at startup with a specific message.

**Acceptance Scenarios**:

1. **Given** a server configured for patient standalone launch with public and symmetric
   clients, **When** an app fetches the discovery document, **Then** it receives JSON with
   content type `application/json`. The document contains:
   - `issuer` (when OpenID Connect is enabled), `authorization_endpoint` and `token_endpoint`;
   - `grant_types_supported` including `authorization_code`;
   - `capabilities` including `launch-standalone`, `client-public`,
     `client-confidential-symmetric`, `context-standalone-patient` and `permission-patient`;
   - `code_challenge_methods_supported` equal to `["S256"]`.
2. **Given** a request with `Accept: text/html` or with no Accept header, **When** the document
   is fetched, **Then** the response is still the same JSON document.
3. **Given** a FHIR base URL with a path, such as `https://ehr.example.org/apis/fhir`, **When** the
   app fetches `https://ehr.example.org/apis/fhir/.well-known/smart-configuration`, **Then** the
   document is served there, and every endpoint URL in it is absolute.
4. **Given** a configuration that enables `launch-ehr` but has no authorization endpoint, **When**
   the server starts, **Then** startup fails with an error naming the missing
   `authorization_endpoint`.
5. **Given** a configuration that lists `plain` as a PKCE method, **When** the server starts,
   **Then** startup fails. SMART requires `S256` and forbids `plain`.
6. **Given** backend services are enabled, **When** the document is fetched, **Then**:
   - `grant_types_supported` includes `client_credentials`;
   - `token_endpoint_auth_methods_supported` includes `private_key_jwt`;
   - `token_endpoint_auth_signing_alg_values_supported` includes at least one of `RS384` and
     `ES384`;
   - `capabilities` includes `client-confidential-asymmetric`.
7. **Given** a browser-based app on another origin, **When** it fetches the document, **Then** the
   response allows cross-origin reads.
8. **Given** a deployment configured with two FHIR base URLs (an R4 endpoint and an R5 endpoint)
   sharing one authorization server, **When** each well-known URL is fetched, **Then** each
   returns its own document with the same `issuer`, `authorization_endpoint` and
   `token_endpoint`, but its own `scopes_supported` and capabilities as configured.

---

### User Story 2 - Register and manage clients administratively (Priority: P2)

An operator registers apps through an administrative interface, either a programmatic API or
HTTP endpoints protected by the integrator's own administrator authentication. They create
public, confidential-symmetric and confidential-asymmetric clients, set redirect URIs, launch
URL, allowed scopes and grant types. They can also view, update, disable, re-enable and delete
clients, and rotate symmetric secrets. fracm validates every record against SMART and OAuth
rules before saving it.

**Why this priority**: Without registered clients no authorization flow can work. Manual or
administrative registration is how most EHR deployments onboard apps today.

**Independent Test**: Through the administrative interface, create one client of each type, read
them back, update and disable one, rotate a secret, and delete one. Also attempt every invalid
registration listed under Edge Cases and confirm each is rejected with a specific error.

**Acceptance Scenarios**:

1. **Given** valid details for a public client (redirect URI, allowed scopes
   `launch/patient patient/*.rs openid fhirUser`), **When** the operator registers it, **Then** a
   unique `client_id` is issued and the stored record reflects the request. The allowed scopes
   are stored in canonical form.
2. **Given** a confidential-symmetric client, **When** it is registered, **Then** a high-entropy
   `client_secret` is generated and returned **exactly once**. Only a non-reversible
   verification form of the secret is stored.
3. **Given** a confidential-asymmetric client with a JWK Set URL, **When** it is registered,
   **Then**:
   - the record stores the URL;
   - the client's token endpoint authentication method is `private_key_jwt`;
   - the record never contains a private key.
4. **Given** a confidential-asymmetric client that supplies a JWK Set directly, and that set
   contains a private key member (`d`), **When** it is registered, **Then** registration is
   rejected.
5. **Given** a backend-services client, meaning one whose only grant type is
   `client_credentials`, **When** it is registered with symmetric authentication, **Then** it is
   rejected. Backend services require asymmetric authentication.
6. **Given** an existing symmetric client, **When** the operator rotates its secret, **Then** a new
   secret is returned once. The old secret stops verifying at once, or at the end of an optional
   grace period the operator sets.
7. **Given** a disabled client, **When** any component looks the client up for authentication or
   authorization, **Then** the client is reported as unavailable, and the reason is not revealed
   to the requester.

---

### User Story 3 - Let apps register themselves dynamically (Priority: P3)

An app developer's software registers itself by POSTing client metadata to the server's
registration endpoint (RFC 7591). The endpoint URL is advertised in discovery as
`registration_endpoint`. The server validates the metadata, applies the
registration access policy (an initial access token by default, open registration if enabled,
or a trusted software statement), and responds with the issued client information:

- `client_id`;
- `client_secret` for symmetric clients;
- `client_id_issued_at`;
- a `registration_access_token` and `registration_client_uri` for later self-management.

The server may change or narrow requested values, and it reports the values it actually
registered.

**Why this priority**: The IG encourages dynamic registration for conveying public keys. It
makes onboarding scale beyond manual administration. It builds on Story 2's validation and
storage.

**Independent Test**: Use a standard RFC 7591 client to register a public, a symmetric and an
asymmetric (with `jwks_uri`) client. Use the returned registration access token to read, update
and delete each registration (RFC 7592). Verify the error responses for invalid metadata and for
unauthorized registration attempts.

**Acceptance Scenarios**:

1. **Given** valid metadata (`redirect_uris`, `client_name`, `token_endpoint_auth_method: none`,
   `grant_types: ["authorization_code"]`, `scope`), **When** posted to the registration endpoint
   with a valid initial access token, **Then** the response is HTTP 201 and includes the registered
   metadata plus `client_id` and `client_id_issued_at`.
2. **Given** metadata with an invalid redirect URI (for example plain `http` to a non-loopback
   host), **When** registration is attempted, **Then** the response is HTTP 400 with
   `error=invalid_redirect_uri`.
3. **Given** metadata that is invalid in any other way (for example both `jwks` and `jwks_uri`,
   or an unsupported `token_endpoint_auth_method`), **When** registration is attempted, **Then**
   the response is HTTP 400 with `error=invalid_client_metadata` and a description.
4. **Given** a requested `scope` broader than the registration policy permits, **When**
   registered, **Then** the response contains the narrowed `scope` that was actually registered.
5. **Given** a registered client and its `registration_access_token`, **When** the client GETs its
   `registration_client_uri`, **Then** it receives its current registration. **When** it PUTs
   updated metadata, **Then** the update is validated and applied. **When** it sends DELETE,
   **Then** the client is removed, and further use of the token fails.
6. **Given** a missing or wrong registration access token, **When** the management endpoint is
   called, **Then** the response is HTTP 401 and reveals nothing about whether the client exists.
7. **Given** default configuration and no initial access token, **When** registration is
   attempted, **Then** the response is HTTP 401 with `invalid_token`.
8. **Given** an operator-issued single-use initial access token, **When** it is used to register,
   **Then** registration succeeds. **When** it is reused, **Then** the response is HTTP 401.
9. **Given** open registration is explicitly enabled with its restrictive default policy, **When**
   a public client requests `user/*.cruds`, **Then** it is registered with the narrowed scope the
   open policy allows.
10. **Given** a software statement signed by a configured trusted issuer, **When** it is presented
    together with conflicting plain metadata, **Then** the values from the statement win.
    **Given** a statement from an untrusted issuer, **Then** the response is HTTP 400 with
    `unapproved_software_statement`. **Given** a statement with a bad signature, **Then** the
    response is HTTP 400 with `invalid_software_statement`.

---

### User Story 4 - Resolve client keys for asymmetric authentication (Priority: P4)

Other fracm components (asymmetric client authentication at the token endpoint, in a later
feature) need the candidate public keys for a client. The registry provides a key resolver that
follows the IG rules:

- If the client registered a JWK Set URL, keys are fetched from it. Responses are cached no
  longer than the URL's caching headers allow.
- If the client registered a JWK Set directly, those keys are returned.
- A `jku` value presented at authentication time is accepted only if it matches the registered
  URL exactly.

**Why this priority**: This is needed only when asymmetric authentication arrives, but it belongs
with the client registry because it depends on registration data. It is lower priority because
discovery and registration deliver value without it.

**Independent Test**: Register asymmetric clients both ways. Ask the resolver for keys, with and
without a `jku`. Verify that caching, refetching and failure behaviour hold against a controllable
key-set host.

**Acceptance Scenarios**:

1. **Given** a client registered with a JWK Set URL whose host answers with a 10-minute caching
   header, **When** keys are requested twice within 10 minutes, **Then** the host is contacted
   once. **When** they are requested after expiry, **Then** the host is contacted again.
2. **Given** a `jku` that differs from the registered URL in any way, **When** keys are requested,
   **Then** resolution fails without contacting that URL.
3. **Given** a client registered with an inline JWK Set, **When** a `jku` is presented, **Then**
   resolution fails.
4. **Given** a key-set host that is unreachable or returns invalid content, **When** keys are
   requested, **Then** resolution fails with a distinguishable "keys unavailable" outcome.
   Previously cached keys may be used only while still within their caching lifetime.
5. **Given** a request for a key ID not in the cached set, **When** keys are requested, **Then**
   the resolver refetches once, subject to a minimum refetch interval, before reporting "key not
   found". This lets key rotation take effect without waiting for cache expiry.

---

### Edge Cases

- **Redirect URIs.** A redirect URI must be absolute and must not contain a fragment. It must use
  `https`, or one of:
  - `http` to a loopback address (`127.0.0.1`, `[::1]`, `localhost`) for native or development
    apps;
  - a private-use URI scheme for native apps (RFC 8252).

  Wildcards in redirect URIs are rejected. Redirect URIs are compared later by exact string
  match.
- **Mixed or missing authentication data.**
  - Supplying both `jwks` and `jwks_uri` is rejected.
  - An asymmetric client with neither is rejected.
  - A public or symmetric client that supplies `jwks` or `jwks_uri` is rejected
    (`keys-not-allowed`). Keys are never silently ignored.
- **Key validation.** Every supplied JWK must have:
  - `kty` and a `kid` unique within the set;
  - RSA keys: `n` and `e`, with a modulus of at least 2048 bits;
  - EC keys: `crv`, `x` and `y`, with the curve consistent with the advertised algorithms
    (P-384 for ES384).

  Private key members (`d`, `p`, `q`, `dp`, `dq`, `qi`, `k`) are rejected. Symmetric (`oct`)
  keys are rejected.
- **Unsafe JWK Set URLs.** A JWK Set URL must be `https`. URLs that resolve to loopback,
  link-local or private network addresses are rejected by default to prevent server-side
  request forgery, with an explicit opt-out for development. Responses larger than a configured
  maximum size are rejected. Redirects are not followed.
- **Grant type and response type consistency.** `authorization_code` requires at least one
  redirect URI. `client_credentials` requires asymmetric authentication. `refresh_token` must
  accompany `authorization_code`. Unknown grant types are rejected.
- **Scopes.** Allowed scopes are parsed with feature 001's parser. Invalid tokens are rejected, or
  dropped under lenient policy. Backend-services clients may hold only `system/` resource scopes
  unless the operator explicitly overrides this.
- **Duplicates and identifiers.** A caller-supplied `client_id` that collides with an existing
  one is rejected. Generated client IDs are unguessable and URL-safe.
- **Concurrent updates.** Two concurrent updates to the same client must not silently overwrite
  each other. The second update is detected and rejected as conflicting.
- **Disabled and deleted clients.** These cannot authenticate. Deletion also revokes the
  client's registration access token. Whether existing access tokens are revoked is decided by
  the token feature, which receives a deletion notification.
- **Discovery with optional features off.** When introspection, revocation, registration or
  management endpoints are not configured, the corresponding fields are omitted, never `null`.
- **Unicode and length limits.** Client names and other display metadata are length-limited and
  stored as given. Localised variants (`client_name#de`, RFC 7591 §2.2) are preserved.
- **Rate limiting.** fracm does not impose a rate limiter. The registration router accepts an
  optional integrator-supplied `before_register` hook. It runs before any processing and may reject
  the request (for example HTTP 429) to bound registration floods and repeated failures.

## Requirements *(mandatory)*

### Functional Requirements

**Discovery**

- **FR-001**: The system MUST serve the SMART configuration document at `{fhir-base}/.well-known/smart-configuration` for each configured FHIR base URL, appending the path segment even when the base URL has a path.
- **FR-002**: The response MUST be JSON with content type `application/json`, whatever the Accept header.
- **FR-003**: The document MUST include `token_endpoint`, `grant_types_supported`, `capabilities` and `code_challenge_methods_supported`. `code_challenge_methods_supported` MUST contain `S256` and MUST NOT contain `plain`.
- **FR-004**: The document MUST include these conditional fields when their condition holds, and MUST omit any field that is not configured. It MUST never emit `null`.
  - `authorization_endpoint` is required when `launch-ehr` or `launch-standalone` is enabled.
  - `issuer` and `jwks_uri` are required when `sso-openid-connect` is enabled.
  - `token_endpoint_auth_signing_alg_values_supported` (including `RS384` and/or `ES384`) is required when `private_key_jwt` is advertised.
- **FR-005**: The document MUST support the IG's optional and recommended fields when configured: `scopes_supported`, `response_types_supported`, `token_endpoint_auth_methods_supported`, `registration_endpoint`, `introspection_endpoint`, `revocation_endpoint`, `management_endpoint`, `user_access_brand_bundle`, `user_access_brand_identifier`, `associated_endpoints` (experimental), and integrator-defined extension fields. It MUST NOT emit the deprecated `smart_app_state_endpoint`.
- **FR-006**: All endpoint URLs in the document MUST be absolute.
- **FR-007**: The system MUST validate the configuration when the server starts and refuse to start on any inconsistency. Inconsistencies include:
  - a required or conditional field is missing;
  - `plain` is listed as a PKCE method;
  - a capability is enabled whose prerequisite is missing;
  - a scope listed in `scopes_supported` is not valid per feature 001;
  - an unknown capability string is not a full URI (the IG reserves simple strings for SMART).
- **FR-008**: The system MUST derive `grant_types_supported`, `token_endpoint_auth_methods_supported` and the client-type capabilities from the enabled features, so that they cannot contradict each other. The integrator MAY add to them but MUST NOT be able to produce a contradiction.
- **FR-009**: The discovery response MUST permit cross-origin reads and MUST carry caching headers. The default is a short public cache lifetime, which is configurable.
- **FR-010**: Integrators MUST be able to obtain the discovery document as data, without HTTP, for testing and for embedding into their own routes.

**Client registry**

- **FR-011**: The system MUST persist clients durably. Each record has:
  - `client_id` (unique);
  - client type: `public`, `confidential-symmetric` or `confidential-asymmetric`;
  - `token_endpoint_auth_method`: `none`, `client_secret_basic`, `client_secret_post` or `private_key_jwt`;
  - grant types and redirect URIs;
  - an optional launch URL (for EHR launch);
  - allowed scopes, stored canonically using feature 001;
  - for asymmetric clients: JWK Set URL or inline JWK Set, and allowed signing algorithms;
  - a secret verifier, for symmetric clients;
  - display metadata: name and localised names, logo, client URI, policy URI, terms-of-service URI, contacts;
  - software ID and version;
  - allowed audiences: the configured FHIR base URLs the client may obtain access for (FR-034);
  - status: active or disabled;
  - timestamps: created, updated, secret expiry;
  - registration origin: administrative or dynamic;
  - a version marker for concurrency control.
- **FR-012**: The system MUST validate every create and update against the rules in Edge Cases and reject invalid input with a specific, machine-readable reason. Asymmetric clients MUST use `private_key_jwt`, symmetric clients `client_secret_basic` or `client_secret_post`, and public clients `none`. A client's `token_endpoint_auth_method` MUST also be one the server advertises in `token_endpoint_auth_methods_supported` for every FHIR endpoint the client may access.
- **FR-013**: The system MUST generate client identifiers that are unguessable and URL-safe. It MUST generate symmetric secrets of at least 256 bits of entropy, and return each secret only at creation or rotation.
- **FR-014**: The system MUST store only a salted, slow, non-reversible verifier for symmetric secrets. It MUST provide constant-time verification. The verifier algorithm and work factor MUST be upgradable without forcing secret rotation (rehash on successful verification).
- **FR-015**: The system MUST NOT store or return private key material for any client.
- **FR-016**: The system MUST provide administrative operations, both as an in-process API and as mountable HTTP endpoints, to:
  - create, read, list (paginated, filterable by status and type), update and partially update clients;
  - disable, re-enable and delete clients;
  - rotate secrets, with an optional grace period during which the previous secret also verifies.

  The HTTP endpoints MUST require an integrator-provided administrator authorization check. fracm MUST NOT ship them unprotected.
- **FR-017**: The system MUST detect concurrent conflicting updates to the same client and reject the later one.
- **FR-018**: The system MUST expose a lookup that later components use to fetch an *active* client by `client_id`. Disabled, deleted or unknown clients MUST all produce the same "unavailable" outcome to callers outside the registry.
- **FR-019**: The system MUST provide the client's allowed scopes as a scope set usable directly as the `allowed` input of feature 001's negotiation.
- **FR-020**: The system MUST emit lifecycle events (created, updated, disabled, enabled, secret-rotated, deleted) that integrators and later fracm components can subscribe to, for example to revoke tokens on deletion or to audit. Events MUST NOT include secrets.

**Dynamic registration (RFC 7591 / RFC 7592)**

- **FR-021**: When enabled, the system MUST expose a registration endpoint that accepts RFC 7591 client metadata as JSON. It MUST advertise the endpoint as `registration_endpoint` in discovery.
- **FR-022**: On success the endpoint MUST respond HTTP 201 with:
  - the registered metadata (which may differ from the request);
  - `client_id`, `client_id_issued_at`;
  - `client_secret` and `client_secret_expires_at` for symmetric clients;
  - `registration_access_token` and `registration_client_uri`.
- **FR-023**: On failure the endpoint MUST respond HTTP 400 with `invalid_redirect_uri`, `invalid_client_metadata`, `invalid_software_statement` or `unapproved_software_statement`, as RFC 7591 §3.2.2 defines.
- **FR-024**: A configurable registration access policy decides who may register dynamically. fracm MUST support three models, which can be combined:
  - **(a) Initial access tokens** (RFC 7591 §3). This is the **default**. The bearer token is issued by an operator through the administrative interface, stored only as a non-reversible verifier, may be single-use or limited to N uses, has an expiry, and may carry a registration-policy profile that constrains what it can register. A missing or invalid token yields HTTP 401 with `invalid_token`.
  - **(b) Open registration.** This is disabled unless the operator explicitly enables it. Open registrations SHOULD be confined to a restrictive default policy, for example public clients with patient-level scopes only.
  - **(c) Signed software statements** (RFC 7591 §2.3). These are verified against operator-configured trusted issuers and their public keys. Claims in a verified statement take precedence over the same claims sent as plain metadata. An unverifiable or untrusted statement yields `invalid_software_statement` or `unapproved_software_statement`.

  An attempt that no enabled model authorizes MUST be rejected.
- **FR-025**: The system MUST apply a registration policy that can narrow requested metadata (scopes, grant types, token lifetimes) and fill in defaults. The registration response MUST report the effective values.
- **FR-026**: The system MUST implement RFC 7592 client configuration: read (GET), update (PUT, full replacement) and delete (DELETE) at `registration_client_uri`, authorized by the `registration_access_token`. The token MUST be stored only as a non-reversible verifier. It MUST be rotatable, and MUST be invalidated on client deletion.
- **FR-027**: Registration and management responses MUST carry `Cache-Control: no-store`.

**Key resolution for asymmetric clients**

- **FR-028**: The system MUST provide a key resolver that returns the candidate public keys for a client. It MUST follow the IG algorithm:
  - a presented `jku` MUST match the registered JWK Set URL exactly, otherwise resolution fails;
  - without a `jku`, the registered URL or the inline set is used.
- **FR-029**: Fetched key sets MUST be cached no longer than the response's caching headers permit, with a configurable maximum and a default when no caching header is present. Fetches MUST:
  - use `https`;
  - honour timeouts;
  - enforce a maximum response size;
  - refuse redirects;
  - refuse private or loopback destinations unless explicitly allowed.
- **FR-030**: When a requested key ID is missing from a cached set, the resolver MUST refetch at most once per configurable minimum interval before reporting that the key was not found.

**Multiple FHIR base URLs**

- **FR-033**: The configuration MUST allow one or more FHIR base URLs, each with its own discovery document. A base URL may override the deployment-wide capabilities, supported scopes, FHIR version and extension fields. All base URLs share one authorization server (issuer and endpoints) and one client registry.
- **FR-034**: A client record MUST be able to restrict which configured FHIR base URLs (audiences) it may obtain access for. An empty restriction means every configured base URL. A later feature uses this restriction to validate the `aud` authorization parameter.
- **FR-035**: Configuration validation (FR-007) MUST run for every base URL. Base URLs MUST be unique after normalisation: scheme and host in lowercase, and no trailing slash.

**General**

- **FR-031**: Every SHALL/SHOULD in the IG's conformance page, and the registration-related statements in the asymmetric client authentication page, MUST be traceable to at least one automated test.
- **FR-032**: All behaviour MUST be available to integrators as composable building blocks: configuration objects, storage interfaces with a provided durable implementation, and mountable HTTP route groups. Integrators can then host discovery, administration and registration under their own application.

### Key Entities

- **Server configuration**: The integrator's declaration of one or more FHIR base URLs, issuer, enabled capabilities, endpoint URLs, supported scopes, supported auth methods and algorithms, and optional extension fields. It is validated at startup and is the single source for the discovery document.
- **Discovery document**: The JSON representation served at the well-known location. It is derived from the server configuration.
- **Client**: A registered app (see FR-011). Its lifecycle states are active and disabled; deletion is terminal. It is related to its allowed scopes (feature 001), its key source and its registration credentials.
- **Client secret verifier**: The non-reversible form of a symmetric client's secret. Each client has one current verifier, and at most one previous verifier during a rotation grace period.
- **Key source**: Either a JWK Set URL or an inline public JWK Set, plus its fetch and cache state.
- **Registration access token verifier**: The non-reversible form of an RFC 7592 management credential. It is tied to exactly one client.
- **Registration policy**: Integrator-provided rules that authorize, narrow and default dynamic registrations. Named policy profiles can be attached to initial access tokens and to trusted software-statement issuers. Open registration has its own restrictive profile.
- **Initial access token**: An operator-issued credential that authorizes dynamic registration. It is stored only as a verifier and has an expiry, a use limit and an optional policy profile.
- **Trusted software-statement issuer**: An operator-configured issuer identifier plus its public keys and policy profile, used to verify software statements.
- **FHIR endpoint**: One configured FHIR base URL with its per-endpoint overrides. It has exactly one discovery document and may appear as a client's allowed audience.
- **Client lifecycle event**: A notification of a change to a client, carrying no secrets.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: 100% of the SHALL statements on the IG conformance page that concern the discovery document are covered by passing automated tests.
- **SC-002**: The discovery document validates without errors against a JSON Schema derived independently from the IG conformance page's field table, and against the IG capability-set rules, for each supported capability set:
  - patient standalone;
  - patient EHR launch;
  - clinician standalone;
  - clinician EHR launch;
  - backend services.
- **SC-003**: 100% of the invalid configurations and invalid client registrations enumerated in this spec are rejected, each with a distinct, documented reason. No valid example is rejected.
- **SC-004**: A standard RFC 7591/7592 client library can register, read, update and delete a client against a fracm server with no fracm-specific code.
- **SC-005**: An integrator can go from an empty project to a running server that serves discovery and accepts one administratively registered client in under 30 minutes, following only the quickstart.
- **SC-006**: Discovery responses are served in under 50 milliseconds at the 95th percentile under 200 concurrent requests on a typical deployment.
- **SC-007**: Key resolution for a client with a cached key set completes without any network call, and a newly rotated key becomes usable within the minimum refetch interval.
- **SC-008**: No secret, initial access token, registration access token or private key material appears in any stored record, log line, lifecycle event or API response other than the single creation or rotation response.
- **SC-009**: With default configuration, 0% of registration attempts without a valid initial access token succeed.

## Assumptions

- **IG version.** The target is SMART App Launch v2.2.0. The User-Access Brands content (`user_access_brand_bundle` and the bundle itself) is only *advertised* here when configured. Serving brand bundles is a separate feature.
- **Durable storage.** The registry is backed by the project's relational database, according to the constitution. Storage sits behind an interface, so integrators may supply their own.
- **Administrator authentication.** fracm does not authenticate administrators itself. Integrators plug in their own check, and fracm refuses to mount the administrative HTTP endpoints without one.
- **Launch URL.** The launch URL (for EHR launch) is stored on the client as an extension field. RFC 7591 has no standard name for it, so it uses the SMART community's de facto `launch_uri` metadata name, and it is exposed in administrative and registration APIs.
- **Server signing keys.** Publishing the server's own signing keys (`jwks_uri` content) and issuing tokens are out of scope. They arrive with the authorization server and token features. Here, `jwks_uri` is a configured URL that is validated for presence when OpenID Connect is enabled.
- **Client authentication at the token endpoint.** Verifying `client_secret_basic` and `private_key_jwt` assertions belongs to the token-endpoint feature. This feature provides the stored data, secret verification and key resolution that the token feature uses.
- **Defaults.** Symmetric secrets do not expire unless the operator or registration policy sets an expiry. The default discovery cache lifetime is 1 hour. The default JWK Set cache, when no caching header is present, is 5 minutes, with a 1-hour maximum. The minimum key refetch interval is 60 seconds. The JWK Set response limit is 64 KB, and the fetch timeout is 5 seconds.
- **Multiple FHIR base URLs.** One deployment may serve several FHIR base URLs (resource servers), for example an R4 and an R5 endpoint, or several facilities. Each has its own discovery document, and they share **one client registry** (FR-033). Full tenant isolation, with separate registries and keys per tenant, is out of scope.
