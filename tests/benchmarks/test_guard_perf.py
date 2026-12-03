"""SC-005: the guard adds < 5 ms to an allowed request at the 95th percentile (-m benchmark).

Measured sequentially: the same read is sent through ``GuardMiddleware`` and straight to the
reference FHIR server, and the p95 latencies are compared. No async fixtures are used (see the
feature 004 implementation notes: they keep anyio's runner alive across benchmarks).
"""

from __future__ import annotations

import statistics
import time
from typing import TYPE_CHECKING

import httpx
import pytest

from fracm.guard import Guard, GuardMiddleware, InProcessValidator, LocalJwtValidator
from fracm.guard.testing import ReferenceFhirServer
from tests.support.authz import KEYS
from tests.support.guard import SEED, endpoint, guard_settings, token_factory

if TYPE_CHECKING:
    from fracm.guard import TokenValidator
    from fracm.guard.types import ASGIApp
    from tests.support.guard import TokenFactory

pytestmark = [pytest.mark.benchmark, pytest.mark.anyio]
REQUESTS = 300
PATH = "/r4/Observation/o1"


async def _p95(app: ASGIApp, headers: dict[str, str]) -> float:
    latencies: list[float] = []
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app), base_url="https://ehr.example.org"
    ) as http:
        for _ in range(20):  # warm-up
            await http.get(PATH, headers=headers)
        for _ in range(REQUESTS):
            start = time.perf_counter()
            response = await http.get(PATH, headers=headers)
            latencies.append(time.perf_counter() - start)
            assert response.status_code == 200
    return statistics.quantiles(latencies, n=20)[18]


async def _overhead(f: TokenFactory, validator: TokenValidator) -> float:
    server = ReferenceFhirServer(endpoint=endpoint())
    server.seed(SEED)
    guard = Guard(settings=guard_settings(), validator=validator, clock=f.clock)
    guarded = GuardMiddleware(server, guard=guard, capabilities=server.capabilities)
    token = await f.user("patient/*.rs", patient="p1")
    plain = await _p95(server, {})
    with_guard = await _p95(guarded, {"Authorization": f"Bearer {token}"})
    return with_guard - plain


async def test_overhead_in_process_validation() -> None:
    f = await token_factory()
    overhead = await _overhead(f, InProcessValidator(f.inspector, clock=f.clock))
    print(f"\nguard overhead p95 (in-process validation): {overhead * 1000:.2f} ms")
    assert overhead < 0.005


async def test_overhead_local_jwt_validation() -> None:
    f = await token_factory()
    validator = LocalJwtValidator(
        settings=guard_settings(validation="local-jwt"), keys=KEYS, clock=f.clock
    )
    overhead = await _overhead(f, validator)
    print(f"\nguard overhead p95 (local JWT validation): {overhead * 1000:.2f} ms")
    assert overhead < 0.005
