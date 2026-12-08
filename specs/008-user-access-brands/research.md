# Research: User-Access Brands (008)

Source of truth: SMART App Launch v2.2.0 (STU 2.2), "User-access Brands and Endpoints",
https://hl7.org/fhir/smart-app-launch/STU2.2/brands.html, with the profiles User Access Brand,
User Access Endpoint and User Access Brands Bundle, the ValueSet `user-access-category`, and
the example bundles `Bundle-example1.json` and `Bundle-example2.json` (all read 2026-12-04).
There are no open NEEDS CLARIFICATION items.

## R1. Where the code lives

- **Decision**: a new subpackage `fracm.brands`, which the constitution already names
  (Principle II). It has three layers:
  - Pure domain modules (`model`, `rules`, `render`) with no FastAPI or SQLAlchemy imports.
  - Store, service and publisher modules (`store`, `memory`, `service`, `publisher`, `events`).
  - HTTP modules (`router` for the public bundle; `fracm.admin.brands` for the admin routes).

  The PostgreSQL store lives in `fracm.db.repositories.brands`.
- **Rationale**: it follows the layering of `fracm.appstate` and `fracm.resource_servers`, and
  the architecture test can enforce it.
- **Alternatives**: extending `fracm.discovery`. Rejected because discovery is a static
  document, while brands need storage, admin routes and a background refresh.

## R2. Building the FHIR JSON: standard library, not `fhir.resources` at run time

- **Decision**: `render.py` builds the Bundle as plain `dict`s in a fixed key order and
  serialises it with `json.dumps(..., separators=(",", ":"), ensure_ascii=False)`. Tests check
  every rendered bundle in three ways:
  1. It parses with `fhir.resources.R4B` `Bundle`, `Organization` and `Endpoint`. This is a
     dev dependency, and the R4B structures of these three resources match R4.
  2. It passes the profile invariants as stated in the profiles.
  3. It matches the IG's example 2 once that data is entered into fracm.
- **Rationale**:
  - `fhir.resources` is not a runtime dependency today, and App State made the same choice.
  - Deterministic bytes are needed for a stable ETag across restarts (FR-006).
  - The extension shapes (complex extensions, `_value` data-absent reasons) are simpler to emit
    directly than through the models.
- **Alternatives**: building through `fhir.resources` models. Rejected because it would add a
  runtime dependency, reorder output and slow imports. Recorded in Complexity Tracking.

## R3. Exact wire shapes (from the IG examples)

- **Bundle**:
  - `resourceType: "Bundle"` and `type: "collection"`.
  - `timestamp`: the bundle's content-change time (R7).
  - `meta.lastUpdated`: the same instant. This is the stricter reading: the profile makes it
    1..1 and must-support, although the examples omit it.
  - Each entry's `resource.meta.lastUpdated` is that resource's own `updated_at`.
- **fullUrl and references**: the examples use absolute `fullUrl`s
  (`https://ehr.example.com/Organization/examplehealth`) and relative references
  (`Endpoint/examplehealth-r4`, `Organization/examplehealth`).
  - fracm uses `fullUrl = {resource_base}/{Type}/{id}`, where `resource_base` is the bundle
    URL without its `.json` suffix, for example
    `https://ehr.example.org/brands/good-health/Endpoint/gh-r4`. A bundle may override
    `resource_base`, for example to use its FHIR server's origin as the examples do.
  - References are relative (`Endpoint/{id}`, `Organization/{id}`), each with a `display`.
  - Ids are unique per type within a bundle, so bdl-7 holds; ids never contain `/_history/`,
    so bdl-8 holds.
- **Brand extension**: `http://hl7.org/fhir/StructureDefinition/organization-brand`. Its
  sub-extensions use short `url`s, as FHIR complex extensions do and as both the examples and
  uab-1's FHIRPath confirm:
  - `brandLogo` (valueUrl)
  - `brandLogoLicense` (valueUrl)
  - `brandBundle` (valueUrl, repeating)
- **Portal extension**: `http://hl7.org/fhir/StructureDefinition/organization-portal`, one per
  portal, with these sub-extensions:
  - `portalName` (valueString)
  - `portalDescription` (valueMarkdown)
  - `portalUrl` (valueUrl)
  - `portalLogo` (valueUrl)
  - `portalLogoLicense` (valueUrl)
  - `portalEndpoint` (valueReference, repeating)

  This resolves the spec checklist's open note.
- **Endpoint**:
  - `status`.
  - `connectionType`: `{system: http://terminology.hl7.org/CodeSystem/endpoint-connection-type,
    code: hl7-fhir-rest}`.
  - `payloadType`: `[{coding: [{system: http://terminology.hl7.org/CodeSystem/endpoint-payload-type,
    code: none}]}]`.
  - `address`.
  - Optional `name`.
  - One `contact` of `{system: url, value: <https>}` per configuration URL.
  - One `extension` of `{url: http://hl7.org/fhir/StructureDefinition/endpoint-fhir-version,
    valueCode}` per FHIR version.
- **Categories**: `Organization.type[].coding[]` with
  `system: http://terminology.hl7.org/CodeSystem/organization-type`, a code from the value set
  (`prov`, `ins`, `laboratory`, `imaging`, `pharmacy`, `health-information-network`,
  `health-data-aggregator`) and the value set's display text.
- **Brand status**: `Organization.active` (true/false).
- **Data-absent reasons**: written on a primitive's `_value` (or `_valueString`/`_valueUrl`
  inside an extension) as `{"extension": [{"url":
  "http://hl7.org/fhir/StructureDefinition/data-absent-reason", "valueCode": "asked-declined"}]}`.
  They are allowed only on the elements the IG names: brand website, portal name and portal
  URL (FR-030).

## R4. FHIR version codes

- **Decision**:
  - A served endpoint publishes the code of its configured release: R4 → `4.0.1`,
    R5 → `5.0.0` (FR-018).
  - External peer endpoints accept any FHIR-version code matching `^\d+\.\d+\.\d+$`. The IG's
    example 2 itself publishes `1.0.2` for a DSTU2 peer.
- **Alternatives**: a closed list of codes. Rejected: it would go stale, and the value set
  binding is to all FHIR versions.

## R5. Storage: one revisioned snapshot, atomic multi-change commits

- **Decision**: a `BrandStore` Protocol with three methods:
  - `revision()`: cheap; used to detect changes.
  - `load()`: the full snapshot of bundles, brands, endpoints and discovery links, plus its
    revision.
  - `commit(changes, expected_revision=...)`: applies a list of changes atomically, bumps the
    revision and the per-bundle `changed_at`, and raises `BrandStoreConflict` on a revision
    mismatch.

  Every store, including an integrator's, MUST return a new `revision()` after any change to
  its data, including changes made directly in its storage, and MUST set `changed_at` on each
  bundle a change touches. Without this, the publisher never sees a direct change (FR-029) and
  `Bundle.timestamp` does not move (FR-003).

  fracm ships `InMemoryBrandStore` and `SqlBrandStore`. The SQL store keeps each brand and
  endpoint as a JSONB document beside indexed keys (bundle id, id, status, version, timestamps)
  and serialises commits through a single revision row taken `FOR UPDATE`. Migration:
  `0008_user_access_brands`.
- **Rationale**:
  - FR-028 needs admin changes validated "against the bundle as it would be after the change",
    and cross-entity rules (identifier uniqueness, discovery links, partOf) span several rows.
  - Validating an in-memory snapshot and committing with compare-and-set on one revision makes
    that race-free.
  - Brand data is small (SC-006: thousands of rows), so loading it whole is cheap.
- **Alternatives**:
  - Normalised tables per portal, address and identifier. Rejected: many joins for data that is
    only ever read whole and validated whole.
  - Per-row optimistic concurrency only. Rejected: two concurrent admin writes could each pass
    validation and together break a cross-entity rule.

## R6. Publication: a pre-rendered, swap-on-success snapshot

- **Decision**: `BrandPublisher.refresh()` works in steps:
  1. Read `revision()`. If it is unchanged, stop.
  2. Otherwise `load()`, validate (R8), render every bundle and compute the discovery links.
  3. Swap in a new immutable `PublishedSnapshot` with a new generation. Each bundle in it holds
     its JSON bytes, gzip bytes, weak ETag and timestamp.

  If validation fails, the old snapshot stays and a `BrandPublicationFailed` event is emitted
  and logged at WARNING. The event carries the issue codes and paths only, never values
  (FR-028, SC-007).

  Refresh triggers:
  - The admin service calls `refresh()` after each commit (FR-029).
  - Before serving a bundle or a discovery document, the publisher calls `maybe_refresh()`. When
    more than `brands.revision_check_interval` (default 1 s) has passed since the last check, it
    runs `refresh()`, whose first step is the cheap `revision()` call. Concurrent checks share one
    call (single flight). Every worker process therefore reflects an admin change within about
    1 s (FR-029).
  - `SmartServer.lifespan` runs `refresh_forever()` every `brands.refresh_interval`
    (default 300 s) as a fallback, for example for processes that serve no requests.
  - At startup, after seeding, the first `refresh()` runs. If it fails, the server still starts:
    bundle URLs answer 503, discovery omits the brand fields, and `BrandPublicationFailed` is
    emitted and logged at ERROR. Brand data must not take sign-in and tokens down. Seed
    validation errors still stop startup, because they are configuration errors (FR-028).
- **Rationale**:
  - Serving pre-rendered bytes makes a request an ETag comparison plus a write (SC-006).
  - The swap makes an invalid change unreachable (SC-007).
  - Without a valid snapshot, nothing about brands is advertised, so apps never see fields
    the server cannot back.
- **Alternatives**: rendering per request. Rejected for cost and because it lets invalid data
  through.

## R7. Timestamp and ETag stability

- **Decision**:
  - `Bundle.timestamp` is the bundle's stored `changed_at`. The store bumps it in the same
    commit as any change touching the bundle, including deletes and status changes.
  - The ETag is `W/"<first 22 chars of base64url(sha256(body))>"`, a hash of the rendered bytes.

  Both depend only on stored data and settings, so they are identical across restarts (FR-006,
  SC-005).

  Known differences between the ETag and the timestamp are recorded in
  `docs/conformance/deviations.md`:
  - **Settings changes**: changing these moves the content and the ETag but not `changed_at`:
    - `brands.published_statuses`;
    - a served endpoint's `base_url` or FHIR version (FR-018 takes these from settings);
    - `brands.base_url` or a bundle's `resource_base`, which change `fullUrl`s.

    The operator can bump `changed_at` with a no-op admin save of the bundle record.
  - **Changes to unpublished data**: editing a brand or endpoint whose status is not published
    bumps `changed_at`, so the timestamp and ETag move although the published entries are
    unchanged. This errs on the side of reporting a change, so apps re-download rather than
    miss one. Tracking the published view's change time in the store would tie stores to
    settings, and integrator stores could not do it.
  - "Content" in FR-006 therefore means the bundle's stored data, published or not.
- **Alternatives**: `timestamp = now` at render time. Rejected because it changes on every
  restart.

## R8. Validation rules and severities

- **Decision**: `rules.validate(data, served_endpoints, settings) -> list[BrandIssue]` is a
  pure function. Each issue has a `severity` (error or warning), a stable `code`, a JSON-pointer
  `path` and a message. Errors block seeding, admin commits and publication; warnings are
  logged and returned by the admin preview. The full rule list is in data-model.md §3. Notable
  choices:
  - **`Organization.endpoint` is derived**: the union of the brand's portal endpoints and its
    extra endpoints. uab-1 therefore holds by construction. Data that names an unknown endpoint
    is still an error.
  - **Address combinations**: the IG lists US-style combinations (state; city + state; …; zip
    alone). They are a warning, not an error, because fracm serves non-US deployments. The
    `home` use stays an error (org-2/org-3), and so does a country that is not 2 letters.
  - **Recommended identifier form** (`urn:ietf:rfc:3986`, https origin without `www.` and
    without a path): its absence is a warning (FR-010).
  - **Links without a system**: a warning (FR-023).
  - **Unlinked served endpoints**: a served endpoint that appears in a bundle without a
    discovery link is a warning. Discovery then advertises nothing for it.
- **Rationale**: Principle I takes the stricter reading on SHALLs, while SHOULDs become
  warnings unless the spec makes them MUST.

## R9. Discovery integration

- **Decision**: `discovery_router(settings, *, brands: BrandPublisher | None = None)`.
  - The document per endpoint is still pre-serialised, but its cache key becomes the publisher
    generation. A request whose cached generation is stale rebuilds once.
  - `build_smart_configuration(settings, endpoint, *, brand_link=None)` takes the link.
  - When a link exists, `user_access_brand_bundle` is the bundle's absolute URL and
    `user_access_brand_identifier` is the link's identifier (FR-022).
  - Without a link, the existing static settings fields apply (FR-026, external bundles).
  - An endpoint may not have both. Seeding fails with a configuration error, and an admin
    request fails with 422 `external-bundle-configured`.
- **Rationale**: discovery stays cheap and deterministic, and it never disagrees with the
  snapshot it was built from, because both come from one `PublishedSnapshot`.

## R10. Serving the bundle

- **Decision**: `brand_bundle_router(publisher)` serves `GET`/`HEAD`/`OPTIONS` on
  `{path}/{slug}.json`. The `path` is the path of `brands.base_url` (default
  `https://<as-origin>/brands`; clarification Q3).
  - Responses:
    - `Content-Type: application/fhir+json`.
    - `Access-Control-Allow-Origin: *` and `Access-Control-Expose-Headers: ETag`, with a
      preflight allowing GET and HEAD.
    - `Cache-Control: public, max-age=<brands.max_age or discovery_max_age>`.
    - A weak `ETag` and `Vary: Accept-Encoding`.
  - `If-None-Match` (weak comparison) returns 304.
  - `Accept-Encoding: gzip` returns the pre-compressed body with `Content-Encoding: gzip`
    (FR-007).
  - Credentials are ignored, and the response never sets `Access-Control-Allow-Credentials`.
  - An unknown slug returns a 404 OperationOutcome. Other methods return 405.
  - A bundle with an explicit `url` outside `base_url` is not served by this router. The
    integrator mounts `brand_bundle_route(publisher, bundle_id, path=...)` there (FR-001
    explicit choice). The settings and admin validation check that `url` is absolute https and
    unique.
- **Rationale**: it reuses the discovery router's CORS and ETag helpers (lifted to
  `fracm.web`). Pre-compression avoids per-request CPU.

## R11. Admin API

- **Decision**: `fracm.admin.brands.add_brand_routes(router, service)`, enabled with
  `admin_router(..., brands=BrandService)`. It inherits the admin router's required authorizer
  (FR-027a, US5 scenario 3). Resources: brand bundles, brands (portals nested), endpoints and
  discovery links, plus a read-only `preview`. Conventions follow the existing admin routes:
  - Problem details (RFC 9457).
  - `ETag` is the entity version, and updates and deletes require `If-Match`: 428 when it is
    missing, 412 when it is stale.
  - 422 `invalid-brand-data` with `issues[]` for rule errors.
  - 409 `concurrent-change` when the store revision moved (the client retries).

  See contracts/admin-api.md.
- **Representation**: a fracm JSON shape (snake_case, flat), not FHIR. FHIR output is
  available from `preview` and the public bundle.
- **Alternatives**: accepting FHIR Organization and Endpoint resources in the admin API.
  Rejected: round-tripping arbitrary FHIR would require keeping elements fracm does not
  publish, and the API would need a FHIR validator.

## R12. Seeding (clarification Q2)

- **Decision**: `brands.seed` in settings is validated with the rest of the settings
  (`ConfigurationError` listing every problem; FR-028).
  - At startup, `BrandService.seed_if_empty()` commits the seed only when `load()` returns no
    bundles.
  - Otherwise it compares the seed with the stored data, using a canonical-JSON comparison of
    the entities the seed names. If they differ, it logs one WARNING: "brand seed ignored:
    store already holds brand data". The log never includes values.
- **Alternatives**: overwrite or merge. Rejected in clarification Q2.

## R13. Events and observability

- **Decision**: `BrandEventListener` Protocol with these events:
  - `BrandPublished(generation, bundle_ids)`.
  - `BrandPublicationFailed(issues)`, with codes and paths only.
  - `BrandDataChanged(kind, bundle_id, entity_id, action, admin)`, emitted by the admin
    service.

  Listeners follow the App State and authorization-event pattern, with failures isolated and
  logged. This resolves the clarify session's one outstanding item.

## R14. Conformance traceability

- **Decision**: a new catalogue, `tests/conformance/brands.toml`, with statements
  `SMART-BRANDS-01…22`. It contains every SHALL, SHALL NOT and SHOULD on brands.html that
  applies to a publisher or FHIR server, plus the profile invariants (uab-1, org-1/2/3, bdl-7/8,
  partOf depth (via `access-provider-missing`), required Endpoint elements, category binding). It is linked by
  `tools/traceability.py` and generates `specs/008-user-access-brands/traceability.md` (SC-003).
  The IG example 2 is vendored as `tests/conformance/fixtures/brands/Bundle-example2.json`
  (HL7 IG content, CC0) and used as a golden comparison after normalising ids and logos.
