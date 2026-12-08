# Data Model: User-Access Brands (008)

All domain types are frozen dataclasses in `fracm.brands.model`, with no FastAPI or SQLAlchemy.
Settings types are Pydantic models in `fracm.config.settings`. "Rendered" names the FHIR element
each field becomes (research R3).

## 1. Entities

### BrandBundle

| Field | Type | Rules | Rendered |
|---|---|---|---|
| `id` | `str` | `^[a-z0-9][a-z0-9-]{0,63}$`, unique; also the default URL slug | `Bundle.id` |
| `name` | `str` | 1–200 chars; admin label only | not rendered |
| `url` | `str \| None` | absolute https (loopback http in dev), unique across bundles; None = `{brands.base_url}/{id}.json` | the address; discovery `user_access_brand_bundle` |
| `resource_base` | `str \| None` | absolute https; None = bundle URL without `.json` | `entry.fullUrl` prefix |
| `changed_at` | `datetime` (UTC) | set by the store on every commit touching the bundle | `Bundle.timestamp`, `Bundle.meta.lastUpdated` |
| `version` | `int` | +1 per change to this record | admin `ETag` |
| `created_at`, `updated_at` | `datetime` | | |

### Brand (User Access Brand Organization)

| Field | Type | Rules | Rendered |
|---|---|---|---|
| `bundle_id` | `str` | existing bundle | membership |
| `id` | `str` | FHIR id `^[A-Za-z0-9\-.]{1,64}$`, unique per bundle | `Organization.id`, fullUrl |
| `status` | `BrandStatus` (`active`, `inactive`) | | `Organization.active` |
| `name` | `str` | 1–500 chars | `name` |
| `aliases` | `tuple[str, ...]` | each non-empty, no duplicates | `alias[]` |
| `identifiers` | `tuple[Identifier, ...]` | `value` required, `system` optional (absolute URI); no duplicate pairs | `identifier[]` |
| `website` | `str \| Absent` | https URL, or a data-absent reason | `telecom[0]` `{system: url, value}` |
| `addresses` | `tuple[Address, ...]` | see §3 | `address[]` |
| `categories` | `tuple[BrandCategory, ...]` | value set codes, no duplicates | `type[].coding[]` |
| `logo` | `Logo \| None` | | `organization-brand` › `brandLogo`, `brandLogoLicense` |
| `related_bundles` | `tuple[str, ...]` | https URLs | `organization-brand` › `brandBundle` |
| `part_of` | `str \| None` | brand id in the same bundle | `partOf` |
| `portals` | `tuple[Portal, ...]` | | `organization-portal` extension per portal |
| `extra_endpoints` | `tuple[str, ...]` | endpoint ids in the same bundle | merged into `endpoint[]` |
| `version`, `created_at`, `updated_at` | | | `meta.lastUpdated` = `updated_at` |

`Organization.endpoint[]` is **derived**: the ordered union of every portal's endpoints and
`extra_endpoints`, de-duplicated. As a result uab-1 holds by construction (research R8).

### Portal (value object inside Brand)

| Field | Type | Rules | Rendered |
|---|---|---|---|
| `name` | `str \| Absent \| None` | 1–200 chars | `portalName` |
| `description` | `str \| None` | markdown, ≤ 4000 chars | `portalDescription` |
| `url` | `str \| Absent \| None` | https | `portalUrl` |
| `logo` | `Logo \| None` | | `portalLogo`, `portalLogoLicense` |
| `endpoints` | `tuple[str, ...]` | ≥ 1, endpoint ids in the same bundle, no duplicates | `portalEndpoint[]` |

### Endpoint (User Access Endpoint)

| Field | Type | Rules | Rendered |
|---|---|---|---|
| `bundle_id`, `id` | `str` | as for Brand | `Endpoint.id`, fullUrl |
| `status` | `EndpointStatus` (`active`, `suspended`, `error`, `off`, `entered-in-error`, `test`) | | `status` |
| `served_base_url` | `str \| None` | normalised; must be a configured `FhirEndpointSettings.base_url` | `address` and version taken from settings (FR-018) |
| `address` | `str \| None` | required iff `served_base_url` is None; https; must not equal a served base URL | `address` |
| `fhir_versions` | `tuple[str, ...]` | required (≥ 1) iff external; `^\d+\.\d+\.\d+$` | `endpoint-fhir-version` extension(s) |
| `name` | `str \| None` | ≤ 500 chars | `name` |
| `configuration_urls` | `tuple[str, ...]` | ≥ 1, https | `contact[]` `{system: url, value}` |
| `version`, `created_at`, `updated_at` | | | `meta.lastUpdated` |

Fixed in rendering: `connectionType` `hl7-fhir-rest`, `payloadType` `none`.

### DiscoveryLink (primary brand of a served FHIR endpoint)

| Field | Type | Rules |
|---|---|---|
| `fhir_base_url` | `str` | configured endpoint; primary key; not one with static `user_access_brand_*` settings |
| `bundle_id` | `str` | existing bundle |
| `identifier` | `Identifier \| None` | required when the published bundle has > 1 brand |
| `version`, `updated_at` | | |

### Value objects

- `Identifier(system: str | None, value: str)`.
- `Address(lines, city, state, postal_code, country)`: all optional; `country` is ISO 3166-1
  alpha-2. There is no `use` field and rendering never emits one, so org-2 and org-3 hold by
  construction.
- `Logo(url: str, license_url: str | None)`: `url` is https or `data:image/(svg+xml|png)`.
- `Absent(reason: DataAbsentReason)`: `DataAbsentReason` is a StrEnum of exactly
  `asked-unknown` and `asked-declined` (FR-030).
- `BrandCategory` StrEnum, each with its display text: `prov` (Healthcare Provider), `ins`
  (Insurance Company), `laboratory` (Laboratory), `imaging` (Imaging Center), `pharmacy`
  (Pharmacy), `health-information-network` (Health Information Network),
  `health-data-aggregator` (Health Data Aggregator).

### BrandData (store snapshot)

`BrandData(revision: int, bundles, brands, endpoints, links)`, as tuples sorted by key. The
publisher and the validator read only this.

## 2. Relationships

```text
BrandBundle 1 ── * Brand ── * Portal ── 1..* Endpoint (same bundle)
     │             │ part_of ──> Brand (same bundle, 0..1)
     │             └ extra_endpoints ──> Endpoint (same bundle)
     └──── * Endpoint ── served_base_url ──> FhirEndpointSettings (0..1)
DiscoveryLink 1 ── 1 FhirEndpointSettings ;  DiscoveryLink * ── 1 BrandBundle
```

## 3. Validation rules (`fracm.brands.rules`)

Rules apply to the **published view**: entities whose status is in `brands.published_statuses`
(default `{active}`). Filtering out an endpoint also removes its references from portals and
`extra_endpoints` (FR-021). A portal left with no endpoints is dropped, with a warning
`portal-without-endpoints`. An endpoint no published brand references is dropped, with a
warning `endpoint-unreferenced`. Field rules (ids, URLs, names, endpoint fields, references)
apply to every stored entity whatever its status. Errors (E) block; warnings (W) are reported.

| Code | Sev | Rule | Source |
|---|---|---|---|
| `id-invalid` | E | ids match their patterns; unique per type per bundle | bdl-7/8 |
| `url-invalid` | E | every URL absolute https (loopback http with `allow_http_loopback`); logos also `data:image/…` | FR-031 |
| `bundle-url-duplicate` | E | two bundles resolve to the same URL | FR-001 |
| `reference-unknown` | E | a portal endpoint, extra endpoint or `part_of` names no entity in the bundle (or one filtered out, for `part_of`) | uab-1, FR-013 |
| `portal-no-endpoints` | E | stored portal with zero endpoints | FR-013 |
| `name-missing` | E | brand name empty | profile `name` 1..1 |
| `website-missing` | E | brand website neither a URL nor an `Absent` | profile `telecom` 1..1 |
| `category-unknown` | E | category not in value set | required binding |
| `identifier-duplicate` | E | two brands in one bundle share an (system, value) | FR-016 |
| `identifier-not-recommended` | W | brand lacks a `urn:ietf:rfc:3986` identifier whose value is an https origin without `www.` and without a path | FR-010 |
| `address-country` | W | country not ISO 3166-1 alpha-2 | FR-012 |
| `address-combination` | W | not one of the IG's listed combinations | brands.html |
| `absent-reason-invalid` | E | data-absent reason other than `asked-unknown`/`asked-declined`, or on an element other than website, portal name, portal URL | FR-030 |
| `partof-cycle` | E | `part_of` chain loops | FR-014 |
| `access-provider-missing` | E | a published brand without portals is valid only if (a) its `part_of` names a published brand that has portals, or (b) it has no `part_of` and at least one other published brand names it as `part_of` (a parent-only brand). Any other brand without portals is an error. The parent-only exemption never applies to a brand that has a `part_of`, so a chain A → B → C where only C has portals fails on A even when other brands name A as their parent; this enforces the profile's depth-two limit on "access provided by" | FR-014, FR-015, profile partOf |
| `endpoint-unreferenced` | W | an endpoint not in any published brand's derived `endpoint[]` is left out of the published bundle (as a portal without endpoints is), so every published endpoint has a primary brand; an error would make adding a new brand and its new endpoint through single-entity admin writes impossible | FR-020 |
| `endpoint-served-unknown` | E | `served_base_url` not configured | FR-018 |
| `endpoint-served-as-external` | E | external `address` equals a served base URL | edge case |
| `endpoint-served-overrides` | E | an endpoint with `served_base_url` also sets `address` or `fhir_versions` | FR-018 |
| `endpoint-version-invalid` | E | external FHIR version missing or malformed | R4 |
| `endpoint-config-url-missing` | E | no configuration URL | profile contact 1..* |
| `link-endpoint-unknown` | E | link names an unconfigured FHIR base | FR-022 |
| `link-external-conflict` | E | link for an endpoint that has static `user_access_brand_*` settings | R9 |
| `link-bundle-unknown` | E | link names a missing bundle | FR-022 |
| `link-identifier-required` | E | bundle has > 1 published brand and link has no identifier | FR-024 |
| `link-identifier-unmatched` | E | identifier matches 0 or > 1 published brands | FR-023 |
| `link-identifier-no-system` | W | identifier without system | FR-023 |
| `link-endpoint-absent` | E | linked served endpoint does not appear (published) in that bundle | FR-025 |
| `served-endpoint-unlinked` | W | served endpoint in a bundle with no discovery link | R8 |
| `portal-without-endpoints` | W | portal dropped because all its endpoints were filtered | FR-021 |

Every error carries a JSON pointer into the admin representation, for example
`/bundles/good-health/brands/gh/portals/0/endpoints/1`.

## 4. State and lifecycle

- **Store revision**: a monotonically increasing integer. Every successful `commit` increments
  it by 1 and sets `changed_at = now` on each bundle it touches. Touching includes:
  - creating, updating or deleting a brand or endpoint in the bundle;
  - updating the bundle record;
  - a link change that names the bundle.
- **Brand and endpoint status**: any transition is allowed. Status only affects the published
  view.
- **Bundle deletion**: allowed only when the bundle has no brands, endpoints or links
  (`bundle-not-empty`, 422).
- **Seeding** (clarification Q2): an empty store (no bundles) receives the seed in one commit at
  startup. A non-empty store is never changed by the seed.
- **Publication** (research R6):

  ```text
  revision unchanged ──> no-op
  revision changed ──> load → validate ──errors──> keep snapshot, emit BrandPublicationFailed
                                        └─ok────> render → swap (generation+1), emit BrandPublished
  ```

  If the first publication at startup fails, the server starts without a snapshot: bundles
  answer 503 and discovery omits the brand fields.

## 5. Settings (`AuthorizationServerSettings.brands: BrandSettings`)

| Field | Type | Default | Rules |
|---|---|---|---|
| `enabled` | `bool` | `False` | |
| `base_url` | `str \| None` | None | required when enabled; absolute https; its path is the router prefix |
| `max_age` | `int \| None` | None (→ `discovery_max_age`) | ≥ 0 |
| `refresh_interval` | `timedelta` | 300 s | ≥ 10 s; background fallback |
| `revision_check_interval` | `timedelta` | 1 s | 0–60 s; 0 = check on every request (FR-029) |
| `published_statuses` | `frozenset[str]` | `{"active"}` | must include `active`; others from the brand and endpoint status sets |
| `seed` | `BrandSeed \| None` | None | validated with §3 against `endpoints` at build time |

`BrandSeed` contains `bundles` (each holding its brands and endpoints, in the admin
representation) and `links`. It is the same JSON shape as the admin API (contracts/admin-api.md),
so a seed can be exported from one environment and loaded into another.

The existing `FhirEndpointSettings.user_access_brand_bundle` and `user_access_brand_identifier`
remain for externally published bundles (FR-026). They are unchanged.

## 6. Persistence (`0008_user_access_brands`)

| Table | Columns | Keys |
|---|---|---|
| `fracm_brand_state` | `id` (=1), `revision` bigint, `changed_at` | PK `id`; single row, locked `FOR UPDATE` per commit |
| `fracm_brand_bundle` | `id`, `name`, `url` null, `resource_base` null, `changed_at`, `version`, `created_at`, `updated_at` | PK `id`; unique `url` |
| `fracm_brand` | `bundle_id`, `id`, `status`, `document` jsonb, `version`, `created_at`, `updated_at` | PK (`bundle_id`, `id`); FK bundle |
| `fracm_brand_endpoint` | `bundle_id`, `id`, `status`, `served_base_url` null, `document` jsonb, `version`, `created_at`, `updated_at` | PK (`bundle_id`, `id`); FK bundle |
| `fracm_brand_link` | `fhir_base_url`, `bundle_id`, `identifier_system` null, `identifier_value` null, `version`, `updated_at` | PK `fhir_base_url`; FK bundle |

`document` holds the entity's remaining fields in the admin representation. Foreign keys are
`ON DELETE RESTRICT`, which backs `bundle-not-empty`.
