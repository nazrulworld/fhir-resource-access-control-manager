---
myst:
  html_meta:
    description: "Where fracm reads the SMART and OAuth specifications more strictly, makes a SHOULD configurable, or differs from a guideline, and why."
---
# Deviations and stricter readings

fracm implements every SHALL. Where the specifications leave room, fracm chooses the stricter,
safer reading and documents it here, as its constitution requires.

| Topic | Specification | fracm | Why |
|---|---|---|---|
| PKCE methods | RFC 7636 allows `plain`; SMART requires `S256` support | Only `S256`; `plain` is rejected | `plain` gives no protection against code interception |
| Invalid or unsupported scopes | Servers may refuse or reduce | Lenient by default: bad scopes are dropped and reported, the rest granted; strict mode is configurable ({py:class}`~fracm.scopes.NegotiationPolicy`) | Apps keep working when they ask for more than they get; strict mode exists for tests |
| v1 scopes | Servers SHOULD answer v1 requests in v1 form | Implemented: a v1 request is granted in v1 syntax | — |
| Authorization codes | Short lifetime recommended | At most 60 s; may be lowered, never raised | Limits the value of a stolen code |
| Backend-services tokens | 5 minutes recommended | At most 300 s; may be lowered, never raised | As recommended |
| App State body limit | The page sets the 256 KB limit for create | Applied to create **and** update | An update could otherwise grow a record past the limit |
| App State subject check | Subject must be accessible to the app | Exactly the patient in context, the token's `fhirUser`, or none | Simple, provable isolation |
| Guard patient isolation | Data of the launch patient only | Any other patient named anywhere in the URL, search or body is refused | Stricter than filtering, and sufficient for isolation |
| Shared resource types | Not covered by `patient/*` in all readings | Readable only when a scope names the type explicitly | Avoids leaking data through shared types |
| Resource-server credentials and registration access tokens | Constitution: secrets stored only as hashes (Argon2id for client secrets) | SHA-256 hashes | The values are 256-bit random, so a slow hash adds no security but would slow every introspection |
| Requests allowed only by `user/` scopes | The server decides what the user may see | Refused unless you configure a {py:class}`~fracm.guard.UserAccessPolicy` | fracm cannot know your users' rights; failing closed is safer |
| Operations, batches, transactions, system-level search | Not fully covered by scopes | Refused unless you configure an {py:class}`~fracm.guard.OperationPolicy` | Same reason |
| Query and form tokens | RFC 6750 allows them (discouraged) | Off by default; opt in per guard | They leak into logs and histories |
| Brand Bundle `meta.lastUpdated` | The brands page recommends entry dates; the profile makes `Bundle.meta.lastUpdated` 1..1 | Always set, equal to `Bundle.timestamp` | Satisfies both readings |
| Served endpoint in its linked bundle | Implied by discovery pointing at the bundle | A served endpoint that links to a fracm bundle must appear in it (`link-endpoint-absent`) | Apps following discovery always find the endpoint |
| Brand categories | The page uses informal labels (clinical, network, aggregator) | Only the value set's codes (`prov`, `health-information-network`, `health-data-aggregator`, …) | The binding is required |
| Recommended identifier system | The page's text has a stray space in `urn:ietf:rfc:3986` | `urn:ietf:rfc:3986` | The space is a typo |
| Unreferenced brand endpoints | Every endpoint is referenced by at least one brand | An endpoint no published brand references is left out of the bundle with a warning | The bundle always satisfies the rule, and a new brand and endpoint can be added one at a time |
| Brand Bundle timestamp and ETag | `Bundle.timestamp` is the last content change | A settings-only change (`published_statuses`, a served endpoint's base URL or FHIR version, `brands.base_url`) changes the content and `ETag` but not the timestamp; editing an unpublished brand or endpoint moves both | The store keeps change times; a no-op admin save of the bundle record bumps the timestamp. Reporting a change too often is safer than missing one |
| Address combinations | The brands page lists US-style combinations | Other combinations give a warning, not an error | fracm serves non-US deployments |
