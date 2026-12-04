"""SC-005 for feature 006: App State p95 < 50 ms with 100 000 stored records (-m benchmark).

The service runs over :class:`fracm.db.SqlAppStateStore` on PostgreSQL, seeded in bulk with
100 000 records spread over 1 000 codes and many subjects. Create, search, update and delete
are each timed sequentially. No async fixture is used (feature 004 implementation notes).
"""

from __future__ import annotations

import json
import statistics
import time
from datetime import UTC, datetime
from typing import TYPE_CHECKING
from uuid import uuid4

import pytest

from tests.support.app_state import A_KEYS, PATIENT_A, AppStateWorld

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from tests.support.postgres import PostgresServer

pytestmark = [pytest.mark.benchmark, pytest.mark.anyio, pytest.mark.postgres]
RECORDS = 100_000
SAMPLES = 200
NOISE = "https://noise.example.org"


def _body(record_id: str | None = None) -> bytes:
    system, _, code = A_KEYS.partition("|")
    resource: dict[str, object] = {
        "resourceType": "Basic",
        "code": {"coding": [{"system": system, "code": code}]},
        "subject": {"reference": PATIENT_A},
        "extension": [{"url": "https://a.example.org/k", "valueString": "x" * 512}],
    }
    if record_id is not None:
        resource["id"] = record_id
    return json.dumps(resource).encode()


async def _p95(action: Callable[[int], Awaitable[None]]) -> float:
    latencies: list[float] = []
    for n in range(SAMPLES):
        start = time.perf_counter()
        await action(n)
        latencies.append(time.perf_counter() - start)
    return statistics.quantiles(latencies, n=20)[18]


async def test_app_state_latency_at_100k_records(postgres_server: PostgresServer) -> None:
    from fracm.db import SqlAppStateStore, create_engine, upgrade  # noqa: PLC0415
    from fracm.db import tables as t  # noqa: PLC0415

    engine = create_engine(postgres_server.url())
    await upgrade(engine)
    now = datetime.now(UTC)
    rows = [
        {
            "id": uuid4().hex,
            "code_system": f"{NOISE}/{n % 1000}",
            "code_value": "keys",
            "subject": f"https://ehr.example.org/r4/Patient/n{n % 20_000}",
            "version": 1,
            "resource": {"resourceType": "Basic"},
            "last_updated": now,
        }
        for n in range(RECORDS)
    ]
    try:
        async with engine.begin() as connection:
            for start in range(0, RECORDS, 5_000):
                await connection.execute(t.app_state.insert(), rows[start : start + 5_000])
        world = AppStateWorld(store=SqlAppStateStore(engine))
        await world.register()
        service = world.service()
        token = await world.token()
        created: list[str] = []

        async def create(_: int) -> None:
            result = await service.create(token, _body())
            assert result.status == 201, result.body
            assert result.body is not None
            created.append(str(result.body["id"]))

        async def search(_: int) -> None:
            result = await service.search(token, [("code", A_KEYS), ("subject", PATIENT_A)])
            assert result.status == 200

        async def update(n: int) -> None:
            record_id = created[n]
            result = await service.update(token, record_id, _body(record_id), 'W/"1"')
            assert result.status == 200

        async def delete(n: int) -> None:
            assert (await service.delete(token, created[n], 'W/"2"')).status == 204

        service.settings = service.settings.model_copy(update={"max_records_per_subject": 1000})
        timings = {
            "create": await _p95(create),
            "search": await _p95(search),
            "update": await _p95(update),
            "delete": await _p95(delete),
        }
    finally:
        async with engine.begin() as connection:
            await connection.execute(t.app_state.delete())
            await connection.execute(t.app_state_orphan.delete())
        await engine.dispose()
    for name, p95 in timings.items():
        print(f"\napp state p95 ({name}, {RECORDS} records, PostgreSQL): {p95 * 1000:.1f} ms")
        assert p95 < 0.050, name
