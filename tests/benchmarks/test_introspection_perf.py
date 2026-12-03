"""SC-003: introspection latency (-m benchmark).

SC-003 asks for p95 < 50 ms under 200 concurrent requests. It is measured against a real
deployment shape (decision of 2026-12-03): uvicorn with several worker processes over
PostgreSQL, driven over HTTP by a multi-process load generator (:mod:`tests.benchmarks.load`).
That test starts processes and needs a host where the load generator does not compete with the
server for CPU, so it runs only with ``FRACM_BENCH_SC003=1``. It also reports ``/jwks`` (no
database) under the same load as a baseline for the harness itself.

The latency a single request sees is asserted on both backends in every benchmark run.
"""

from __future__ import annotations

import json
import os
import socket
import statistics
import subprocess
import sys
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import TYPE_CHECKING
from uuid import uuid4

import anyio
import httpx
import pytest

from fracm.clients import ClientService
from fracm.keys import StaticKeyProvider
from fracm.resource_servers import ResourceServerDraft, ResourceServerService
from fracm.scopes import parse_scopes
from fracm.storage import InMemorySessionProvider
from fracm.tokens import TokenService
from tests.benchmarks.load import LoadResult, run_load
from tests.e2e.app import build_app
from tests.support.clients import AUTH, FAST_HASHER, R4, backend_draft, registry_settings
from tests.support.keys import rsa_key

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, Iterator

    from pydantic import JsonValue

    from fracm.storage import SessionProvider
    from tests.support.postgres import PostgresServer

pytestmark = pytest.mark.benchmark
CONCURRENCY = 200
SETTINGS = registry_settings(introspection_endpoint=f"{AUTH}/introspect")
ROOT = Path(__file__).resolve().parents[2]


class Bench:
    """A server with one resource server and many active backend tokens."""

    def __init__(self, http: httpx.AsyncClient, tokens: list[str], credential: str) -> None:
        self.http = http
        self.tokens = tokens
        self.headers = {"Authorization": f"Bearer {credential}"}

    async def introspect(self, token: str) -> float:
        start = time.perf_counter()
        response = await self.http.post("/introspect", data={"token": token}, headers=self.headers)
        elapsed = time.perf_counter() - start
        assert response.json()["active"] is True
        return elapsed

    async def sequential_p95(self) -> float:
        latencies = [await self.introspect(t) for t in self.tokens[:CONCURRENCY]]
        return statistics.quantiles(latencies, n=20)[18]


@asynccontextmanager
async def _bench(sessions: SessionProvider, client_id: str) -> AsyncGenerator[Bench]:
    server = await build_app(sessions, settings=SETTINGS, register_client=False)
    client, _ = await server.server.clients.create(backend_draft(client_id=client_id), actor=None)
    assert server.server.resource_servers is not None
    registry = server.server.resource_servers
    fhir = await registry.register(ResourceServerDraft(client_id, frozenset({R4})))
    scopes = parse_scopes("system/Observation.rs")
    tokens = [
        (await server.server.tokens.issue_for_client(client, aud=R4, scopes=scopes)).access_token
        for _ in range(CONCURRENCY + 1)
    ]
    transport = httpx.ASGITransport(server.app)
    try:
        async with httpx.AsyncClient(transport=transport, base_url=AUTH) as http:
            bench = Bench(http, tokens[1:], fhir.credential)
            await bench.introspect(tokens[0])  # warm-up: caches the verification key set
            yield bench
    finally:
        await registry.delete(fhir.resource_server.id)


@asynccontextmanager
async def _postgres(server: PostgresServer) -> AsyncGenerator[Bench]:
    """A benchmark on its own engine.

    No async fixture is used: the session-scoped async engine pool would keep anyio's test runner
    alive and break benchmarks that call ``anyio.run`` themselves.
    """
    from fracm.db import create_engine, session_provider, upgrade  # noqa: PLC0415
    from fracm.db import tables as t  # noqa: PLC0415

    engine = create_engine(server.url())
    await upgrade(engine)
    client_id = f"perf-{uuid4().hex[:8]}"
    try:
        async with _bench(session_provider(engine), client_id) as bench:
            yield bench
    finally:
        async with engine.begin() as connection:
            tokens = t.access_token
            await connection.execute(tokens.delete().where(tokens.c.client_id == client_id))
            await connection.execute(t.client.delete().where(t.client.c.client_id == client_id))
        await engine.dispose()


def _report(label: str, p95: float) -> None:
    print(f"\nintrospection p95 ({label}): {p95 * 1000:.1f} ms")


@pytest.mark.anyio
async def test_request_latency_memory() -> None:
    async with _bench(InMemorySessionProvider(), "svc") as memory:
        p95 = await memory.sequential_p95()
    _report("memory, sequential", p95)
    assert p95 < 0.050


@pytest.mark.anyio
@pytest.mark.postgres
async def test_request_latency_postgres(postgres_server: PostgresServer) -> None:
    async with _postgres(postgres_server) as postgres:
        p95 = await postgres.sequential_p95()
    _report("PostgreSQL, sequential", p95)
    assert p95 < 0.050


# --- SC-003: 200 concurrent requests against uvicorn workers (opt-in) ---------------------------

ROUNDS = 5
WORKERS = int(os.environ.get("FRACM_BENCH_WORKERS", str(max(2, (os.cpu_count() or 4) // 2))))
CLIENT_PROCESSES = int(os.environ.get("FRACM_BENCH_CLIENTS", "4"))
DB_CONNECTIONS = 80
"""Spread over the workers; stays below PostgreSQL's default ``max_connections`` (100)."""


@pytest.fixture
def seeded(postgres_server: PostgresServer) -> Iterator[tuple[str, str, list[str]]]:
    """Yield the database URL, a resource-server credential and enough active tokens."""
    from fracm.db import create_engine, session_provider, upgrade  # noqa: PLC0415
    from fracm.db import tables as t  # noqa: PLC0415

    url = postgres_server.url()
    jwk = dict(rsa_key("sc003").as_dict(private=True))
    client_id = f"sc003-{uuid4().hex[:8]}"
    rs_id = ""

    async def seed() -> tuple[str, list[str]]:
        nonlocal rs_id
        engine = create_engine(url)
        await upgrade(engine)
        sessions = session_provider(engine)
        clients = ClientService(settings=SETTINGS, sessions=sessions, hasher=FAST_HASHER)
        client, _ = await clients.create(backend_draft(client_id=client_id), actor=None)
        registry = ResourceServerService(settings=SETTINGS, sessions=sessions)
        fhir = await registry.register(ResourceServerDraft(client_id, frozenset({R4})))
        rs_id = fhir.resource_server.id
        tokens = TokenService(settings=SETTINGS, keys=StaticKeyProvider(jwk), sessions=sessions)
        scopes = parse_scopes("system/Observation.rs")
        issued = [
            (await tokens.issue_for_client(client, aud=R4, scopes=scopes)).access_token
            for _ in range(CONCURRENCY * (ROUNDS + 1))
        ]
        await engine.dispose()
        return fhir.credential, issued

    async def clean() -> None:
        engine = create_engine(url)
        async with engine.begin() as connection:
            tokens = t.access_token
            await connection.execute(tokens.delete().where(tokens.c.client_id == client_id))
            await connection.execute(t.client.delete().where(t.client.c.client_id == client_id))
            servers = t.resource_server
            await connection.execute(servers.delete().where(servers.c.id == rs_id))
        await engine.dispose()

    credential, tokens = anyio.run(seed)
    os.environ["FRACM_BENCH_SIGNING_JWK"] = json.dumps(jwk)
    try:
        yield url, credential, tokens
    finally:
        os.environ.pop("FRACM_BENCH_SIGNING_JWK", None)
        anyio.run(clean)


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


@pytest.fixture
def workers(seeded: tuple[str, str, list[str]]) -> Iterator[str]:
    """Run ``tests.benchmarks.introspection_app`` under uvicorn workers; yield its base URL."""
    url, _, _ = seeded
    port = _free_port()
    env = {
        **os.environ,
        "FRACM_BENCH_DATABASE_URL": url,
        "FRACM_BENCH_POOL_SIZE": str(DB_CONNECTIONS // WORKERS),
        "PYTHONPATH": str(ROOT),
    }
    command = [
        sys.executable,
        "-m",
        "uvicorn",
        "tests.benchmarks.introspection_app:create_app",
        "--factory",
        "--workers",
        str(WORKERS),
        "--port",
        str(port),
        "--backlog",
        "2048",
        "--log-level",
        "warning",
        "--no-access-log",
    ]
    server = subprocess.Popen(command, env=env, cwd=ROOT)  # noqa: S603
    base = f"http://127.0.0.1:{port}"
    try:
        for _ in range(150):
            try:
                if httpx.get(f"{base}/jwks").status_code == 200:
                    break
            except httpx.TransportError:
                time.sleep(0.2)
        else:  # pragma: no cover - only when uvicorn fails to start
            pytest.fail("uvicorn did not start")
        yield base
    finally:
        server.terminate()
        server.wait(timeout=30)


@pytest.mark.skipif(
    os.environ.get("FRACM_BENCH_SC003") != "1",
    reason="starts uvicorn workers and load processes; run with FRACM_BENCH_SC003=1 on a host "
    "where the load generator does not share CPUs with the server",
)
@pytest.mark.postgres
def test_sc003_200_concurrent_requests_to_uvicorn_workers(
    seeded: tuple[str, str, list[str]], workers: str
) -> None:
    _, credential, tokens = seeded

    def load(path: str) -> LoadResult:
        return run_load(
            workers,
            credential,
            tokens,
            total=CONCURRENCY,
            processes=CLIENT_PROCESSES,
            rounds=ROUNDS,
            path=path,
        )

    baseline = load("/jwks")
    result = load("/introspect")
    report: dict[str, JsonValue] = {
        "workers": WORKERS,
        "client_processes": CLIENT_PROCESSES,
        "requests": len(result.latencies),
        "introspection_p50_ms": round(result.p50 * 1000, 1),
        "introspection_p95_ms": round(result.p95 * 1000, 1),
        "jwks_baseline_p95_ms": round(baseline.p95 * 1000, 1),
    }
    print(f"\nSC-003 {json.dumps(report)}")
    assert result.p95 < 0.050, report
