"""SC-006 for feature 008: a 1,000-brand, 1,000-endpoint bundle (-m benchmark).

p95 of a full GET must stay under 1 s and of a 304 under 100 ms, without rebuilding the bundle
per request; one publication of such a store must take under 2 s (plan Performance Goals). The
per-request revision check runs at its default interval, so it is included.
"""

from __future__ import annotations

import statistics
import time
from typing import TYPE_CHECKING

import httpx
import pytest
from fastapi import FastAPI

from fracm.brands import (
    Brand,
    BrandEndpoint,
    Identifier,
    InMemoryBrandStore,
    Portal,
    PutBrand,
    PutBundle,
    PutEndpoint,
    brand_bundle_router,
)
from tests.support.brands import BrandWorld, a_bundle, brand_settings

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

pytestmark = [pytest.mark.benchmark, pytest.mark.anyio]
SIZE = 1_000
SAMPLES = 100


async def _p95(action: Callable[[], Awaitable[httpx.Response]], status: int) -> float:
    latencies: list[float] = []
    for _ in range(SAMPLES):
        start = time.perf_counter()
        response = await action()
        latencies.append(time.perf_counter() - start)
        assert response.status_code == status
    return statistics.quantiles(latencies, n=20)[18]


async def test_large_bundle_latency() -> None:
    store = InMemoryBrandStore()
    changes: list[object] = [PutBundle(a_bundle())]
    for n in range(SIZE):
        changes.append(
            PutEndpoint(
                BrandEndpoint(
                    "good-health",
                    f"e{n}",
                    (f"https://dev{n}.example.org",),
                    address=f"https://peer{n}.example.org/fhir",
                    fhir_versions=("4.0.1",),
                    name=f"Endpoint {n}",
                )
            )
        )
        changes.append(
            PutBrand(
                Brand(
                    "good-health",
                    f"b{n}",
                    f"Brand {n}",
                    f"https://www.brand{n}.example.org",
                    identifiers=(Identifier(f"https://brand{n}.example.org", "urn:ietf:rfc:3986"),),
                    portals=(
                        Portal((f"e{n}",), name=f"Portal {n}", url=f"https://p{n}.example.org"),
                    ),
                )
            )
        )
    world = BrandWorld(settings=brand_settings(seed={}), store=store)
    await store.commit(changes, expected_revision=0, now=world.clock.now())  # type: ignore[arg-type]
    start = time.perf_counter()
    assert await world.publisher.refresh()
    publish = time.perf_counter() - start
    app = FastAPI()
    app.include_router(brand_bundle_router(world.publisher))
    transport = httpx.ASGITransport(app)
    async with httpx.AsyncClient(transport=transport, base_url="https://ehr.example.org") as http:
        path = "/brands/good-health.json"
        etag = world.publisher.snapshot.bundles["good-health"].etag
        full = await _p95(lambda: http.get(path), 200)
        cached = await _p95(lambda: http.get(path, headers={"If-None-Match": etag}), 304)
    size = len(world.publisher.snapshot.bundles["good-health"].body)
    print(
        f"\nbrands: {size} bytes; publish {publish * 1000:.0f} ms; "
        f"GET p95 {full * 1000:.1f} ms; 304 p95 {cached * 1000:.1f} ms"
    )
    assert publish < 2.0
    assert full < 1.0
    assert cached < 0.1
