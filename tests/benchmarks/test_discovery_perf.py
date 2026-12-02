"""SC-006: discovery p95 < 50 ms with 200 concurrent requests (run with -m benchmark)."""

# pytest-benchmark ships incomplete type information for its fixture and stats objects.
# pyright: reportUnknownMemberType=false, reportUnknownVariableType=false
# pyright: reportUnknownArgumentType=false, reportOperatorIssue=false

from __future__ import annotations

import statistics
import time
from typing import TYPE_CHECKING

import anyio
import httpx
import pytest
from fastapi import FastAPI

from fracm.discovery import build_smart_configuration, discovery_router
from tests.support.settings_factory import full_featured

if TYPE_CHECKING:
    from pytest_benchmark.fixture import BenchmarkFixture

pytestmark = pytest.mark.benchmark


def test_build_document(benchmark: BenchmarkFixture) -> None:
    settings = full_featured()
    benchmark(lambda: build_smart_configuration(settings, settings.endpoints[0]))


@pytest.mark.anyio
async def test_p95_under_200_concurrent_requests() -> None:
    app = FastAPI()
    app.include_router(discovery_router(full_featured()))
    latencies: list[float] = []
    transport = httpx.ASGITransport(app)
    async with httpx.AsyncClient(transport=transport, base_url="https://ehr.example.org") as http:
        await http.get("/fhir/.well-known/smart-configuration")  # warm-up

        async def one() -> None:
            start = time.perf_counter()
            response = await http.get("/fhir/.well-known/smart-configuration")
            latencies.append(time.perf_counter() - start)
            assert response.status_code == 200

        async with anyio.create_task_group() as group:
            for _ in range(200):
                group.start_soon(one)
    p95 = statistics.quantiles(latencies, n=100)[94]
    print(f"discovery p95={p95 * 1000:.1f} ms over {len(latencies)} concurrent requests")
    assert p95 < 0.050
