# Contract: HTTP behaviour of a guarded FHIR base URL

Applies to every request whose path starts with a configured `GuardEndpoint.base_url` path.
Error bodies are `application/fhir+json` `OperationOutcome` resources with fixed diagnostics.

## Public paths (FR-005)

`GET [base]/metadata` and `GET [base]/.well-known/smart-configuration` pass through without a
token. A token, if sent, is ignored for these paths.

## Token presentation (FR-001)

| Presentation | Accepted |
|---|---|
| `Authorization: Bearer <token>` | yes |
| `access_token` form field (POST, form body) | only with `allow_form_token` |
| `access_token` query parameter | only with `allow_query_token` |
| Several of the above | 400 `invalid_request` |

## Responses produced by the guard

| Case | Status | Headers | `OperationOutcome.issue.code` |
|---|---|---|---|
| No token | 401 | `WWW-Authenticate: Bearer realm="<base>"` | `login` |
| Invalid, expired, revoked, foreign-audience or disabled-client token | 401 | `WWW-Authenticate: Bearer realm="<base>", error="invalid_token"` | `security` |
| Scopes do not permit the interaction / type | 403 | `WWW-Authenticate: Bearer realm="<base>", error="insufficient_scope", scope="<one permitting scope>"` | `forbidden` |
| Search asks only for values outside a granular grant | 403 | as above | `forbidden` |
| `patient/` request for another patient named in the URL or search; no patient in context; write body referencing another patient; policy refusal; constraint the server does not support | 403 | — | `forbidden` |
| Unparsable FHIR path, unknown resource type, malformed body | 400 | — | `invalid` |
| Write body over `max_body_bytes` | 413 | — | `too-long` |
| Authorization server unreachable or erroring | 503 | `Retry-After: 5` | `transient` |
| Handler did not acknowledge a required constraint | 500 | — | `exception` |

Diagnostics never name which token check failed, never contain the token, and never say whether
a resource exists.

## Requests forwarded to the FHIR server

- Unchanged, except:
  - search query strings may be **narrowed** (patient parameter added; granular parameter values
    reduced to the granted ones), see research R6/R7;
  - `POST _search` form bodies are merged into the narrowed query and forwarded as the body.
- The ASGI scope carries `scope["fracm.guard"]` = `AccessContext` (contracts/python-api.md).
- Write bodies are forwarded byte for byte.

## FHIR server obligations for required constraints

| Constraint | Must hold for |
|---|---|
| `PatientMembership(p, type)` | by-id read/vread/history/update/patch/delete targets, the resource after a patch, included resources |
| `SearchConstraint(type, alternatives)` | by-id targets, search results and included resources of `type`; created/updated content |

When a by-id target violates a constraint, the server MUST answer exactly as for a resource that
does not exist (FR-013). The server acknowledges each applied constraint (python-api.md); an
unacknowledged constraint turns the response into 500.
