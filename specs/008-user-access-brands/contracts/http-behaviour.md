# HTTP behaviour: public Brand Bundle and discovery

## 1. `GET {brands.base_url}/{bundle_id}.json`

Default address: `https://<authorization-server-origin>/brands/{bundle_id}.json`. It is public:
no authentication is required, and any `Authorization` header or cookie is ignored.

| Request | Response |
|---|---|
| `GET` | `200`, body = Brand Bundle (below) |
| `GET` + `If-None-Match` matching (weak comparison, `*` included) | `304`, no body, same headers |
| `GET` + `Accept-Encoding` containing `gzip` | `200`, `Content-Encoding: gzip`, pre-compressed body |
| `HEAD` | as `GET` without the body |
| `OPTIONS` (CORS preflight) | `204`; `Access-Control-Allow-Origin: *`, `Access-Control-Allow-Methods: GET, HEAD`, `Access-Control-Allow-Headers: Accept, Accept-Encoding, If-None-Match`, `Access-Control-Max-Age: 86400` |
| unknown `bundle_id` | `404`, `application/fhir+json` OperationOutcome `not-found` (fixed text) |
| other methods | `405` |
| no valid publication yet (invalid stored data at startup) | `503` OperationOutcome |

Headers on 200 and 304 responses:

- `Content-Type: application/fhir+json` (on 200)
- `ETag: W/"<22 base64url chars>"`
- `Cache-Control: public, max-age=<brands.max_age or discovery_max_age>`
- `Vary: Accept-Encoding`
- `Access-Control-Allow-Origin: *`
- `Access-Control-Expose-Headers: ETag`
- `Access-Control-Allow-Credentials` is never sent.

The `Accept` header is ignored, and the body is always FHIR JSON. An explicitly mounted bundle
(`brand_bundle_route`) behaves exactly the same.

### Body (one brand, one portal, one served R4 endpoint)

```json
{
  "resourceType": "Bundle",
  "id": "good-health",
  "meta": {"lastUpdated": "2026-12-04T10:00:00Z"},
  "type": "collection",
  "timestamp": "2026-12-04T10:00:00Z",
  "entry": [
    {
      "fullUrl": "https://ehr.example.org/brands/good-health/Organization/gh",
      "resource": {
        "resourceType": "Organization",
        "id": "gh",
        "meta": {"lastUpdated": "2026-12-04T10:00:00Z"},
        "extension": [
          {"url": "http://hl7.org/fhir/StructureDefinition/organization-brand",
           "extension": [{"url": "brandLogo", "valueUrl": "https://goodhealth.example.org/logo.svg"}]},
          {"url": "http://hl7.org/fhir/StructureDefinition/organization-portal",
           "extension": [
             {"url": "portalName", "valueString": "Good Health MyChart"},
             {"url": "portalUrl", "valueUrl": "https://my.goodhealth.example.org"},
             {"url": "portalEndpoint", "valueReference": {"reference": "Endpoint/gh-r4", "display": "Good Health MyChart"}}
           ]}
        ],
        "identifier": [{"system": "urn:ietf:rfc:3986", "value": "https://goodhealth.example.org"}],
        "active": true,
        "type": [{"coding": [{"system": "http://terminology.hl7.org/CodeSystem/organization-type", "code": "prov", "display": "Healthcare Provider"}]}],
        "name": "Good Health",
        "telecom": [{"system": "url", "value": "https://www.goodhealth.example.org"}],
        "address": [{"city": "Aarhus", "country": "DK"}],
        "endpoint": [{"reference": "Endpoint/gh-r4", "display": "Good Health MyChart"}]
      }
    },
    {
      "fullUrl": "https://ehr.example.org/brands/good-health/Endpoint/gh-r4",
      "resource": {
        "resourceType": "Endpoint",
        "id": "gh-r4",
        "meta": {"lastUpdated": "2026-12-04T10:00:00Z"},
        "extension": [{"url": "http://hl7.org/fhir/StructureDefinition/endpoint-fhir-version", "valueCode": "4.0.1"}],
        "status": "active",
        "connectionType": {"system": "http://terminology.hl7.org/CodeSystem/endpoint-connection-type", "code": "hl7-fhir-rest"},
        "name": "Good Health FHIR R4",
        "contact": [{"system": "url", "value": "https://developer.goodhealth.example.org"}],
        "payloadType": [{"coding": [{"system": "http://terminology.hl7.org/CodeSystem/endpoint-payload-type", "code": "none"}]}],
        "address": "https://ehr.example.org/fhir/r4"
      }
    }
  ]
}
```

Ordering rules:

- Entries: brands first, then endpoints, each sorted by id.
- Element order follows the FHIR element order of each resource.
- Arrays keep stored order. Derived `endpoint[]` follows portal order, then `extra_endpoints`.
- Times are UTC with a `Z` suffix and second precision. Sub-second digits are kept only when
  they are non-zero.

A `reference.display` is the portal name when one is present, then the endpoint name, then
the brand name.

A data-absent reason (example: the brand website was declined):

```json
"telecom": [{"system": "url", "_value": {"extension": [{"url": "http://hl7.org/fhir/StructureDefinition/data-absent-reason", "valueCode": "asked-declined"}]}}]
```

## 2. Discovery (`{fhir-base}/.well-known/smart-configuration`)

For an endpoint with a discovery link in the current snapshot:

```json
"user_access_brand_bundle": "https://ehr.example.org/brands/good-health.json",
"user_access_brand_identifier": {"system": "urn:ietf:rfc:3986", "value": "https://goodhealth.example.org"}
```

- `user_access_brand_identifier` is omitted only when the link has no identifier, which rules
  allow only when the bundle has exactly one published brand.
- An endpoint without a link keeps the static settings fields (external bundles, FR-026) or
  omits both fields. While there is no valid publication, linked endpoints omit both fields.
- The document's `ETag` changes when its brand fields change. It is rebuilt once per publisher
  generation, not per request.
