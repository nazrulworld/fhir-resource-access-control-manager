"""A multi-process HTTP load generator for the SC-003 benchmark.

One Python process cannot keep 200 requests in flight without its own CPU time becoming part of
the measured latency, so the load is split over several processes. Each process opens its
keep-alive connections in small batches first (opening 200 at once overflows the listen queue
on macOS, where ``kern.ipc.somaxconn`` is 128, and the retransmitted SYNs would add seconds),
then all processes fire their share at the same moment, once per round.
"""

from __future__ import annotations

import asyncio
import multiprocessing
import statistics
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING

import httpx

if TYPE_CHECKING:
    from multiprocessing.queues import Queue
    from multiprocessing.synchronize import Barrier

WARM_BATCH = 10


@dataclass(frozen=True, slots=True)
class LoadResult:
    """Latencies of every measured request, in seconds."""

    latencies: list[float]

    @property
    def p50(self) -> float:
        """The median latency."""
        return statistics.median(self.latencies)

    @property
    def p95(self) -> float:
        """The 95th percentile latency."""
        return statistics.quantiles(self.latencies, n=20)[18]


async def _run(
    base_url: str,
    credential: str,
    tokens: list[str],
    concurrency: int,
    rounds: int,
    barrier: Barrier,
    *,
    path: str,
) -> list[float]:
    headers = {"Authorization": f"Bearer {credential}"}
    limits = httpx.Limits(max_connections=concurrency, max_keepalive_connections=concurrency)
    async with httpx.AsyncClient(base_url=base_url, limits=limits, timeout=60) as http:

        async def call(token: str) -> float:
            start = time.perf_counter()
            if path == "/jwks":
                response = await http.get(path)
                assert response.status_code == 200
            else:
                response = await http.post(path, data={"token": token}, headers=headers)
                assert response.json()["active"] is True
            return time.perf_counter() - start

        gate = asyncio.Semaphore(WARM_BATCH)

        async def warm(token: str) -> None:
            async with gate:
                await call(token)

        await asyncio.gather(*(warm(t) for t in tokens[:concurrency]))
        latencies: list[float] = []
        loop = asyncio.get_running_loop()
        for index in range(1, rounds + 1):
            await loop.run_in_executor(None, barrier.wait)
            batch = tokens[concurrency * index : concurrency * (index + 1)]
            latencies += await asyncio.gather(*(call(t) for t in batch))
        return latencies


def _client(
    base_url: str,
    credential: str,
    tokens: list[str],
    concurrency: int,
    rounds: int,
    barrier: Barrier,
    results: Queue[list[float]],
    path: str,
) -> None:
    results.put(
        asyncio.run(_run(base_url, credential, tokens, concurrency, rounds, barrier, path=path))
    )


def run_load(
    base_url: str,
    credential: str,
    tokens: list[str],
    *,
    total: int,
    processes: int,
    rounds: int,
    path: str = "/introspect",
) -> LoadResult:
    """Keep ``total`` requests in flight per round, spread over ``processes`` processes.

    ``tokens`` must hold at least ``total * (rounds + 1)`` distinct active tokens: one round warms
    the connections up and is not measured.
    """
    per_process = total // processes
    context = multiprocessing.get_context("spawn")
    barrier = context.Barrier(processes)
    results: Queue[list[float]] = context.Queue()
    workers = [
        context.Process(
            target=_client,
            args=(
                base_url,
                credential,
                tokens[i::processes],
                per_process,
                rounds,
                barrier,
                results,
                path,
            ),
        )
        for i in range(processes)
    ]
    for worker in workers:
        worker.start()
    latencies = [value for _ in workers for value in results.get(timeout=300)]
    for worker in workers:
        worker.join()
    return LoadResult(latencies)
