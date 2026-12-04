# Quickstart validation: User-Access Brands (008)

These scenarios show the feature working end to end. Each maps to automated tests (paths in
plan.md). Request and response shapes are in [contracts/](contracts/), and rules are in
[data-model.md](data-model.md) §3.

## Prerequisites

- `uv sync` (dev group, which includes `fhir.resources` for validation).
- Docker, for the PostgreSQL tests (testcontainers).
- `uv run alembic upgrade head` reaches revision `0008` (or `python -m fracm.db upgrade`).

## Scenario 1: publish one brand (US1, SC-001)

1. Configure `AuthorizationServerSettings` with:
   - one endpoint `https://ehr.example.org/fhir/r4` (R4);
   - `brands.enabled = true` and `brands.base_url = "https://ehr.example.org/brands"`;
   - a `brands.seed` with bundle `good-health`, brand `gh` (one portal → endpoint `gh-r4` served
     from that base URL) and a link for the endpoint.
2. Build the app with `smart_server(..., brand_store=InMemoryBrandStore())` (see
   `examples/brands_server.py`) and start it.
3. `curl -i https://ehr.example.org/brands/good-health.json`. Expect:
   - 200, `application/fhir+json`, a weak `ETag` and `Access-Control-Allow-Origin: *`;
   - a body like contracts/http-behaviour.md §1;
   - an Endpoint `address` equal to the configured base URL and `valueCode` `4.0.1`.
4. Validate the body: `uv run pytest tests/conformance/test_brands_conformance.py -k profile`.
   This parses the body with `fhir.resources.R4B` and checks the profile invariants.

## Scenario 2: discovery agrees (US2)

1. `curl https://ehr.example.org/fhir/r4/.well-known/smart-configuration`. Expect
   `user_access_brand_bundle = https://ehr.example.org/brands/good-health.json` and
   `user_access_brand_identifier` equal to the brand's identifier.
2. Change the seed so that the link identifier matches no brand, then build the settings.
   Expect a `ConfigurationError` that lists `brands.seed … link-identifier-unmatched`.
3. Add a second brand without changing the link identifier to null, then build the settings.
   Expect `link-identifier-required` when the link has no identifier.

## Scenario 3: caching (US3)

1. Request the bundle and keep its `ETag`. Repeat the request with `If-None-Match: <etag>`.
   Expect 304 with no body.
2. Repeat the request with `Accept-Encoding: gzip`. Expect `Content-Encoding: gzip` and a body
   that decompresses to the same bytes.
3. Restart the server with the same store contents (PostgreSQL). Expect the same `ETag` and
   `timestamp`.

## Scenario 4: hierarchy and versions (US4)

Load the fixture `tests/conformance/fixtures/brands/example2_seed.json`. It is the IG example 2
(Example Health with two affiliates and R2 and R4 endpoints) entered as fracm data. Then:

- Expect the published bundle to equal `Bundle-example2.json` after normalisation (golden test).
- Point an affiliate's `part_of` to another affiliate that has no portals. Expect
  `access-provider-missing`.
- Set an endpoint to `off`. Expect it to be gone from the bundle and from every portal. A portal
  left without endpoints is dropped, with a warning.

## Scenario 5: admin management (US5)

Use an admin token for the test authorizer.

1. `POST /admin/brand-bundles/good-health/brands` with a new clinic brand whose `part_of` is
   `gh`. Expect 201 and an `ETag`. The public bundle immediately includes it, with a new `ETag`
   and `timestamp`.
2. `PUT` the brand with a stale `If-Match`. Expect 412. Send it without `If-Match`. Expect 412.
3. `DELETE /admin/brand-bundles/good-health/endpoints/gh-r4` while the link and a portal use it.
   Expect 422 with `reference-unknown` and `link-endpoint-absent`; the store is unchanged.
4. Call any brand route without admin credentials. Expect 401.
5. Restart with a seed that differs from the store. Expect one WARNING, "brand seed ignored",
   and the store unchanged.

## Scenario 6: integrator store failure (US5, SC-007)

Use a test store whose data is changed directly to break a rule, such as a duplicate
identifier. Run `publisher.refresh()`. Expect:

- it returns False;
- a `BrandPublicationFailed` event with codes only;
- the public bundle unchanged (same `ETag`).

## Commands

```bash
uv run pytest tests/unit/brands tests/unit/discovery tests/http -q
uv run pytest tests/contract/test_brand_store.py -q        # memory + PostgreSQL
uv run pytest tests/conformance/test_brands_conformance.py tests/e2e/test_brands.py -q
uv run pytest tests/benchmarks/test_brands_perf.py -q      # SC-006
uv run python tools/traceability.py --check                 # SC-003
make -C docs html doctest                                   # guide + doctests (FR-033)
```
