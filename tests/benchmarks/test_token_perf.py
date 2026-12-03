"""SC-005: token endpoint p95 < 100 ms at 100 concurrent code exchanges (-m benchmark)."""

# pytest-benchmark ships incomplete type information for its fixture and stats objects.
# pyright: reportUnknownMemberType=false, reportUnknownVariableType=false
# pyright: reportUnknownArgumentType=false

from __future__ import annotations

import statistics
import time
from datetime import UTC, datetime
from typing import TYPE_CHECKING

import anyio
import httpx
import pytest

from fracm.authz import AuthorizationRequest
from fracm.scopes import parse_scopes
from fracm.storage import InMemorySessionProvider
from fracm.storage.records import AuthSession
from fracm.tokens import GrantContext, mint_access_token
from tests.e2e.app import build_app
from tests.support.authz import CHALLENGE, KEYS, VERIFIER
from tests.support.clients import AUTH, R4, REDIRECT

if TYPE_CHECKING:
    from pytest_benchmark.fixture import BenchmarkFixture

pytestmark = pytest.mark.benchmark
CONCURRENCY = 100


def test_mint_access_token(benchmark: BenchmarkFixture) -> None:
    now = datetime.now(UTC)

    def mint() -> None:
        anyio.run(
            lambda: mint_access_token(
                KEYS,
                issuer=AUTH,
                subject="u",
                audience=R4,
                client_id="app",
                scope="patient/*.rs",
                issued_at=now,
                lifetime=3600,
            )
        )

    benchmark(mint)


@pytest.mark.anyio
async def test_p95_code_exchange_under_100_concurrent_requests() -> None:
    from uuid import uuid4  # noqa: PLC0415

    server = await build_app(InMemorySessionProvider())
    authz = server.server.authz
    now = authz.clock.now()
    session = AuthSession(uuid4(), b"d", "alice", now, ("pwd",), now, now, now, now)
    request = AuthorizationRequest(
        client_id="app",
        redirect_uri=REDIRECT,
        state="s",
        aud=R4,
        scope="launch/patient patient/*.rs openid fhirUser",
        code_challenge=CHALLENGE,
        nonce="n",
    )
    scopes = parse_scopes(request.scope)
    codes = [
        (await authz.codes.issue(request, session=session, scopes=scopes, context=GrantContext()))[
            0
        ]
        for _ in range(CONCURRENCY + 1)
    ]
    latencies: list[float] = []
    transport = httpx.ASGITransport(server.app)
    async with httpx.AsyncClient(transport=transport, base_url=AUTH) as http:

        async def exchange(code: str, *, record: bool = True) -> None:
            start = time.perf_counter()
            response = await http.post(
                "/token",
                data={
                    "grant_type": "authorization_code",
                    "code": code,
                    "redirect_uri": REDIRECT,
                    "code_verifier": VERIFIER,
                    "client_id": "app",
                },
            )
            assert response.status_code == 200, response.text
            if record:
                latencies.append(time.perf_counter() - start)

        await exchange(codes.pop(), record=False)  # warm-up
        async with anyio.create_task_group() as group:
            for code in codes:
                group.start_soon(exchange, code)
    p95 = statistics.quantiles(latencies, n=20)[18]
    assert len(latencies) == CONCURRENCY
    assert p95 < 0.100, f"p95 = {p95 * 1000:.1f} ms"
