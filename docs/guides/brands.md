---
myst:
  html_meta:
    description: "Publish SMART User Access Brands: a public Brand Bundle of your brands, portals and FHIR endpoints, with discovery always linked to it."
---
# User-access brands

## Purpose

Patient-facing apps show people the places they get care, with recognisable names and logos,
and connect them to the right FHIR endpoint. SMART App Launch *User-access Brands and
Endpoints* standardises how a health data provider publishes this: a public **Brand Bundle** of
**brands** (organizations as the public knows them, with patient portals) and **endpoints**
(the FHIR base URLs behind the portals). Each FHIR server's discovery document points to its
bundle and names its primary brand.

{py:mod}`fracm.brands` keeps brand data in a replaceable store, validates every change against
the IG's rules, publishes each bundle at a stable public address and fills in the discovery
fields from what is published, so discovery and bundle never disagree. The feature is STU in
SMART v2.2.0, not experimental.

## Prerequisites

- The authorization server ({doc}`authorization-server`) or at least {doc}`discovery`.
- PostgreSQL with migration `0008` ({doc}`database`) for {py:class}`~fracm.db.SqlBrandStore`,
  or your own {py:class}`~fracm.brands.BrandStore`.

## Example

Describe one brand, its portal and the FHIR endpoint behind it, and link that endpoint's
discovery to the bundle. The seed uses the admin API's JSON shapes:

```{literalinclude} ../../examples/brands_server.py
:language: python
:start-after: "# docs: start seed"
:end-before: "# docs: end seed"
```

Enable brands and give them a public base URL:

```{literalinclude} ../../examples/brands_server.py
:language: python
:start-after: "# docs: start settings"
:end-before: "# docs: end settings"
```

Wire a store, the publisher and the routes. With {py:func}`fracm.server.smart_server`, pass
`brand_store=SqlBrandStore(engine)` instead; it seeds, publishes and refreshes for you.

```{literalinclude} ../../examples/brands_server.py
:language: python
:start-after: "# docs: start services"
:end-before: "# docs: end services"
```

```{literalinclude} ../../examples/brands_server.py
:language: python
:start-after: "# docs: start app"
:end-before: "# docs: end app"
```

Bundles can also be built and checked without HTTP, for example to publish a file elsewhere
or in tests:

```{doctest}
>>> from fracm.brands import (
...     Brand, BrandBundle, BrandData, BrandEndpoint, Portal, ServedEndpoint,
...     published_view, render_bundle, validate,
... )
>>> from fracm.fhir import FhirVersion
>>> data = BrandData(
...     revision=1,
...     bundles=(BrandBundle("good-health", "Good Health"),),
...     brands=(Brand("good-health", "gh", "Good Health", "https://www.goodhealth.example.org",
...                   portals=(Portal(("gh-r4",), name="Good Health MyChart"),)),),
...     endpoints=(BrandEndpoint("good-health", "gh-r4", ("https://dev.goodhealth.example.org",),
...                              served_base_url="https://ehr.example.org/fhir/r4"),),
... )
>>> served = (ServedEndpoint("https://ehr.example.org/fhir/r4", FhirVersion.R4),)
>>> base = "https://ehr.example.org/brands"
>>> [i.code for i in validate(data, served=served, published_statuses=frozenset({"active"}),
...                           base_url=base)]
['identifier-not-recommended', 'served-endpoint-unlinked']
>>> bundle = render_bundle(published_view(data, frozenset({"active"})), "good-health",
...                        served=served, base_url=base)
>>> bundle["type"], [e["resource"]["resourceType"] for e in bundle["entry"]]
('collection', ['Organization', 'Endpoint'])
```

Both issues are warnings: add an `urn:ietf:rfc:3986` identifier and a discovery link to clear
them.

## Configuration

- **Store**: {py:class}`~fracm.db.SqlBrandStore` (production), {py:class}`~fracm.brands.InMemoryBrandStore`
  (tests and demos) or your own {py:class}`~fracm.brands.BrandStore`. An integrator store must
  return a new `revision()` after **every** change, including edits made directly in its
  storage, and set `changed_at` on each bundle a change touches; otherwise the change is never
  published, or `Bundle.timestamp` does not move.
- **Seeding**: `brands.seed` loads data into an **empty** store at startup. Once the store holds
  data it is the single source of truth: the seed is ignored, and one warning is logged if it
  differs. Delete every bundle to be seeded again at the next start.
- **Admin API**: {py:func}`fracm.admin.admin_router` with `brands=server.brands` adds
  `/brand-bundles` (bundles, brands with their portals, endpoints, a `preview`) and
  `/brand-links`, behind the admin router's authorizer. Updates and deletes need `If-Match`; a
  `PUT` without it creates. Every change is validated as a whole against the bundle as it would
  be after the change; an invalid one is refused with every problem listed and nothing is
  stored. A write is published before the response is sent; other processes see it within
  `brands.revision_check_interval` (1 s by default).
- **Adding an endpoint**: a new endpoint is left out of the published bundle (with an
  `endpoint-unreferenced` warning) until a brand's portal or `extra_endpoints` references it, so
  add the endpoint first, then the brand or portal that uses it.
- **Status**: only `active` brands and endpoints are published by default
  (`brands.published_statuses`). Leaving an endpoint out also removes it from every portal.
  Switching off a linked served endpoint, or deactivating the brand a link names, is refused
  until the link is changed or removed.

### Hierarchy rules

- A brand references a parent with `part_of`. An affiliate without portals gets its user access
  from its parent, which must have portals; the chain of "access provided by" links may not be
  deeper than two (`access-provider-missing`).
- A brand with no portals and no parent is allowed only as a parent of other brands.
- Parents must be in the same bundle, published, and must not form a cycle.
- Portal endpoints always appear in `Organization.endpoint` (uab-1 holds by construction).

### Discovery

For a served FHIR endpoint with a discovery link (`/brand-links` or `links` in the seed),
discovery advertises `user_access_brand_bundle` as the bundle's absolute address and
`user_access_brand_identifier` as the link's identifier. The identifier must match exactly one
published brand; it is required when the bundle has more than one brand. While no valid
publication exists, linked endpoints omit both fields.

A bundle published **outside** fracm needs no link: set `user_access_brand_bundle` and
`user_access_brand_identifier` on the {py:class}`~fracm.config.FhirEndpointSettings`, and
discovery advertises them unchanged (an endpoint cannot have both).

### Caching and CORS

Bundles are served at `{brands.base_url}/{id}.json` with `Access-Control-Allow-Origin: *`, a
weak `ETag` (`If-None-Match` gives 304), `Cache-Control: public, max-age=<brands.max_age>`
(default `discovery_max_age`) and gzip when accepted. The body, `ETag` and `Bundle.timestamp`
depend only on the stored data and settings, so they are identical across restarts and
processes. See {doc}`../conformance/deviations` for the cases where the `ETag` changes without
the timestamp, and the reverse.

### Mounting a bundle elsewhere

A bundle whose `url` lies outside `brands.base_url`, for example under its FHIR base URL, is
not served by {py:func}`~fracm.brands.brand_bundle_router`. Mount it explicitly:

```{code-block} python
:class: fragment
:caption: Not executed here: needs a running publisher

app.include_router(
    brand_bundle_route(publisher, "good-health", path="/fhir/r4/brands.json")
)
```

## Security considerations

- Bundles are public by design. Credentials sent with a request are ignored, and
  `Access-Control-Allow-Credentials` is never sent.
- Every URL in a bundle must be absolute `https` (loopback `http` only with
  `allow_http_loopback`); logos may also be `data:image/svg+xml` or `data:image/png` URLs.
  fracm does not host logo files.
- Admin bodies are limited to 256 KB. Brand values never appear in logs, events or exception
  messages: issues carry a rule code and a JSON pointer only.
- Invalid stored data never reaches readers: the last valid bundle stays published, and sign-in
  and tokens keep working if there is none (bundles then answer 503).

## Specification references

- {spec}`brands.html`

## Next steps

- {doc}`discovery`: the rest of the discovery document.
- {doc}`../reference/protocols`: implementing {py:class}`~fracm.brands.BrandStore`.
