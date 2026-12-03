# HTTP Behaviour: App State endpoint (experimental)

Base: `{appstate}` = the configured `AppStateSettings.url` (own address, default) or a FHIR base
URL (explicit `mount="fhir-base"`). All responses use `Content-Type: application/fhir+json`,
`Cache-Control: no-store`. Errors are OperationOutcome with fixed texts (no internals, no stored
values).

## Authentication (every request)

| Situation | Status | Headers / body |
|---|---|---|
| No `Authorization: Bearer` | 401 | `WWW-Authenticate: Bearer realm="appstate"` |
| Token invalid, expired, revoked, or audience not one of `fhir_base_urls` | 401 | `WWW-Authenticate: Bearer realm="appstate", error="invalid_token"` |
| Authorization server unreachable | 503 | `Retry-After` |

## Fixed diagnostics (400/412/413/422)

One text per data-model §2 step; texts never contain submitted values.

| Step | Status | Text |
|---|---|---|
| 1 size | 413 | `the body exceeds the size limit` |
| 2 resource | 400 | `the body must be a Basic resource` |
| 3 elements | 400 | `only resourceType, id, meta, code, subject and extension are allowed` |
| 4 create ids | 400 | `id and meta.versionId must not be sent on create` |
| 4 update id | 412 | `precondition failed` |
| 5 code | 400 | `code.coding must contain exactly one Coding with system and code` |
| 6 subject | 400 | `subject must be an absolute reference to a supported resource type on the FHIR server` |
| 7 extension | 400 | `extensions must have a url and a value of an allowed type` |
| 8 changed code/subject; versions | 412 | `precondition failed` |
| query | 400 | `search needs exactly one code and one of subject or subject:missing=true` |
| cap | 422 | `the record limit for this subject is reached` |
| unreachable | 403 | `access to this app state is not allowed` |

## Interactions

### `POST {appstate}/Basic` (create)

| Condition (checked in this order) | Status |
|---|---|
| Body > `max_body_bytes` | 413 |
| Body invalid (data-model §2, steps 2–3, 5–7 shape) or has `id` / `meta.versionId` | 400 `invalid` |
| Code/subject/context not reachable (trust or scope, data-model §5) | 403 `forbidden`, fixed text |
| Scope lacks `c` | 403 `forbidden` + `WWW-Authenticate … error="insufficient_scope", scope="…"` |
| Record cap reached | 422 `business-rule` |
| Success | 201, `Location: {appstate}/Basic/{id}/_history/{v}`, `ETag: W/"1"`, body = stored Basic |

### `GET {appstate}/Basic?code={system|code}&subject={absolute reference}` and `GET {appstate}/Basic?code={system|code}&subject:missing=true`

| Condition | Status |
|---|---|
| Not exactly one `code` and exactly one of `subject` / `subject:missing=true`, or other parameters, or `code` not `system|code` | 400 `invalid` |
| Not reachable / scope lacks `s` | 403 (as above) |
| Success | 200, `Bundle` `type=searchset`, `total`, one `entry` per match (`fullUrl`, `resource`, `search.mode=match`), sorted by id |

`subject:missing=false` is refused (400). `POST {appstate}/Basic/_search` is not supported (405).

### `PUT {appstate}/Basic/{id}` (update)

| Condition | Status |
|---|---|
| No `If-Match` | 412 |
| Body > limit | 413 |
| Body invalid shape | 400 |
| Body's code/subject not reachable / scope lacks `u` | 403 |
| Body `id` ≠ `{id}`; record missing, deleted, unreachable, version ≠ `If-Match`; code or subject differ from stored | 412 |
| Success | 200, `ETag: W/"n+1"`, body = stored Basic |

A missing `If-Match` is 412, not 428: 412 is the only precondition status the page defines for
update and delete.

### `DELETE {appstate}/Basic/{id}`

| Condition | Status |
|---|---|
| No `If-Match`, record missing/deleted/unreachable, stale version | 412 |
| Scope lacks `d` | 403 |
| Success | 204 (no body) |

A DELETE body, if any, is ignored.

### Not offered

`GET {appstate}/Basic/{id}`, history, `PATCH`, conditional interactions, any other resource
type → 405 (`Basic` paths) or 404 (other paths). This prevents probing ids (Edge Cases).

CORS is not handled by fracm: browser apps calling App State from another origin need the
integrator's CORS middleware on the App State path (README).

## Discovery (FR-001)

For each FHIR base in `fhir_base_urls`, `/.well-known/smart-configuration`:

```json
{
  "capabilities": ["…", "smart-app-state"],
  "associated_endpoints": [{"url": "https://ehr.example.org/appstate", "capabilities": ["smart-app-state"]}]
}
```

`associated_endpoints` only when mounted at its own address. Nothing when disabled.
