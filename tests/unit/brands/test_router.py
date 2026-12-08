"""Public Brand Bundle HTTP behaviour (feature 008 T015, T029, T043).

See contracts/http-behaviour.md §1.
"""

from __future__ import annotations

import gzip
import json
from dataclasses import replace
from typing import TYPE_CHECKING, Any

import httpx
import pytest
from fastapi import FastAPI

from fracm.brands import PutBrand, PutBundle, brand_bundle_route, brand_bundle_router
from fracm.brands.router import accepts_gzip
from tests.support.brands import BrandWorld, a_bundle, brand_settings

if TYPE_CHECKING:
    from fastapi import APIRouter

pytestmark = pytest.mark.anyio
PATH = "/brands/good-health.json"


def client(*routers: APIRouter) -> httpx.AsyncClient:
    app = FastAPI()
    for router in routers:
        app.include_router(router)
    return httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="https://ehr.example.org")


async def world_client(**settings: Any) -> tuple[BrandWorld, httpx.AsyncClient]:
    world = await BrandWorld(settings=brand_settings(**settings)).seeded()
    return world, client(brand_bundle_router(world.publisher))


@pytest.mark.smart("SMART-BRANDS-04")
async def test_get_is_public_with_cors() -> None:
    world, http = await world_client()
    async with http:
        response = await http.get(PATH)
        with_credentials = await http.get(
            PATH, headers={"Authorization": "Bearer x", "Cookie": "session=y"}
        )
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/fhir+json"
    assert response.headers["access-control-allow-origin"] == "*"
    assert response.headers["access-control-expose-headers"] == "ETag"
    assert "access-control-allow-credentials" not in response.headers
    assert response.content == world.publisher.snapshot.bundles["good-health"].body
    assert with_credentials.content == response.content
    assert with_credentials.headers["etag"] == response.headers["etag"]


@pytest.mark.smart("SMART-BRANDS-04")
async def test_preflight() -> None:
    _, http = await world_client()
    async with http:
        response = await http.options(
            PATH,
            headers={"Origin": "https://app.example.org", "Access-Control-Request-Method": "GET"},
        )
    assert response.status_code == 204
    assert response.headers["access-control-allow-origin"] == "*"
    assert response.headers["access-control-allow-methods"] == "GET, HEAD"
    assert response.headers["access-control-allow-headers"] == (
        "Accept, Accept-Encoding, If-None-Match"
    )
    assert response.headers["access-control-max-age"] == "86400"


async def test_unknown_bundle_other_methods_and_foreign_urls() -> None:
    world, http = await world_client()
    data = await world.store.load()
    elsewhere = a_bundle("elsewhere", url="https://fhir.example.org/r4/brands.json")
    await world.store.commit(
        [PutBundle(elsewhere)], expected_revision=data.revision, now=world.clock.now()
    )
    await world.publisher.refresh()
    async with http:
        missing = await http.get("/brands/nope.json")
        foreign = await http.get("/brands/elsewhere.json")
        for method in ("POST", "PUT", "DELETE", "PATCH"):
            assert (await http.request(method, PATH)).status_code == 405
    assert missing.status_code == 404
    assert missing.headers["content-type"] == "application/fhir+json"
    assert missing.json() == {
        "resourceType": "OperationOutcome",
        "issue": [
            {
                "severity": "error",
                "code": "not-found",
                "diagnostics": "no brand bundle at this address",
            }
        ],
    }
    assert foreign.status_code == 404


async def test_unavailable_before_the_first_publication() -> None:
    world = BrandWorld()
    await world.service.seed_if_empty(world.settings.brands.seed)
    data = await world.store.load()
    broken = replace(data.brands[0], name="")
    await world.store.commit(
        [PutBrand(broken, broken.version)], expected_revision=data.revision, now=world.clock.now()
    )
    async with client(brand_bundle_router(world.publisher)) as http:
        response = await http.get(PATH)
    assert response.status_code == 503
    assert response.json()["issue"][0]["code"] == "transient"


@pytest.mark.smart("SMART-BRANDS-05")
async def test_weak_etag_and_304() -> None:
    world, http = await world_client(max_age=120)
    etag = world.publisher.snapshot.bundles["good-health"].etag
    async with http:
        full = await http.get(PATH)
        for header in (etag, etag.removeprefix("W/"), f'"other", {etag}', "*"):
            cached = await http.get(PATH, headers={"If-None-Match": header})
            assert cached.status_code == 304
            assert cached.content == b""
            assert cached.headers["etag"] == etag
            assert cached.headers["cache-control"] == "public, max-age=120"
            assert cached.headers["access-control-allow-origin"] == "*"
        stale = await http.get(PATH, headers={"If-None-Match": '"stale"'})
    assert full.headers["etag"] == etag
    assert etag.startswith('W/"')
    assert full.headers["cache-control"] == "public, max-age=120"
    assert full.headers["vary"] == "Accept-Encoding"
    assert stale.status_code == 200


async def test_max_age_defaults_to_discovery() -> None:
    _, http = await world_client()
    async with http:
        response = await http.get(PATH)
    assert response.headers["cache-control"] == "public, max-age=3600"


async def test_gzip_and_head() -> None:
    world, http = await world_client()
    published = world.publisher.snapshot.bundles["good-health"]
    async with http:
        zipped = await http.get(PATH, headers={"Accept-Encoding": "gzip"})
        plain = await http.get(PATH, headers={"Accept-Encoding": "gzip;q=0"})
        head = await http.head(PATH, headers={"Accept-Encoding": "identity"})
    assert zipped.headers["content-encoding"] == "gzip"
    assert zipped.content == published.body  # httpx decompresses
    assert "content-encoding" not in plain.headers
    assert head.status_code == 200
    assert head.content == b""
    assert head.headers["etag"] == published.etag
    assert head.headers["content-length"] == str(len(published.body))
    assert gzip.decompress(published.gzip_body) == published.body


@pytest.mark.parametrize(
    ("header", "accepted"),
    [
        (None, False),
        ("", False),
        ("gzip", True),
        ("br, gzip;q=0.5", True),
        ("gzip;q=0", False),
        ("gzip;q=bad", False),
        ("*", True),
        ("*;q=0", False),
        ("identity", False),
        ("GZIP; q=1", True),
        ("deflate;level=1", False),
    ],
)
def test_accept_encoding(header: str | None, accepted: bool) -> None:
    assert accepts_gzip(header) is accepted


async def test_explicit_mount_under_a_fhir_base() -> None:
    world = await BrandWorld().seeded()
    data = await world.store.load()
    url = "https://ehr.example.org/fhir/r4/brands.json"
    moved = a_bundle(url=url)
    await world.store.commit(
        [PutBundle(moved, data.bundles[0].version)],
        expected_revision=data.revision,
        now=world.clock.now(),
    )
    await world.publisher.refresh()
    routers = (
        brand_bundle_router(world.publisher),
        brand_bundle_route(world.publisher, "good-health", path="/fhir/r4/brands.json"),
    )
    async with client(*routers) as http:
        mounted = await http.get("/fhir/r4/brands.json")
        default = await http.get(PATH)
        preflight = await http.options("/fhir/r4/brands.json")
    assert mounted.status_code == 200
    assert json.loads(mounted.content)["id"] == "good-health"
    assert default.status_code == 404
    assert preflight.status_code == 204
