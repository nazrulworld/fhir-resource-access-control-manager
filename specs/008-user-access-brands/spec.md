# Feature Specification: User-Access Brands

**Feature Branch**: `008-user-access-brands`

**Created**: 2026-12-04

**Status**: Draft

**Input**: User description: "User-access brands"

> **Maturity.** SMART App Launch v2.2.0 publishes "User-access Brands and Endpoints"
> (brands.html) as part of the STU 2.2 guide. It is not marked experimental there, so this
> feature is not marked experimental either (Principle I applies only to features the guide marks
> experimental).

## Clarifications

### Session 2026-12-04

- Q: Where do health data providers manage their brand, portal and endpoint data by default? →
  A: In a default fracm database store with admin API endpoints for managing brands, portals and
  endpoints, behind a replaceable interface; settings can seed the store.
- Q: When brands are seeded from settings and later edited through the admin API, what happens at
  the next restart? → A: Settings seed the store only when it is empty; afterwards the store is
  the single source of truth, seed data is ignored, and a warning is logged if it differs from
  the store.
- Q: By default, where is each Brand Bundle served? → A: At its own address on the authorization
  server's public origin, one path per bundle (for example
  `https://ehr.example.org/brands/good-health.json`); mounting elsewhere, such as under a FHIR
  base URL, is an explicit choice.

## Overview

Patient-facing apps need to show people a list of the places they get care (hospitals,
clinics, insurers, labs, pharmacies), with recognisable names and logos, and then connect
them to the right FHIR endpoint. SMART App Launch "User-access Brands and Endpoints" defines a
standard way for a health data provider to publish this: a public **Brand Bundle** containing
**Brands** (organizations as the public knows them, with logos, websites, addresses, categories
and patient portals) and **Endpoints** (the FHIR base URLs behind those portals). Each FHIR
server's discovery document then points to its bundle and names its own primary brand.

fracm already advertises a bundle URL and brand identifier when an integrator configures them
(feature 002), but it cannot produce or serve a bundle, and it does not check that the two
fields agree with any bundle. This feature lets a fracm-based deployment describe its brands,
portals and endpoints once, publish a conforming Brand Bundle at a stable public address, and
keep every endpoint's discovery document consistent with it.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - A provider publishes its brand bundle (Priority: P1)

A health system running a fracm-based server describes its brand ("Good Health"), its patient
portal and the FHIR endpoint behind it. fracm publishes a Brand Bundle that any app or
aggregator can download without signing in, from a browser or a server.

**Why this priority**: The bundle is the deliverable of the capability; nothing else is useful
without it.

**Independent Test**: Configure one brand with one portal and one endpoint, request the bundle
URL with no credentials, and check the response against the IG's Brand Bundle, Brand and
Endpoint profiles.

**Acceptance Scenarios**:

1. **Given** one brand, one portal and one FHIR endpoint configured, **When** anyone requests
   the bundle URL without credentials, **Then** they receive a FHIR `Bundle` of type
   `collection` containing one Organization (the brand) and one Endpoint, with
   `Bundle.timestamp` set to the time of the last content change.
2. **Given** that bundle, **When** it is checked against the User Access Brands Bundle, User
   Access Brand and User Access Endpoint profiles, **Then** it is valid: the brand has a name and
   exactly one website contact; the endpoint has its FHIR base URL as address, an `active`
   status, the `hl7-fhir-rest` connection type, the placeholder payload type, at least one FHIR
   version and at least one developer configuration URL; every portal endpoint is also listed in
   the brand's endpoints.
3. **Given** a browser app on another origin, **When** it requests the bundle, **Then** the
   response permits cross-origin reading (CORS) for that GET.
4. **Given** the brand's portal has a name, description, URL and logo, **When** the bundle is
   requested, **Then** the brand carries a portal entry with those details and references the
   endpoint(s) the portal serves.

---

### User Story 2 - Discovery and bundle always agree (Priority: P1)

An app that finds a FHIR server first reads its discovery document. It must be able to follow
`user_access_brand_bundle` to the bundle and find exactly one brand matching
`user_access_brand_identifier`. fracm fills in these two fields from the published bundle and
refuses configurations where they would disagree.

**Why this priority**: The IG's hard rules (SHALL) sit here: the identifier must match exactly
one brand, and it must be present when the bundle has more than one brand. A mismatch breaks
every app that relies on discovery.

**Independent Test**: Configure two brands sharing one endpoint, mark one as that endpoint's
primary brand, and check the endpoint's discovery document; then configure an identifier that
matches no brand (or two) and check the configuration is rejected with a clear message.

**Acceptance Scenarios**:

1. **Given** a published bundle and an endpoint whose primary brand is "Good Health", **When**
   an app reads that endpoint's discovery document, **Then** `user_access_brand_bundle` is the
   bundle's absolute URL and `user_access_brand_identifier` equals an identifier carried by
   exactly one Organization in the bundle.
2. **Given** a bundle with more than one brand, **When** an endpoint that links to it has no
   primary brand identifier, **Then** the configuration is rejected when it is built, naming the
   endpoint.
3. **Given** a primary brand identifier that matches no brand, or matches more than one brand,
   **When** the configuration is built, **Then** it is rejected, naming the identifier and the
   endpoint.
4. **Given** a primary brand identifier with a value but no system, **When** the configuration is
   built, **Then** it is accepted with a warning (the IG requires a value and recommends a
   system).
5. **Given** a FHIR endpoint served by this deployment that links to the bundle, **When** the
   bundle is built, **Then** that endpoint appears in the bundle and is referenced by at least
   one brand; otherwise the configuration is rejected.

---

### User Story 3 - Apps can cache the bundle cheaply (Priority: P2)

Aggregators re-check thousands of bundles regularly. They send the previous `ETag` and expect a
short "not modified" answer when nothing changed.

**Why this priority**: The IG asks publishers to send weak ETags and apps to use
`If-None-Match`; without it every refresh downloads the full bundle.

**Independent Test**: Fetch the bundle, repeat the request with its `ETag` in `If-None-Match`,
then change a brand and repeat again.

**Acceptance Scenarios**:

1. **Given** a bundle response, **When** it is inspected, **Then** it carries a weak `ETag` and a
   `Cache-Control` header with a configurable maximum age.
2. **Given** an unchanged bundle, **When** an app repeats the request with the previous `ETag`
   in `If-None-Match`, **Then** it receives "304 Not Modified" with no body.
3. **Given** a brand's content changes, **When** the bundle is next requested, **Then** the
   `ETag` and `Bundle.timestamp` both change; when the stored data does not change (including
   across a restart), they stay the same.
4. **Given** a client that accepts compressed responses, **When** it requests the bundle,
   **Then** the response is compressed.

---

### User Story 4 - Health systems with many brands and portals (Priority: P2)

A regional health system has a parent brand, several affiliated hospitals and clinics (some
sharing a portal, one with its own), and both an R4 and an R5 endpoint behind one portal. It
wants all of these to appear correctly in apps.

**Why this priority**: The IG expects vendors to support a brand hierarchy beyond the primary
brand ("SHOULD"). Most real deployments have more than one brand.

**Independent Test**: Configure a parent brand, two affiliated brands that point to the parent
for their portal, one brand with its own portal, and one portal with two endpoints; check the
resulting bundle and the hierarchy rules.

**Acceptance Scenarios**:

1. **Given** an affiliated brand whose portal is provided by its parent, **When** the bundle is
   built, **Then** the affiliated brand references its parent (`partOf`) and carries no portal of
   its own, and the parent carries the portal details.
2. **Given** a chain where a brand's "access provided by" parent itself points to another
   parent, **When** the configuration is built, **Then** it is rejected, because the IG limits
   that chain to a depth of two.
3. **Given** one portal served by an R4 and an R5 endpoint, **When** the bundle is built,
   **Then** both endpoints appear, each declaring its own FHIR version, and the portal references
   both.
4. **Given** a brand with categories (for example healthcare provider and pharmacy), aliases
   (former names) and addresses, **When** the bundle is built, **Then** they appear on the brand,
   with categories drawn only from the IG's user-access category value set.
5. **Given** brands or endpoints that are not active, **When** the bundle is built with default
   settings, **Then** they are left out; an integrator can choose to publish them with their
   status.

---

### User Story 5 - Providers manage their brands; integrators can bring their own store (Priority: P3)

A health data provider's administrator adds a new clinic brand, changes a portal logo and
retires an endpoint through fracm's admin API, and the published bundle follows. A vendor that
already keeps brand data in its own customer database plugs that in as the store instead.
Another vendor already publishes its bundle elsewhere and only wants fracm's discovery fields
to point at it.

**Why this priority**: The IG requires publishers to let health data providers manage every
must-support element; the default store and admin API meet that out of the box, while the
replaceable store and external bundles cover other deployments (Principle II).

**Independent Test**: Through the admin API, create, update and delete a brand, portal and
endpoint and check the published bundle, `ETag` and timestamp follow; try an invalid change and
check it is refused; plug in a custom store and repeat; configure an external bundle URL and check
discovery advertises it unchanged.

**Acceptance Scenarios**:

1. **Given** an administrator with admin access, **When** they create, update or delete a brand,
   portal or endpoint through the admin API, **Then** the next bundle reflects the change with a
   new `ETag` and timestamp, without a restart.
2. **Given** a change through the admin API that would break a bundle rule (for example a portal
   endpoint missing from its brand, a duplicate identifier, or a primary brand identifier left
   matching nothing), **When** it is submitted, **Then** it is refused with every problem listed,
   and nothing is stored.
3. **Given** a caller without admin access, **When** it calls the brand admin API, **Then** it is
   refused, as for the other admin endpoints.
4. **Given** an integrator-provided store, **When** its data changes, **Then** the next bundle
   reflects the change with a new `ETag` and timestamp, without a restart.
5. **Given** data from an integrator-provided store that breaks a bundle rule, **When** the bundle is built,
   **Then** the previous valid bundle keeps being served, the problem is reported to the
   integrator, and no invalid bundle is published.
6. **Given** a bundle published outside fracm, **When** an endpoint is configured with that URL
   and a primary brand identifier, **Then** discovery advertises both as configured, as it does
   today, and fracm does not serve a bundle for that endpoint.
7. **Given** brand data with customer-supplied identifiers (any system and value), **When** the
   bundle is built, **Then** every identifier is published as supplied.
8. **Given** a served endpoint linked to a bundle, **When** an administrator sets it to `off`,
   **Then** the change is refused with `link-endpoint-absent` until the link is removed.

---

### Edge Cases

- A deployment serves several FHIR endpoints for different health data providers: each provider
  gets its own bundle at its own address, and each endpoint links to the bundle of its provider.
- Two brands carry the same identifier: rejected, since the primary identifier must match
  exactly one brand and apps de-duplicate brands by identifier.
- A portal references an endpoint that is not in the bundle, or a portal endpoint is missing
  from the brand's endpoint list: rejected (profile rule uab-1).
- A brand has no portal and no "access provided by" parent: rejected, because no app could
  connect through it; a brand used only as a parent for affiliation, with no parent of its own,
  is allowed.
- A website, contact or address with the `home` use cannot be expressed; the published bundle
  never carries one (profile rules org-2, org-3).
- A logo is not an `https:` or `data:` URL: rejected. Logos are published as URLs; fracm does
  not host logo files.
- Any URL in the bundle (website, portal, logo, developer configuration, endpoint address) is
  not absolute `https`: rejected, except loopback `http` when development mode allows it, as for
  discovery.
- A value is recorded as unknown or declined: only the data-absent reasons `asked-unknown` and
  `asked-declined` are accepted; any other reason is rejected.
- A change that would leave a discovery link without its brand or endpoint (for example making
  the linked brand inactive, or switching off the linked served endpoint) is refused and names
  the link; the link must be changed or removed first. A bundle with no links may become empty;
  it is then served, valid and empty.
- A request uses a method other than GET, HEAD or the CORS preflight: refused.
- Settings carry seed brands but the store already holds brand data (for example after admin
  edits): the store is left unchanged and a warning is logged; an administrator who deletes every
  brand gets an empty store, which is seeded again at the next start only if seed data is still
  configured.
- A request carries credentials: they are ignored; the response is the same public bundle.
- Stored brand data is invalid when the server starts (for example changed directly in an
  integrator store): sign-in and tokens keep working; bundles answer "unavailable" and discovery
  omits the brand fields until the data is fixed.
- An endpoint advertises an FHIR version other than the one fracm serves at that base URL:
  rejected; the endpoint's version is taken from the endpoint's configuration.

## Requirements *(mandatory)*

### Functional Requirements

**Publishing the bundle**

- **FR-001**: The system MUST publish each configured Brand Bundle at a stable, absolute,
  public address, readable with GET (and HEAD) without authentication. By default each bundle is
  served at its own path on the authorization server's public origin (for example
  `https://ehr.example.org/brands/good-health.json`); serving it at another address, such as under
  a FHIR base URL, MUST be possible as an explicit choice. Two bundles MUST NOT share an address.
- **FR-002**: The bundle MUST be a FHIR `Bundle` of type `collection` containing only User
  Access Brand Organizations and User Access Endpoints, in JSON.
- **FR-003**: `Bundle.timestamp` MUST be the time of the last change to the bundle's content.
  The bundle's `meta.lastUpdated` MUST be populated with the same instant, and each entry's
  `meta.lastUpdated` with that resource's last change where it is known.
- **FR-004**: Each entry MUST have a unique, non-versioned `fullUrl`, and references between
  brands and endpoints MUST resolve within the bundle.
- **FR-005**: Bundle responses MUST allow cross-origin GET (CORS), including preflight.
- **FR-006**: Bundle responses MUST carry a weak `ETag` derived from the content and a
  configurable `Cache-Control` maximum age; a request whose `If-None-Match` matches MUST receive
  "304 Not Modified". The `ETag` and timestamp MUST stay the same while the bundle's stored data
  and the settings it is rendered from are unchanged, including across restarts. A change to
  unpublished (for example inactive) entries MAY move them; a settings-only change moves the
  `ETag` but not the timestamp (both documented as deviations).
- **FR-007**: The system MUST compress bundle responses when the client accepts compression.
- **FR-008**: The system MUST support more than one bundle per deployment, each with its own
  address and content.

**Brands**

- **FR-009**: Each brand MUST have a name and exactly one public website, and MAY have aliases,
  addresses, identifiers, categories, a logo with its license link, a link to another bundle,
  portals, endpoints and a parent brand.
- **FR-010**: Brand identifiers MUST be accepted as supplied (any system and value). The system
  MUST warn when a brand has no identifier in the recommended form (system `urn:ietf:rfc:3986`,
  value the brand's HTTPS web address without `www.` or a path).
- **FR-011**: Brand categories MUST come from the IG's user-access category value set (healthcare
  provider, insurance, laboratory, imaging, pharmacy, health information network, health data
  aggregator); any other category is rejected.
- **FR-012**: Address country SHOULD be an ISO 3166-1 alpha-2 code; other values MUST produce a
  warning. Addresses and contacts MUST NOT carry the `home` use; the published bundle never contains
  one.
- **FR-013**: Each portal MAY have a name, a description, a URL, a logo with its license link,
  and MUST reference one or more endpoints in the same bundle. Every portal endpoint MUST also be
  listed in the brand's endpoints.
- **FR-014**: A brand MAY reference a parent brand. A brand whose user access is provided by a
  parent MUST NOT carry portals, and its parent MUST carry them; chains of "access provided by"
  links deeper than two MUST be rejected. Parent references MUST resolve within the bundle and
  MUST NOT form a cycle.
- **FR-015**: Every brand MUST either carry at least one portal or reference a parent that does,
  unless it serves only as a parent of other brands and has no parent of its own.
- **FR-016**: Two brands in one bundle MUST NOT share an identifier.

**Endpoints**

- **FR-017**: Each endpoint MUST have its FHIR base URL as address, a status, the
  `hl7-fhir-rest` connection type, the placeholder payload type `none`, at least one FHIR version,
  and at least one `https` URL where developers configure access; it MAY have a fallback name.
- **FR-018**: For an endpoint served by this deployment, the address and FHIR version MUST be
  taken from that endpoint's fracm configuration, not entered separately.
- **FR-019**: Endpoints for FHIR servers outside this deployment (for example a peer system of
  the same provider) MUST be allowed, with their address and version supplied explicitly.
- **FR-020**: Every endpoint in a bundle MUST be referenced by at least one brand (the IG's
  "primary brand" rule).

**Status**

- **FR-021**: By default, only active brands and endpoints MUST be published; an integrator MUST
  be able to choose to publish other statuses. Leaving an endpoint out MUST also remove it from
  every portal and brand that references it.

**Discovery consistency**

- **FR-022**: For an endpoint linked to a bundle served by fracm, the discovery document MUST
  advertise `user_access_brand_bundle` as that bundle's absolute address and
  `user_access_brand_identifier` as the endpoint's primary brand identifier, without the
  integrator repeating them.
- **FR-023**: The primary brand identifier MUST have a value and SHOULD have a system (a warning
  when absent), and MUST match exactly one brand's identifier in the linked bundle.
- **FR-024**: When the linked bundle has more than one brand, the endpoint MUST name a primary
  brand identifier.
- **FR-025**: A served endpoint that links to a bundle served by fracm MUST appear as an endpoint
  in that bundle.
- **FR-026**: An endpoint MAY instead link to a bundle published outside fracm; the system MUST
  then advertise the configured URL and identifier as given, and MUST NOT check them against the
  external bundle.

**Brand store and validation**

- **FR-027**: Brand, portal and endpoint data MUST be kept in a brand store. fracm MUST ship a
  default database-backed store behind a replaceable interface, so an integrator can supply its
  own store (for example its own customer database). Settings MAY seed the default store with
  brands, portals and endpoints; seeding MUST happen only when the store holds no brand data.
  Once the store holds data it is the single source of truth: seed data MUST NOT change it, and
  the system MUST log a warning at start when seed data differs from the stored data.
- **FR-027a**: fracm MUST provide admin API endpoints to list, read, create, update and delete
  brands (including their portals) and endpoints, and to manage each bundle's membership and each
  served endpoint's primary brand identifier, covering every must-support element of the User
  Access Brand and User Access Endpoint profiles. The endpoints MUST be protected like the other
  admin endpoints.
- **FR-028**: Settings-supplied seed data MUST be validated when the configuration is built, and
  every problem reported at once with its location. Admin API changes MUST be validated before
  they are stored, against the bundle as it would be after the change; an invalid change MUST be
  refused with every problem listed and MUST leave the store unchanged. Data from an
  integrator-provided store MUST be validated before each publication; an invalid result MUST
  NOT be published, the last valid bundle MUST keep being served, and the failure MUST be
  reported to the integrator.
- **FR-029**: Changes through the admin API MUST be reflected in the next bundle response served
  by the same process, and in every other process of the deployment within the configured
  revision check interval (1 second by default; an integrator may set 0–60 seconds).
  Changes made directly in an integrator-provided store MUST be published without a restart,
  within a configurable refresh interval. An integrator-provided store MUST report a new revision
  and a new change time for every bundle whose data it changes, whether the change comes through
  fracm or directly.
- **FR-030**: Unknown or declined values MUST be expressible only with the data-absent reasons
  `asked-unknown` and `asked-declined`; any other reason MUST be rejected.
- **FR-031**: Every URL in a bundle MUST be absolute `https`, except loopback `http` when
  development mode allows it; logos MAY also be `data:` URLs.

**Library use and documentation**

- **FR-032**: Building and validating a bundle MUST be possible without serving it over HTTP, so
  integrators can produce a bundle file for publication elsewhere or check one in tests.
- **FR-033**: The documentation MUST include a guide to user-access brands with a runnable
  example (one brand, one portal, one endpoint), the hierarchy rules, and how discovery fields
  are derived; each IG requirement MUST be traced to an automated test.

### Key Entities

- **Brand Bundle**: The published collection of brands and endpoints for one health data
  provider; has an address, a content timestamp and a content version (`ETag`).
- **Brand**: An organization as the public recognises it: name, aliases, identifiers, website,
  addresses, categories, logo and license, optional parent, endpoints, portals, status.
- **Portal**: A patient portal of a brand: name, description, URL, logo and license, and the
  endpoints it connects to.
- **Endpoint** (`BrandEndpoint` in code): A FHIR base URL offering user access: address, status,
  FHIR versions, developer configuration URLs, fallback name. Either one of this deployment's FHIR
  endpoints or an external peer.
- **Primary brand identifier** (held by a `DiscoveryLink` in code): Per served FHIR endpoint, the
  identifier of the brand that endpoint advertises in discovery; must match exactly one brand in
  the linked bundle.
- **Brand store**: Where brand, portal and endpoint data is kept: fracm's default database store
  (managed through the admin API, optionally seeded from settings) or an integrator-provided
  store.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: An integrator following the guide publishes a valid bundle for one brand, one
  portal and one endpoint, with discovery linked to it, in under 15 minutes.
- **SC-002**: 100% of bundles fracm publishes pass validation against the IG's Brand Bundle,
  Brand and Endpoint profiles in the automated test suite, including the multi-brand hierarchy
  and multi-version examples.
- **SC-003**: 100% of the brands page's SHALL statements that apply to a publisher or FHIR
  server, and each profile invariant, are traced to at least one passing test.
- **SC-004**: Every configuration in which discovery and bundle would disagree (identifier
  missing, unmatched, ambiguous; served endpoint absent from its bundle) is rejected before the
  server starts, with zero such mismatches reachable at run time from configuration data.
- **SC-005**: A repeated request with an unchanged `ETag` returns "not modified" with no body in
  every case, and the bundle content is identical across restarts when the data is unchanged.
- **SC-006**: A bundle of 1,000 brands and 1,000 endpoints is returned in under 1 second for 95%
  of requests, and a "not modified" answer in under 100 ms, without rebuilding the bundle per
  request.
- **SC-007**: An invalid change, whether submitted through the admin API or made in an
  integrator-provided store, never reaches readers: the last valid
  bundle stays published in 100% of the failure tests.

## Assumptions

- Scope is SMART App Launch v2.2.0 brands.html and its User Access Brand, User Access Endpoint
  and User Access Brands Bundle profiles. These profiles are based on FHIR R4, so the bundle is
  published in R4 form whatever FHIR version each endpoint serves; an endpoint's own version is
  carried in its FHIR-version marker (for example `4.0.1` for R4, `5.0.0` for R5).
- Where the IG is ambiguous, the stricter reading is used and documented (Principle I):
  `Bundle.meta.lastUpdated` is populated (the profile requires it though the page only
  recommends entry-level dates); a served endpoint must appear in the bundle it links to;
  categories use the value set's codes, not the page's informal labels (clinical → healthcare
  provider, network → health information network, aggregator → health data aggregator); the
  identifier system is `urn:ietf:rfc:3986` (the page's text has a stray space).
- Logos are referenced by URL; fracm does not store or serve logo images.
- Default `Cache-Control` maximum age matches the discovery document's default; default refresh
  interval for an integrator-provided store is 5 minutes.
- The existing manual discovery fields from feature 002 keep working unchanged for external
  bundles; fracm-served bundles fill them in automatically.
- The default brand store uses the same database layer as the other fracm stores (memory for
  tests, PostgreSQL for production), with a new migration; an integrator-provided store may use
  any storage. Admin API access control reuses the existing admin endpoints' protection.
- Settings validation, discovery and the documentation build reuse features 002 and 007.

## Out of Scope

- An administration user interface for editing brands (the admin API is in scope).
- Consuming, aggregating, merging or de-duplicating other publishers' bundles (the app side).
- Checking externally published bundles referenced from discovery.
- Hosting, resizing or license-checking logo images.
- Signing bundles, national or vendor-consolidated directories, and FHIR search over brands or
  endpoints (the IG defines a static bundle only).
