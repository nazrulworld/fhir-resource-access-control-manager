# Admin API: brands (FR-027a)

These routes are added by `admin_router(..., brands=BrandService)` and sit under the admin
router's mount point (for example `/admin`). Every route runs the admin router's required
`authorize` dependency, so an unauthenticated or unauthorised caller gets 401 or 403 as for
the other admin routes. Bodies are JSON, and errors are RFC 9457 `application/problem+json`.

## Conventions

- A single-entity `GET` and every write response carry `ETag: "<version>"`.
- `PUT` replacing an existing entity, and `DELETE`, need `If-Match`. Without it the answer is
  428 `if-match-required`; with a stale version it is 412 `version-mismatch`.
- A `PUT` to an id that does not exist creates the entity: `If-Match` must be absent, and the
  answer is 201. A `PUT` without `If-Match` on an existing id is 428 `if-match-required`, so
  nothing is overwritten blindly.
- `POST` on a collection creates the entity with the `id` from the body (201). An existing id
  is 409 `already-exists`.
- Rule errors return 422 `invalid-brand-data`:

  ```json
  {"type": "...", "title": "...", "status": 422, "detail": "the change breaks 2 rules",
   "issues": [{"code": "link-identifier-unmatched", "path": "/links/https:~1~1ehr.example.org~1fhir~1r4/identifier",
               "message": "...", "severity": "error"}]}
  ```

  Only errors are listed. Warnings come back with `preview`.
- Malformed bodies (wrong types, unknown fields) return 400 `invalid-json` or 422
  `invalid-brand-data` with codec issues.
- A concurrent change that survives 3 internal retries returns 409 `concurrent-change`.
- A successful write is published before the response is sent. The next public `GET` reflects
  it (FR-029).

## Routes

| Method & path | Body → response | Errors |
|---|---|---|
| `GET /brand-bundles` | → `[BrandBundleView]` | |
| `POST /brand-bundles` | `BrandBundleIn` → 201 `BrandBundleView` | 409, 422 |
| `GET /brand-bundles/{bundle_id}` | → `BrandBundleView` | 404 `brand-bundle-not-found` |
| `PUT /brand-bundles/{bundle_id}` | `BrandBundleIn` → 200/201 | 412, 428, 422 |
| `DELETE /brand-bundles/{bundle_id}` | → 204 | 404, 412, 428, 422 `bundle-not-empty` |
| `GET /brand-bundles/{bundle_id}/preview` | → `{"bundle": <FHIR Bundle as published>, "warnings": [issue]}` | 404 |
| `GET /brand-bundles/{bundle_id}/brands` | → `[BrandView]` | 404 |
| `POST /brand-bundles/{bundle_id}/brands` | `BrandIn` → 201 | 404, 409, 422 |
| `GET /brand-bundles/{bundle_id}/brands/{brand_id}` | → `BrandView` | 404 `brand-not-found` |
| `PUT /brand-bundles/{bundle_id}/brands/{brand_id}` | `BrandIn` → 200/201 | 412, 428, 422 |
| `DELETE /brand-bundles/{bundle_id}/brands/{brand_id}` | → 204 | 404, 412, 428, 422 |
| `GET/POST /brand-bundles/{bundle_id}/endpoints` | as for brands, `EndpointIn`/`EndpointView` | |
| `GET/PUT/DELETE /brand-bundles/{bundle_id}/endpoints/{endpoint_id}` | as for brands | 404 `brand-endpoint-not-found` |
| `GET /brand-links` | → `[LinkView]` | |
| `PUT /brand-links` | `LinkIn` → 200/201 (`If-Match` when replacing) | 412, 428, 422 (`link-external-conflict` and the other link rules) |
| `DELETE /brand-links?fhir_base_url=…` | → 204 (`If-Match`) | 404 `brand-link-not-found`, 412, 428 |

A body `id` that differs from the path id is 422 `id-mismatch`. Deleting an entity that others
reference (an endpoint used by a portal, a brand that is a `part_of` target, a bundle named by a
link) fails as 422 with the matching rule code (`reference-unknown` or `link-bundle-unknown`).

## Representations

Every `*View` is the matching `*In` shape plus `version`, `created_at` and `updated_at`.
`BrandBundleView` also has `url` (resolved), `changed_at`, `brand_count` and `endpoint_count`.

```json
// BrandBundleIn
{"id": "good-health", "name": "Good Health system", "url": null, "resource_base": null}

// BrandIn
{"id": "gh", "status": "active", "name": "Good Health", "aliases": ["Old Good Health"],
 "identifiers": [{"system": "urn:ietf:rfc:3986", "value": "https://goodhealth.example.org"}],
 "website": "https://www.goodhealth.example.org",          // or {"absent": "asked-declined"}
 "addresses": [{"lines": [], "city": "Aarhus", "state": null, "postal_code": null, "country": "DK"}],
 "categories": ["prov"],
 "logo": {"url": "https://goodhealth.example.org/logo.svg", "license_url": null},
 "related_bundles": [], "part_of": null,
 "portals": [{"name": "Good Health MyChart", "description": null,
              "url": "https://my.goodhealth.example.org", "logo": null, "endpoints": ["gh-r4"]}],
 "extra_endpoints": []}

// EndpointIn (served)
{"id": "gh-r4", "status": "active", "served_base_url": "https://ehr.example.org/fhir/r4",
 "name": "Good Health FHIR R4", "configuration_urls": ["https://developer.goodhealth.example.org"]}
// EndpointIn (external peer)
{"id": "peer-dstu2", "status": "active", "address": "https://legacy.goodhealth.example.org/fhir",
 "fhir_versions": ["1.0.2"], "configuration_urls": ["https://developer.goodhealth.example.org"]}

// LinkIn
{"fhir_base_url": "https://ehr.example.org/fhir/r4", "bundle_id": "good-health",
 "identifier": {"system": "urn:ietf:rfc:3986", "value": "https://goodhealth.example.org"}}
```

Optional fields may be omitted (they default to null or empty). Unknown fields are rejected.
The settings seed (`brands.seed`) uses exactly these `*In` shapes: `{"bundles": [{...BrandBundleIn,
"brands": [BrandIn], "endpoints": [EndpointIn]}], "links": [LinkIn]}`.
