"""Contract tests for App State stores (feature 006 FR-004, FR-005, FR-006, SC-002).

Every scenario runs against the in-memory store and against PostgreSQL.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

import anyio
import pytest

from fracm.appstate import AppStateRecord, StateCode, StateCodeTrust, TrustContext
from fracm.appstate.memory import InMemoryAppStateStore

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from pydantic import JsonValue
    from sqlalchemy.ext.asyncio import AsyncEngine

    from fracm.appstate.store import AppStateStore
    from tests.support.postgres import EnginePool, PostgresServer

pytestmark = pytest.mark.anyio

NOW = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)
A = "https://a.example.org"
B = "https://b.example.org"
FHIR = "https://ehr.example.org/r4"
PA, PC = f"{FHIR}/Patient/a", f"{FHIR}/Patient/c"
KEYS = StateCode(f"{A}/codes", "keys")
PREFS = StateCode(A, "prefs")
OTHER = StateCode(B, "keys")
P, U, G = TrustContext.PATIENT, TrustContext.USER, TrustContext.GLOBAL


def record(
    record_id: str,
    code: StateCode,
    subject: str | None,
    version: int = 1,
    fhir_base: str | None = None,
) -> AppStateRecord:
    resource: dict[str, JsonValue] = {
        "resourceType": "Basic",
        "id": record_id,
        "meta": {"versionId": str(version)},
        "code": {"coding": [{"system": code.system, "code": code.code}]},
        "extension": [{"url": f"{A}/x", "valueString": '{"k": [1, 2]}'}],
    }
    if subject is not None:
        resource["subject"] = {"reference": subject}
    return AppStateRecord(record_id, version, code, subject, resource, NOW, fhir_base)


@pytest.fixture(params=["memory", pytest.param("postgres", marks=pytest.mark.postgres)])
async def store(
    request: pytest.FixtureRequest, postgres_server: PostgresServer, engine_pool: EnginePool
) -> AsyncIterator[AppStateStore]:
    """Each test once on memory and once on PostgreSQL (rolled back afterwards)."""
    if request.param == "memory":
        yield InMemoryAppStateStore()
        return
    from fracm.db import SqlAppStateStore  # noqa: PLC0415

    engine = await engine_pool.get(postgres_server.url())
    async with engine.connect() as connection:
        transaction = await connection.begin()
        try:
            yield SqlAppStateStore(connection)
        finally:
            await transaction.rollback()


async def seed(store: AppStateStore) -> None:
    for r in (
        record("r2", KEYS, PA),
        record("r1", KEYS, PA),
        record("r3", KEYS, PC),
        record("r4", KEYS, None),
        record("r5", PREFS, PA),
        record("r6", OTHER, PA),
    ):
        await store.create(r)


async def test_create_get_and_search(store: AppStateStore) -> None:
    await seed(store)
    assert await store.get("r1") == record("r1", KEYS, PA)
    assert await store.get("missing") is None
    assert [r.id for r in await store.search(KEYS, PA)] == ["r1", "r2"]
    assert [r.id for r in await store.search(KEYS, None)] == ["r4"]
    assert [r.id for r in await store.search(KEYS, PC)] == ["r3"]
    assert await store.search(StateCode(f"{A}/codes", "KEYS"), PA) == []
    assert await store.search(KEYS, f"{FHIR}/Patient/A") == []
    found = await store.search(KEYS, PA)
    assert found[0].resource == record("r1", KEYS, PA).resource


async def test_update_is_compare_and_set(store: AppStateStore) -> None:
    await seed(store)
    newer = replace(record("r1", KEYS, PA, version=2), last_updated=NOW + timedelta(minutes=1))
    assert await store.update(newer, expected_version=1)
    assert await store.get("r1") == newer
    assert not await store.update(record("r1", KEYS, PA, version=3), expected_version=1)
    assert not await store.update(record("ghost", KEYS, PA, version=2), expected_version=1)
    assert await store.get("ghost") is None


async def test_delete_is_compare_and_set(store: AppStateStore) -> None:
    await seed(store)
    assert not await store.delete("r1", expected_version=2)
    assert await store.delete("r1", expected_version=1)
    assert await store.get("r1") is None
    assert not await store.delete("r1", expected_version=1)
    assert [r.id for r in await store.search(KEYS, PA)] == ["r2"]


async def test_count_with_exact_and_origin_trust(store: AppStateStore) -> None:
    await seed(store)
    await store.create(record("r7", StateCode("https://a.example.org.evil.com", "keys"), PA))
    await store.create(record("r8", StateCode("https://a.example.org:8443/x", "keys"), PA))
    await store.create(record("r9", StateCode("https://a_example.org/x", "keys"), PA))
    origin = StateCodeTrust(None, A, None, frozenset({P}))
    exact = StateCodeTrust(f"{A}/codes", None, "keys", frozenset({P, G}))
    assert await store.count(PA, [origin], P) == 3  # r1, r2, r5
    assert await store.count(PA, [origin], U) == 0
    assert await store.count(PA, [exact], P) == 2
    assert await store.count(None, [exact], G) == 1
    assert await store.count(PC, [origin, exact], P) == 1
    assert await store.count(PA, [], P) == 0
    percent = StateCodeTrust(None, "https://a%.example.org", None, frozenset({P}))
    assert await store.count(PA, [percent], P) == 0


async def test_count_matches_origins_as_trust_does(store: AppStateStore) -> None:
    """Every record ``matches`` accepts is counted, whatever its spelling of the origin."""
    origin = StateCodeTrust(None, A, None, frozenset({P}))
    systems = [
        "https://A.EXAMPLE.org/s",
        "HTTPS://a.example.org/s",
        "https://a.example.org:443/s",
        "https://a.example.org?x",
        "https://a.example.org#f",
        "https://a.example.org",
    ]
    for n, system in enumerate(systems):
        code = StateCode(system, "k")
        assert origin.matches(code, P)
        await store.create(record(f"o{n}", code, PA))
    await store.create(record("x1", StateCode("https://a.example.org.evil.com/s", "k"), PA))
    await store.create(record("x2", StateCode("https://a.example.org:8443/s", "k"), PA))
    assert await store.count(PA, [origin], P) == len(systems)


async def test_global_records_are_scoped_by_fhir_base(store: AppStateStore) -> None:
    other = "https://ehr.example.org/r5"
    await store.create(record("g1", KEYS, None, fhir_base=FHIR))
    await store.create(record("g2", KEYS, None, fhir_base=other))
    await store.create(record("s1", KEYS, PA, fhir_base=FHIR))
    assert [r.id for r in await store.search(KEYS, None, fhir_base=FHIR)] == ["g1"]
    assert [r.id for r in await store.search(KEYS, None, fhir_base=other)] == ["g2"]
    assert [r.id for r in await store.search(KEYS, PA, fhir_base=other)] == ["s1"]
    exact = StateCodeTrust(f"{A}/codes", None, None, frozenset({G}))
    assert await store.count(None, [exact], G, fhir_base=FHIR) == 1
    assert await store.count(None, [exact], G) == 0
    assert (await store.get("g2")) == record("g2", KEYS, None, fhir_base=other)


async def test_create_within_stops_at_the_limit(store: AppStateStore) -> None:
    origin = StateCodeTrust(None, A, None, frozenset({P}))
    for n in range(2):
        assert await store.create_within(
            record(f"c{n}", KEYS, PA), limit=2, trust=[origin], context=P
        )
    assert not await store.create_within(record("c2", KEYS, PA), limit=2, trust=[origin], context=P)
    assert await store.get("c2") is None
    assert await store.create_within(record("c3", KEYS, PC), limit=2, trust=[origin], context=P)


async def test_codes_delete_code_and_orphans(store: AppStateStore) -> None:
    await seed(store)
    assert {str(c) for c in await store.codes()} == {str(KEYS), str(PREFS), str(OTHER)}
    assert await store.delete_code(KEYS) == 4
    assert await store.delete_code(KEYS) == 0
    assert {str(c) for c in await store.codes()} == {str(PREFS), str(OTHER)}
    assert await store.orphans() == {}
    await store.mark_orphan(PREFS, NOW)
    await store.mark_orphan(PREFS, NOW + timedelta(days=1))
    assert await store.orphans() == {PREFS: NOW}
    await store.clear_orphan(PREFS)
    await store.clear_orphan(PREFS)
    assert await store.orphans() == {}


async def _race(store: AppStateStore) -> None:
    await store.create(record("r1", KEYS, PA))
    results: list[bool] = []

    async def attempt(n: int) -> None:
        changed = replace(record("r1", KEYS, PA, version=2), resource={"n": n})
        results.append(await store.update(changed, expected_version=1))

    async with anyio.create_task_group() as group:
        for n in range(10):
            group.start_soon(attempt, n)
    assert sorted(results) == [False] * 9 + [True]
    current = await store.get("r1")
    assert current is not None
    assert current.version == 2


async def test_concurrent_updates_at_one_version_in_memory() -> None:
    """SC-002: exactly one of N concurrent changes at the same version succeeds."""
    await _race(InMemoryAppStateStore())


@pytest.mark.postgres
async def test_concurrent_updates_at_one_version_on_postgres(pg_engine: AsyncEngine) -> None:
    """SC-002 on PostgreSQL: each change runs in its own pooled transaction."""
    from fracm.db import SqlAppStateStore  # noqa: PLC0415

    store = SqlAppStateStore(pg_engine)
    try:
        await _race(store)
    finally:
        await store.delete_code(KEYS)


async def _cap_race(store: AppStateStore) -> None:
    origin = StateCodeTrust(None, A, None, frozenset({P}))
    results: list[bool] = []

    async def attempt(n: int) -> None:
        results.append(
            await store.create_within(
                record(f"race{n}", KEYS, PA), limit=3, trust=[origin], context=P
            )
        )

    async with anyio.create_task_group() as group:
        for n in range(12):
            group.start_soon(attempt, n)
    assert sorted(results) == [False] * 9 + [True] * 3
    assert await store.count(PA, [origin], P) == 3


async def test_concurrent_capped_creates_in_memory() -> None:
    """Concurrent creates never exceed the limit."""
    await _cap_race(InMemoryAppStateStore())


@pytest.mark.postgres
async def test_concurrent_capped_creates_on_postgres(pg_engine: AsyncEngine) -> None:
    """The limit holds across separate pooled transactions."""
    from fracm.db import SqlAppStateStore  # noqa: PLC0415

    store = SqlAppStateStore(pg_engine)
    try:
        await _cap_race(store)
    finally:
        await store.delete_code(KEYS)
