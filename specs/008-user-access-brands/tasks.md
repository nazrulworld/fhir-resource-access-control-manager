---

description: "Task list for 008-user-access-brands"
---

# Tasks: User-Access Brands

**Input**: Design documents from `specs/008-user-access-brands/`

**Prerequisites**:
- plan.md and spec.md (5 stories, 3 clarifications)
- research.md (R1–R14) and data-model.md
- contracts/python-api.md, contracts/http-behaviour.md and contracts/admin-api.md
- quickstart.md

**Tests**: required. Constitution III requires test-first work with 100% line and branch
coverage, and SC-003 requires traceability. In each story phase, write the tests first; they
MUST fail before the implementation exists.

**Organization**:

| Story | Topic | Priority |
|---|---|---|
| US1 | A provider publishes its brand bundle (MVP) | P1 |
| US2 | Discovery and bundle always agree | P1 |
| US3 | Apps can cache the bundle cheaply | P2 |
| US4 | Health systems with many brands and portals | P2 |
| US5 | Providers manage their brands; integrators can bring their own store | P3 |

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependency on unfinished tasks).
- **[Story]**: US1–US5. Paths are relative to the repository root.

## Conventions for every task

- Follow `contracts/` exactly. Every public object gets a Google-style docstring that cites the
  brands.html section or profile it implements. Brands are STU, so nothing is marked
  experimental.
- `fracm.brands.{model,codec,rules,render,errors,events,store,memory,publisher,service}` MUST NOT
  import fastapi, starlette or sqlalchemy. Only `router.py` imports FastAPI.
- Brand values (names, URLs, identifiers, addresses) never appear in logs, events or exception
  messages. Issues carry a `code` and `path` only. The admin 422 body may echo the paths.
- Every rule code in data-model.md §3 gets at least one negative test named
  `test_<code_with_underscores>`.
- Tie conformance tests to statements with `@pytest.mark.smart("SMART-BRANDS-NN")`.
- Shared fixtures live in `tests/support/brands.py` (T005).
- Times are UTC. Rendering uses `Z`, with fractional seconds only when they are non-zero.

---

## Phase 1: Setup

- [X] T001 Create the package skeleton:
  - `src/fracm/brands/__init__.py`, with the module docstring citing brands.html and an empty
    `__all__` to be filled as modules land.
  - `src/fracm/brands/errors.py`, with the errors from contracts/python-api.md "Errors":
    `BrandDataError(issues)`, `BrandValidationError(issues)`, `BrandNotFound(kind, id)`,
    `BrandAlreadyExists(kind, id)`, `BrandVersionConflict(kind, id)`,
    `BrandIfMatchRequired(kind, id)`, `BrandStoreConflict`,
    `BundleNotEmpty(bundle_id)` and `BrandPublicationError(issues)`. All subclass
    `fracm.errors.FracmError`. `str()` must never include brand values.

  Tests go in `tests/unit/brands/test_errors.py`.
- [X] T002 [P] Create `tests/conformance/brands.toml` with `feature = "008-user-access-brands"`
  and statements `SMART-BRANDS-01…22` (research R14). Each statement gets a level, a section
  `brands.html#…` (or the StructureDefinition page) and short text:
  - 01: Bundle `type` is `collection` (SHALL).
  - 02: `Bundle.timestamp` is the last content change (SHALL).
  - 03: At least one primary brand references each endpoint (SHALL).
  - 04: CORS for all GET (SHALL).
  - 05: Weak ETag on bundle responses (SHOULD).
  - 06: The publisher lets providers manage every must-support element (SHALL).
  - 07: Customer-supplied identifiers (SHALL).
  - 08: Data-absent reasons only `asked-declined` or `asked-unknown` (SHALL NOT other).
  - 09: `user_access_brand_identifier` populated when the bundle has more than one brand (SHALL).
  - 10: The identifier has a value (SHALL) and a system (SHOULD).
  - 11: The identifier matches exactly one Organization (SHALL).
  - 12: Discovery includes both brand fields (SHOULD).
  - 13: A bundle holds only the provider's affiliated brands and endpoints (SHOULD).
  - 14: "access provided by" depth ≤ 2 (SHALL NOT exceed).
  - 15: uab-1 (portal endpoints appear in `Organization.endpoint`).
  - 16: org-1, org-2, org-3.
  - 17: Required Endpoint elements (address, status, connectionType, payloadType, fhir-version,
    configuration contact).
  - 18: bdl-7 and bdl-8 (`fullUrl` unique and not versioned).
  - 19: Brand `name` 1..1 and `telecom` website 1..1.
  - 20: Categories bound to user-access-category (required).
  - 21: Entry `meta.lastUpdated` (SHOULD).
  - 22: Brand hierarchy supported (SHOULD).
- [X] T003 [P] Move the ETag and CORS helpers from `src/fracm/discovery/router.py` into a new
  module `src/fracm/web/http_cache.py`:
  - `etag_matches(header, etag)`, using weak comparison and accepting `*`.
  - `weak_etag(body: bytes) -> str`, returning `W/"<first 22 chars of base64url(sha256)>"`.
  - `CORS_PUBLIC_HEADERS`.

  The discovery router imports them, and behaviour must not change: the existing discovery tests
  stay green. Add `tests/unit/web/test_http_cache.py`.
- [X] T004 [P] Extend `tests/architecture/test_layering.py` to check that
  `fracm.brands.{model,codec,rules,render,errors,events,store,memory,publisher,service}` import
  no framework, and that `fracm.brands.router` is the only brands module importing FastAPI.
- [X] T005 [P] Create the test fixtures:
  - `tests/conformance/fixtures/brands/Bundle-example2.json`: copy the IG's
    `https://hl7.org/fhir/smart-app-launch/STU2.2/Bundle-example2.json` (CC0) unchanged, with
    a README line giving its source.
  - `tests/conformance/fixtures/brands/example2_seed.json`: the same data in the admin and seed
    representation (contracts/admin-api.md), with endpoint `examplehealth-r2` external
    (`fhir_versions ["1.0.2"]`) and `examplehealth-r4` served.
  - `tests/support/brands.py`, providing:
    - `brand_settings(**overrides)`: one endpoint `https://ehr.example.org/fhir/r4` (R4),
      `brands.base_url = "https://ehr.example.org/brands"`, and a `good_health_seed()` matching
      contracts/http-behaviour.md §1;
    - builders `a_brand(...)`, `an_endpoint(...)`, `a_bundle(...)` and `brand_data(...)`;
    - a fixed `FrozenClock`.

---

## Phase 2: Foundational (blocks every story)

- [X] T006 [P] Create `src/fracm/brands/model.py` per data-model.md §1 and
  contracts/python-api.md "Model". Use frozen, slotted dataclasses and StrEnums, with these
  constraints quoted in the docstrings and enforced by tests (not by `__post_init__`; the rules
  module reports them):
  - `BrandBundle.id`: "`^[a-z0-9][a-z0-9-]{0,63}$`, unique".
  - `BrandBundle.name`: "1–200 chars".
  - Brand and endpoint `id`: "FHIR id `^[A-Za-z0-9\-.]{1,64}$`, unique per bundle".
  - `Brand.name`: "1–500 chars".
  - `aliases`: "each non-empty, no duplicates".
  - `identifiers`: "`value` required, `system` optional (absolute URI); no duplicate pairs".
  - `website`: "https URL, or a data-absent reason".
  - `categories`: "value set codes, no duplicates".
  - `Portal.name`: "1–200 chars".
  - `Portal.description`: "markdown, ≤ 4000 chars".
  - `Portal.endpoints`: "≥ 1, endpoint ids in the same bundle, no duplicates".
  - `BrandEndpoint.address`: "required iff `served_base_url` is None; https; must not equal a
    served base URL".
  - `BrandEndpoint.fhir_versions`: "required (≥ 1) iff external; `^\d+\.\d+\.\d+$`".
  - `BrandEndpoint.name`: "≤ 500 chars".
  - `configuration_urls`: "≥ 1, https".
  - `Logo.url`: "https or `data:image/(svg+xml|png)`".
  - `DataAbsentReason`: exactly `asked-unknown` and `asked-declined`.
  - `BrandCategory`: the seven codes with `display` (data-model.md §1).
  - `EndpointStatus`: the six FHIR codes.
  - `Brand.endpoint_ids`: "the ordered union of every portal's endpoints and
    `extra_endpoints`, de-duplicated".

  Tests go in `tests/unit/brands/test_model.py`.
- [X] T007 [P] Create `src/fracm/brands/codec.py`: `to_json(entity)`, `bundle_from_json`,
  `brand_from_json`, `endpoint_from_json` and `link_from_json`, plus
  `seed_from_json(obj) -> BrandSeedData`, using the exact shapes in contracts/admin-api.md
  "Representations".
  - Unknown fields, wrong types, `{"absent": <other>}` and non-string list items raise
    `BrandDataError` with issues coded `json-invalid` and a JSON pointer path.
  - Optional fields default to null or empty.
  - Round trip: `from_json(to_json(x)) == x`.

  Tests go in `tests/unit/brands/test_codec.py`, including a property test with hypothesis over
  generated brands.
- [X] T008 [P] Create `src/fracm/brands/store.py` (the `BrandStore` Protocol and the
  `PutBundle…DeleteLink` change dataclasses, with `BrandChange` as their union) and
  `src/fracm/brands/memory.py` (`InMemoryBrandStore`: a deep-immutable snapshot replaced under
  one `anyio.Lock`), per contracts/python-api.md "Store" and research R5. Write
  `tests/contract/test_brand_store.py` first, parametrised over the stores. Cover:
  - An empty `load()` has revision 0.
  - `commit` applies all changes or none. A failing change in the middle leaves the store
    unchanged.
  - Versions start at 1 and grow by 1 per change. `created_at` and `updated_at` are set from
    `now`.
  - `changed_at` is set on every bundle a change touches (brand, endpoint, bundle record, or a
    link naming it) and not on the others.
  - Each error is raised in its case: `BrandStoreConflict` (stale `expected_revision`),
    `BrandVersionConflict`, `BrandNotFound`, `BrandAlreadyExists` (create of an existing id)
    and `BundleNotEmpty`.
  - `load()` returns tuples sorted by key.
  - Concurrency: 20 commits at the same revision run together, and exactly one succeeds.
- [X] T009 Add the database layer for brands (depends on T008):
  - Tables in `src/fracm/db/tables.py` per data-model.md §6: `fracm_brand_state`,
    `fracm_brand_bundle`, `fracm_brand`, `fracm_brand_endpoint` and `fracm_brand_link`.
    Foreign keys are `ON DELETE RESTRICT`, `url` is unique, and `document` is JSONB.
  - Migration `src/fracm/db/migrations/versions/0008_user_access_brands.py`
    (`down_revision = "0007"`). It inserts the `fracm_brand_state` row `(1, 0, now())`, and its
    downgrade drops everything.
  - `SqlBrandStore(engine)` in `src/fracm/db/repositories/brands.py`: `commit` runs in one
    transaction that first does `SELECT … FROM fracm_brand_state WHERE id = 1 FOR UPDATE`.
    Documents are encoded with `codec`.

  Extend T008's contract tests to PostgreSQL (`tests/support/postgres.py`). The Alembic models
  and migrations check stays clean.
- [X] T010 [P] Create `src/fracm/brands/events.py` with `BrandPublished`,
  `BrandPublicationFailed`, `BrandDataChanged`, the `BrandEvent` union, the
  `BrandEventListener` Protocol and `dispatch(listeners, event)`. Listener errors are logged
  and isolated, like `fracm.appstate.events`. Tests go in `tests/unit/brands/test_events.py`,
  including a check that no event's `repr` contains a brand value.
- [X] T011 [P] Add `BrandSettings` and `BrandSeed` to `src/fracm/config/settings.py` per
  data-model.md §5, and export them from `src/fracm/config/__init__.py`. Fields:
  - `enabled: bool = False`
  - `base_url: str | None = None`: "required when enabled; absolute https; its path is the
    router prefix"
  - `max_age: int | None = None`: "≥ 0; None → `discovery_max_age`"
  - `refresh_interval: timedelta = 300 s`: "≥ 10 s; background fallback"
  - `revision_check_interval: timedelta = 1 s`: "0–60 s; 0 = check on every request"
  - `published_statuses: frozenset[str] = {"active"}`: "must include `active`; others from the
    brand and endpoint status sets"
  - `seed: BrandSeed | None = None`: parsed with `codec.seed_from_json`

  Add `AuthorizationServerSettings.brands: BrandSettings = BrandSettings()`, and add
  `brands.base_url` to `_url_problems`. Seed rule validation is wired in T020. Tests go in
  `tests/unit/config/test_brand_settings.py`, covering every bound, the base URL being required
  when enabled, and loopback http allowed only with `allow_http_loopback`.
- [X] T012 Create `src/fracm/brands/rules.py`, the framework of the validator:
  - `Severity` and `BrandIssue`.
  - `ServedEndpoint` (contracts/python-api.md).
  - `published_view(data, published_statuses)`. It drops brands and endpoints whose status is
    not published, removes references to dropped endpoints from portals and `extra_endpoints`,
    and drops portals left empty, recording a `portal-without-endpoints` warning (FR-021).
  - `bundle_url(bundle, base_url)`.
  - `validate(...)`, which runs the rule groups in a fixed order and returns the issues sorted
    by (path, code).

  The first rule group, structural, has these codes: `id-invalid`, `url-invalid` (https;
  loopback http only with `allow_http_loopback`; logos also `data:image/svg+xml` and
  `data:image/png`), `bundle-url-duplicate`, `reference-unknown` and `portal-no-endpoints`.
  Paths are JSON pointers into the seed and admin representation, for example
  `/bundles/good-health/brands/gh/portals/0/endpoints/1`.

  Write `tests/unit/brands/test_rules.py` first, with one negative test per code here and one
  for `published_view`.

**Checkpoint**: the model, codec, both stores (memory and PostgreSQL), events, settings fields
and the rule framework are green.

---

## Phase 3: User Story 1 - A provider publishes its brand bundle (Priority: P1) 🎯 MVP

**Goal**: a seeded brand, portal and served endpoint are published as a valid, public,
CORS-enabled Brand Bundle.

**Independent Test**: start `smart_server` with `brand_settings()` and `InMemoryBrandStore`,
then GET `/brands/good-health.json` without credentials. The body equals
contracts/http-behaviour.md §1 and passes the profile checks.

### Tests for User Story 1 (write first, must fail)

- [X] T013 [P] [US1] Write `tests/unit/brands/test_render.py` for `render_bundle` and
  `serialise`:
  - The exact JSON of contracts/http-behaviour.md §1, compared byte-for-byte after `serialise`.
  - Key order follows FHIR element order.
  - Entries are brands then endpoints, each sorted by id.
  - `fullUrl = {resource_base or bundle URL without .json}/{Type}/{id}`.
  - References are relative, with a `display` of the portal name, then the endpoint name, then
    the brand name.
  - The fixed `connectionType` and `payloadType`.
  - A served R4 endpoint gets `valueCode "4.0.1"` and R5 gets `"5.0.0"`.
  - The data-absent `_value` shape on the website, portal name and portal URL.
  - Logo and license sub-extensions.
  - `related_bundles` rendered as `organization-brand` › `brandBundle` sub-extensions.
  - `Bundle.meta.lastUpdated == timestamp == bundle.changed_at`.
  - Times use `Z`.
- [X] T014 [P] [US1] Write `tests/conformance/test_brands_conformance.py::test_profile_*`.
  - Each rendered fixture bundle (good health, example 2, data-absent variants) must:
    - parse with `fhir.resources.R4B` `Bundle`, `Organization` and `Endpoint`;
    - satisfy hand-written invariant checks for uab-1, org-1/2/3, bdl-7/8, the required
      Endpoint elements, name and telecom cardinality, and the category binding.
  - Mark the tests `SMART-BRANDS-01, 02, 15, 16, 17, 18, 19, 20, 21`.
  - Skip if `fhir.resources` is missing, as `tests/unit/fhir/test_resource_types_drift.py` does.
- [X] T015 [P] [US1] Write `tests/unit/brands/test_router.py`, an httpx app around
  `brand_bundle_router`:
  - GET returns 200 with `application/fhir+json`, `Access-Control-Allow-Origin: *` and
    `Access-Control-Expose-Headers: ETag`, and never `Allow-Credentials`.
  - The preflight returns 204 with the headers in contracts/http-behaviour.md §1.
  - An `Authorization` header or cookie gives the same response.
  - An unknown id returns a 404 OperationOutcome with fixed text.
  - POST, PUT and DELETE return 405.
  - Before the first publication the answer is 503.
  - Mark `SMART-BRANDS-04`.
- [X] T016 [P] [US1] Write `tests/unit/brands/test_publisher.py::test_first_publication_*`:
  - `refresh()` publishes generation 1.
  - It returns False when the revision is unchanged.
  - `snapshot` before the first publication raises `BrandPublicationError`.
  - Invalid data on the first refresh returns False and leaves no snapshot; `snapshot` still
    raises `BrandPublicationError`.
  - `BrandPublished` is emitted.

### Implementation for User Story 1

- [X] T017 [US1] In `src/fracm/brands/rules.py`, add the brand and endpoint profile rules from
  data-model.md §3: `name-missing`, `website-missing`, `category-unknown`,
  `identifier-duplicate` (FR-016), `identifier-not-recommended` (W), `address-country` (W), `address-combination` (W), `absent-reason-invalid`,
  `endpoint-served-unknown`, `endpoint-served-as-external`, `endpoint-served-overrides`, `endpoint-version-invalid`,
  `endpoint-config-url-missing` and `endpoint-unreferenced` (FR-020). Add one negative test per
  code to `tests/unit/brands/test_rules.py` and mark `SMART-BRANDS-03, 07, 08`.
- [X] T018 [US1] Implement `src/fracm/brands/render.py` (research R2, R3; contracts):
  `FHIR_VERSION_CODES`, `render_bundle(data, bundle_id, *, served, base_url)` working on the
  published view, and `serialise(resource)`, which returns
  `json.dumps(..., separators=(",", ":"), ensure_ascii=False).encode()`. T013 and T014 must pass.
- [X] T019 [US1] Implement `src/fracm/brands/publisher.py` (research R6, R7):
  - `PublishedBundle` and `PublishedSnapshot`.
  - `BrandPublisher.refresh()`: revision check, then `load`, `validate`, render each bundle,
    `gzip.compress(body, mtime=0)` (deterministic), `weak_etag(body)` and the timestamp.
  - An atomic swap with `generation + 1` and `BrandPublished`.
  - On errors: keep the old snapshot, emit `BrandPublicationFailed` (codes and paths only),
    log a WARNING and return False. With no previous snapshot, log at ERROR and leave the publisher without a snapshot.

  Add `maybe_refresh()`: it calls `refresh()` only when more than
  `brands.revision_check_interval` has passed since the last check, and concurrent callers share
  one call (single flight under an `anyio.Lock`). `snapshot.links` stays empty until T026. T016
  must pass.
- [X] T020 [US1] In `src/fracm/config/settings.py`, validate `brands.seed` while the settings
  are built: convert the seed to `BrandData` (revision 0, `changed_at` = epoch) and run
  `rules.validate` with `ServedEndpoint`s from `endpoints`. Report every error as a
  `ConfigurationError` entry `brands.seed <path>: <code>` (FR-028). Tests go in
  `tests/unit/config/test_brand_settings.py`.
- [X] T021 [US1] Implement `src/fracm/brands/router.py`:
  - `brand_bundle_router(publisher)`: GET and OPTIONS on `{path of base_url}/{bundle_id}.json`,
    calling `await publisher.maybe_refresh()` and then serving `snapshot.bundles[bundle_id]` (the
    URL path must match that bundle's resolved URL),
    the CORS headers, 404 and 503 OperationOutcomes, and the preflight.
  - Add the US1 parts of `BrandService` in `src/fracm/brands/service.py`: the constructor and
    `seed_if_empty(seed)`, which commits the seed in one commit only when `load().bundles` is
    empty and returns True if it did.
  - Wire `src/fracm/server.py`:
    - `smart_server(..., brand_store=None, brand_events=())`. If `brands.enabled` and there is
      no store, raise `ConfigurationError("brands.enabled requires brand_store (for example
      SqlBrandStore)")`.
    - Set `SmartServer.brands` and `brand_publisher`, and append `brand_bundle_router`.
    - `startup()` runs `seed_if_empty`, then `await publisher.refresh()`. A failed publication
      does not stop startup: bundles answer 503 and discovery omits the brand fields. Test both
      in `tests/e2e/test_brands.py::test_invalid_store_at_startup`.

  Export the US1 names from `src/fracm/brands/__init__.py`. T015 must pass.
- [X] T022 [US1] Write `tests/e2e/test_brands.py::test_publish_one_brand`: `smart_server` with
  `brand_settings()`, a lifespan startup, then a GET of the bundle without credentials. Check
  that the body equals the expected JSON and that the Endpoint address and version come from
  the endpoint settings (FR-018). Mark `SMART-BRANDS-06` (partly; completed in US5).

**Checkpoint**: US1 is shippable on its own; discovery is unchanged so far.

---

## Phase 4: User Story 2 - Discovery and bundle always agree (Priority: P1)

**Goal**: discovery advertises the published bundle URL and primary identifier, and
configurations where they would disagree are refused.

**Independent Test**: seed two brands with a link, then read the endpoint's
`.well-known/smart-configuration`. Then build settings whose link identifier matches nothing
(and one that matches two brands), and check each fails with the named rule.

### Tests for User Story 2 (write first, must fail)

- [X] T023 [P] [US2] In `tests/unit/brands/test_rules.py`, add one negative test each for
  `link-endpoint-unknown`, `link-external-conflict`, `link-bundle-unknown`,
  `link-identifier-required`, `link-identifier-unmatched` (zero matches and two matches),
  `link-identifier-no-system` (W), `link-endpoint-absent` and `served-endpoint-unlinked` (W).
  Mark `SMART-BRANDS-09, 10, 11`.
- [X] T024 [P] [US2] Write `tests/unit/discovery/test_brand_links.py`:
  - `build_smart_configuration(..., brand_link=(url, Identifier))` emits both fields as in
    contracts/http-behaviour.md §2.
  - With no link, the static settings fields are emitted unchanged (FR-026).
  - An identifier without a system emits only `value`.
  - `discovery_router(settings, brands=publisher)` serves fields that follow the publisher
    generation: after an admin-style commit plus `refresh()`, the document and its ETag change,
    and the document is rebuilt once per generation, not per request (count builds with a spy).

  Mark `SMART-BRANDS-12, 13`.

### Implementation for User Story 2

- [X] T025 [US2] In `src/fracm/brands/rules.py`, add the link rule group (data-model.md §3).
  Matching uses the published view, the (system, value) pair, and a value-only match when the
  link has no system. In settings, also refuse a seed link for an endpoint that has static
  `user_access_brand_bundle` or `user_access_brand_identifier` (`link-external-conflict`). T023
  must pass.
- [X] T026 [US2] In `src/fracm/brands/publisher.py`, compute
  `snapshot.links: {fhir_base_url: (bundle URL, identifier)}` from the published links, and
  keep the warnings in `snapshot.warnings`. Extend `tests/unit/brands/test_publisher.py`.
- [X] T027 [US2] Update `src/fracm/discovery/document.py` (adding the `brand_link` keyword) and
  `src/fracm/discovery/router.py` (adding the `brands` keyword: each request first awaits
  `publisher.maybe_refresh()`, and the per-endpoint cache is keyed by
  `publisher.snapshot.generation`). In `src/fracm/server.py`, pass the publisher to
  `discovery_router` when brands are enabled. T024 must pass, and the existing discovery and
  schema tests stay green.
- [X] T028 [US2] Extend `tests/e2e/test_brands.py`:
  - `test_discovery_matches_bundle`: the endpoint's discovery identifier matches exactly one
    Organization in the fetched bundle.
  - `test_inconsistent_seed_refused`: `ConfigurationError` lists `link-identifier-unmatched`
    and `link-identifier-required`.
  - `test_two_providers_two_bundles`: two served endpoints, each linked to its own bundle. Each
    discovery document points to its own bundle, and each bundle holds only its provider's
    brands and endpoints. Mark `SMART-BRANDS-13`.


**Checkpoint**: US1 and US2 together deliver the IG's SHALL requirements for publishers and
servers.

---

## Phase 5: User Story 3 - Apps can cache the bundle cheaply (Priority: P2)

**Goal**: weak ETags, 304 responses, HEAD, gzip and stable bytes across restarts.

**Independent Test**: GET, then GET with `If-None-Match` (expect 304), GET with gzip, change a
brand (the ETag and timestamp change), restart on PostgreSQL (both unchanged).

### Tests for User Story 3 (write first, must fail)

- [X] T029 [P] [US3] Extend `tests/unit/brands/test_router.py`:
  - A weak `ETag` on 200 and 304.
  - `If-None-Match` matching (weak, a list, or `*`) returns 304 with no body and the same
    headers.
  - `Cache-Control: public, max-age=<brands.max_age>`, falling back to `discovery_max_age`.
  - `Vary: Accept-Encoding`.
  - `Accept-Encoding: gzip` returns `Content-Encoding: gzip`, and the body decompresses to the
    plain bytes.
  - HEAD returns the same headers with no body.

  Mark `SMART-BRANDS-05`.
- [X] T030 [P] [US3] Write `tests/e2e/test_brands.py::test_stable_across_restart` on PostgreSQL
  (testcontainers):
  - Two `smart_server` instances on the same database give identical body, ETag and timestamp.
  - A brand update changes all three.
  - Deleting a brand bumps `changed_at`.
  - An unrelated bundle's ETag stays the same.

### Implementation for User Story 3

- [X] T031 [US3] In `src/fracm/brands/router.py`, add HEAD, the 304 path via
  `fracm.web.http_cache.etag_matches`, `Cache-Control`, `Vary` and gzip selection. Parse
  `Accept-Encoding` with q-values and treat `gzip;q=0` as not accepted. T029 and T030 must pass.
- [X] T032 [P] [US3] Write `tests/benchmarks/test_brands_perf.py` (`benchmark` marker): a store
  with 1,000 brands and 1,000 endpoints in one bundle. Measure p95 of a full GET (< 1 s), p95 of
  a 304 (< 100 ms) and one `refresh()` (< 2 s), as in SC-006 and the plan's Performance Goals. Measure with
  `revision_check_interval` at its default, so the per-request check is included.
  Print the numbers.

---

## Phase 6: User Story 4 - Health systems with many brands and portals (Priority: P2)

**Goal**: parent and affiliate hierarchies, several portals and endpoints, several FHIR
versions, categories and status filtering.

**Independent Test**: load `example2_seed.json` and get output equal to the IG's
`Bundle-example2.json` after normalisation. Breaking the hierarchy rules fails with the named
codes.

### Tests for User Story 4 (write first, must fail)

- [X] T033 [P] [US4] In `tests/unit/brands/test_rules.py`, add tests for:
  - `partof-cycle`.
  - A three-level chain A → B → C where only C has portals: A fails with
    `access-provider-missing` (the profile's depth-two limit).
  - The same chain where brand X (with its own portal) names A as `part_of`: A still fails with
    `access-provider-missing`, because the parent-only exemption does not apply to a brand that
    has a `part_of`.
  - `access-provider-missing`, including the allowed case of a parent-only brand (no `part_of`
    of its own).
  - Status filtering: an `off` endpoint disappears from portals and `extra_endpoints`, and an
    emptied portal is dropped with the `portal-without-endpoints` warning.
  - `published_statuses={"active","inactive"}` keeps inactive brands with `active: false`.

  Mark `SMART-BRANDS-14, 22`.
- [X] T034 [P] [US4] Write `tests/conformance/test_brands_conformance.py::test_example2_golden`.
  - Render `example2_seed.json` with `resource_base = "https://ehr.example.com"`.
  - Compare it with `Bundle-example2.json` after these normalisations:
    - drop `display` texts and `meta`;
    - sort arrays where the IG has no order;
    - set `timestamp` to the fixture's value.

    Document each normalisation in the test docstring.
  - Expect equal `partOf` references, portal extensions, repeated `portalEndpoint`, both
    `endpoint-fhir-version` codes (`1.0.2` and `4.0.1`) and categories.

### Implementation for User Story 4

- [X] T035 [US4] In `src/fracm/brands/rules.py`, add the hierarchy rule group: `partof-cycle` and `access-provider-missing` (FR-014,
  FR-015), with the parent-only exemption limited to brands without a `part_of`
  (data-model.md §3). Complete the status filtering
  in `published_view` (FR-021). T033 must pass.
- [X] T036 [US4] In `src/fracm/brands/render.py`, add `partOf` (relative reference with
  `display`), several portals, `extra_endpoints` ordering, external endpoints with explicit
  `fhir_versions`, and several categories in stored order. T034 must pass.

---

## Phase 7: User Story 5 - Providers manage their brands; integrators can bring their own store (Priority: P3)

**Goal**: admin API CRUD with whole-snapshot validation, if-match concurrency and immediate
publication; refresh from integrator stores; the seed-once rule; explicit mounts and external
bundles.

**Independent Test**: run quickstart Scenarios 5 and 6.

### Tests for User Story 5 (write first, must fail)

- [X] T037 [P] [US5] Write `tests/http/test_admin_brands.py` against
  `admin_router(..., brands=service)` with the test authorizer. Cover every route in
  contracts/admin-api.md:
  - 201 and 200 with `ETag`.
  - 428 without `If-Match`, 412 on a stale version, and 428 on a `PUT` without `If-Match` to an existing id.
  - 409 `already-exists`.
  - 422 `invalid-brand-data` with `issues` (paths and codes, errors only).
  - 422 `bundle-not-empty` and `id-mismatch`.
  - 400 `invalid-json`, and unknown fields refused.
  - 401 and 403 from the authorizer.
  - 404 codes per entity.
  - `preview` returns the FHIR bundle and its warnings.
  - The public bundle reflects a write in the very next GET.
  - Deleting an endpoint used by a portal and a link returns 422 (`reference-unknown`,
    `link-endpoint-absent`) and the store is unchanged.
  - Setting a linked served endpoint to `off` returns 422 `link-endpoint-absent` (spec US5
    scenario 8); after the link is deleted the same change succeeds.
  - Setting the brand a link identifies to `inactive` returns 422 `link-identifier-unmatched`
    with the link's path (spec Edge Cases), and the store is unchanged.
  - A bundle with no links whose last brand becomes inactive is still served (200) and valid.

  Mark `SMART-BRANDS-06`.
- [X] T038 [P] [US5] Write `tests/unit/brands/test_service.py`:
  - Every write validates the post-change snapshot before `commit`.
  - `BrandStoreConflict` is retried up to 3 times (use a store double that conflicts N times),
    then 409 `concurrent-change`.
  - `publisher.refresh()` is called after a commit.
  - `BrandDataChanged` is emitted with `kind`, `action` and `admin`.
  - `seed_if_empty` on a non-empty store leaves it unchanged and logs exactly one WARNING
    "brand seed ignored: store already holds brand data" when the seed differs (canonical-JSON
    comparison), and none when it is equal. The log has no brand values. This covers
    clarification Q2.
- [X] T039 [P] [US5] Extend `tests/unit/brands/test_publisher.py`:
  - `test_invalid_store_change_keeps_last_snapshot`: a direct store mutation creates a duplicate
    identifier. `refresh()` returns False, the same ETag is served, and `BrandPublicationFailed`
    has codes only.
  - `refresh_forever` honours `refresh_interval` (anyio clock, or a patched `anyio.sleep`) and
    survives an exception in one iteration.
  - `test_custom_store_direct_change` (spec US5 scenario 4, FR-029): a minimal integrator store
    written in the test (not `InMemoryBrandStore`) that implements `BrandStore` on a plain dict.
    A direct edit that bumps its revision and the bundle's `changed_at` is published by the next
    `refresh()` with a new ETag and timestamp, without a restart. A direct edit that does not
    bump the revision is not published, which shows the Protocol obligation.

  Mark `SMART-BRANDS-06`.
- [X] T039a [P] [US5] Write `tests/unit/brands/test_publisher.py::test_two_publishers_one_store`
  (FR-029): two publishers share one store. An admin write through a `BrandService` on publisher A
  is served by A at once, and by publisher B once `revision_check_interval` has passed (frozen
  clock), but not before. Concurrent `maybe_refresh()` calls on B make one `revision()` call.

### Implementation for User Story 5

- [X] T040 [US5] Complete `src/fracm/brands/service.py` per contracts/python-api.md "Service":
  - list, get, put and delete for bundles, brands, endpoints and links;
  - `preview`;
  - write steps: load → apply in memory → `validate` (errors raise `BrandValidationError`) →
    `commit(expected_revision)` with 3 retries → `publisher.refresh(force=True)` →
    `BrandDataChanged`;
  - a `PUT` without `expected_version` on an existing id raises `BrandIfMatchRequired` (mapped to
    428).

  T038 must pass.
- [X] T041 [US5] Add the admin routes:
  - In `src/fracm/admin/schemas.py`: `BrandBundleIn/View`, `BrandIn/View`, `EndpointIn/View`
    and `LinkIn/View` as Pydantic models with `extra="forbid"`, mirroring the codec shapes.
    The body size limit is 256 KB, enforced by checking `Content-Length` and the body read.
  - In `src/fracm/admin/brands.py`: `add_brand_routes(router, service)` per
    contracts/admin-api.md, with error mapping through `fracm.admin._http`
    (`expected_version`, `Problem`) and `problem_response`.
  - In `src/fracm/admin/router.py`: `admin_router(..., brands: BrandService | None = None)`.

  T037 must pass.
- [X] T042 [US5] In `src/fracm/server.py`, make `SmartServer.lifespan` start
  `brand_publisher.refresh_forever()` alongside the key check when brands are enabled. Expose
  `SmartServer.brands` for `admin_router(brands=…)`. T039 must pass.
- [X] T043 [US5] Add `brand_bundle_route(publisher, bundle_id, *, path)` to
  `src/fracm/brands/router.py`. It behaves the same as the default route but at an explicit
  path; a bundle whose `url` lies outside `base_url` is served only this way. In
  `tests/unit/brands/test_router.py`, test a bundle mounted under a FHIR base path. In
  `tests/e2e/test_brands.py::test_external_bundle_unchanged`, check that an endpoint with static
  `user_access_brand_bundle` advertises it unchanged and fracm serves no bundle for it (FR-026).
- [X] T044 [US5] Write `tests/e2e/test_brands.py::test_admin_flow` (quickstart Scenario 5):
  - create a clinic brand with `part_of: gh`;
  - the next public GET includes it, with a new ETag and timestamp;
  - a stale `PUT` is refused;
  - an unauthenticated call returns 401;
  - a restart with a differing seed logs the warning and keeps the store.

**Checkpoint**: all five stories pass independently.

---

## Phase 8: Polish & Cross-Cutting

- [X] T045 [P] Docs:
  - `docs/guides/brands.md` (FR-033), with a runnable doctest that builds and renders one brand,
    one portal and one endpoint with `render_bundle`. It covers:
    - enabling the feature and choosing a store, including what an integrator store must do
      (a new `revision()` and `changed_at` on every change, direct edits included);
    - seeding and the seed-once rule;
    - the admin API;
    - hierarchy rules;
    - how discovery fields are derived, and external bundles;
    - caching and CORS;
    - mounting a bundle elsewhere;
    - security notes.
  - Add the guide to `docs/guides/index.md`.
  - In `docs/guides/discovery.md`, link brand fields to the guide.
  - In `docs/conformance/deviations.md`, record the stricter readings (research R3 and R8) and
    the timestamp and ETag differences (research R7).
  - Update `docs/reference/endpoints.md` and `docs/reference/protocols.md` (`BrandStore`,
    `BrandEventListener`).
  - The settings reference regenerates.

  `make -C docs html doctest` passes with warnings as errors.
- [X] T046 [P] Write the example `examples/brands_server.py`: a minimal server with brands
  enabled, `InMemoryBrandStore` and the good-health seed, plus `# docs:` markers for the guide.
  Add `tests/e2e/test_brands_example.py`, which imports the app, fetches the bundle and the
  discovery document, and checks they agree.
- [X] T047 [P] Update `README.md` with a "User-access brands" section (replacing the "planned"
  mention) and add a `CHANGELOG.md` *Added* entry for the brand bundle publishing, admin API,
  discovery integration and migration `0008`.
- [X] T048 Regenerate traceability with `uv run python tools/traceability.py`, writing
  `specs/008-user-access-brands/traceability.md`, then run `--check`: all of
  `SMART-BRANDS-01…22` must be linked (SC-003).
- [X] T049 Run every gate: `ruff check`, `ruff format --check`, `mypy`, `pyright`, `pytest`
  (100% coverage, PostgreSQL included), the Alembic check, the benchmark, traceability and the
  docs build. Then append "Implementation Notes" to this file (deviations, numbers).

---

## Dependencies & Execution Order

- Setup (T001–T005) → Foundational (T006–T012) → stories. T009 needs T008. T012 needs T006.
- **US1** (T013–T022) comes first and is the MVP. T017 → T018 → T019 → T021. T020 needs T017.
- **US2** (T023–T028) needs US1's publisher and rules. It touches discovery, which no other
  story does.
- **US3** (T029–T032) needs T021 only. It can run alongside US2.
- **US4** (T033–T036) needs T018 and T019. It can run alongside US2 and US3, but T035 edits
  `rules.py` after T025, so T025 must land first.
- **US5** (T037–T044) needs US1 and US2: admin writes validate link rules.
- Polish comes after the stories it touches: T045 and T046 after T044; T048 last but one; T049
  last.

## Parallel Opportunities

- Setup: T002, T003, T004 and T005 together after T001.
- Foundational: T006, T007, T008, T010 and T011 together. T009 after T008. T012 after T006.
- US1 tests T013–T016 together. US2 tests T023 and T024 together. US3 tests T029, T030 and T032
  together.
- After US1: US3 and US4 can run in parallel with US2. Mind the shared `rules.py` and
  `router.py` files, and merge in task order.
- US5 tests T037, T038 and T039 together.
- Polish T045, T046 and T047 together.

### Example: User Story 1

```text
T013 render tests ┐
T014 profile tests├─ in parallel → T017 rules → T018 render → T019 publisher → T020 seed check
T015 router tests │                                                          → T021 router/server → T022 e2e
T016 publisher    ┘
```

## Implementation Strategy

1. **MVP** = Setup + Foundational + US1: a seeded, valid, public bundle.
2. **US2** next, before enabling the feature anywhere real. Discovery agreement carries the
   IG's hard SHALLs.
3. **US3 and US4** in either order: caching, then hierarchy and the golden example.
4. **US5**: the admin API, integrator-store refresh, explicit mounts.
5. **Polish**: docs, example, README and CHANGELOG, traceability, gates.

---

## Implementation Notes

All tasks are done. Every gate passes: ruff (check and format), mypy --strict, pyright strict,
pytest with 100% line and branch coverage (5,992 tests, PostgreSQL included), the Alembic
migration check, the benchmarks, `tools/traceability.py --check` (all of `SMART-BRANDS-01…22`
linked) and `make -C docs html doctest` with warnings as errors.

### Deviations from the design documents

- **`endpoint-unreferenced` is a warning, not an error** (data-model.md §3 updated, and
  `docs/conformance/deviations.md`). An endpoint that no published brand references is left
  out of the published bundle, as a portal without endpoints is. With an error, adding a new
  brand and its new endpoint through single-entity admin writes was impossible: the brand
  needs a published endpoint, and the endpoint needs a brand. Every published bundle still
  satisfies FR-020.
- **`category-unknown` and `absent-reason-invalid` are reported by the codec**, not by
  `rules.validate`, because the model cannot hold the bad value. They keep their codes and
  their negative tests (in `test_rules.py`, through the codec).
- **An external endpoint without an address** is reported as `url-invalid` (no separate code).
- **`BrandService.put_*` take `create_only`**, so `POST` answers 409 `already-exists` while a
  `PUT` without `If-Match` on an existing id answers 428 `if-match-required`.
  `BrandService.data()` returns the stored snapshot (admin views need counts).
- **`BrandEventListener` is a callable Protocol** (`__call__`), as contracts/python-api.md
  says, unlike App State's `on_event`.
- **Admin bodies over 256 KB** answer 413 `body-too-large`. The Pydantic `*In`/`*View`
  models in `fracm.admin.schemas` document the routes in OpenAPI; bodies are decoded by
  `fracm.brands.codec`.
- **Address combinations** accepted without a warning: `state`; `city` + `state`;
  `postal_code`; `city` + `state` + `postal_code`; `lines` + `city` + `state` + `postal_code`
  (a country may accompany any of them).
- **`docs/reference/endpoints.md`** describes the brand routes in prose; `examples/smart_server.py`
  does not enable brands. `examples/brands_server.py` wires the publisher and routes directly
  (no admin API).
- **IG example 2 golden test**: arrays are sorted canonically on both sides (not only those
  without an IG order), as documented in the test.

### Numbers (T032, local run)

One bundle of 1,000 brands and 1,000 endpoints (1.39 MB): publication 45 ms, full GET p95
0.5 ms, 304 p95 0.1 ms (SC-006: < 1 s and < 100 ms; plan: publication < 2 s).
