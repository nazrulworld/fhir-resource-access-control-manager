"""Contract tests for brand stores (feature 008 T008, T009; FR-027; research R5).

Every scenario runs against the in-memory store and against PostgreSQL.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta
from typing import TYPE_CHECKING

import anyio
import pytest

from fracm.brands import (
    Absent,
    BrandAlreadyExists,
    BrandNotFound,
    BrandStoreConflict,
    BrandVersionConflict,
    BundleNotEmpty,
    DataAbsentReason,
    DeleteBrand,
    DeleteBundle,
    DeleteEndpoint,
    DeleteLink,
    InMemoryBrandStore,
    PutBrand,
    PutBundle,
    PutEndpoint,
    PutLink,
)
from tests.support.brands import (
    FHIR_R5,
    WHEN,
    a_brand,
    a_bundle,
    a_link,
    an_endpoint,
    reset_brand_tables,
)

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from fracm.brands import BrandChange, BrandStore
    from tests.support.postgres import EnginePool, PostgresServer

pytestmark = pytest.mark.anyio
LATER = WHEN + timedelta(minutes=5)


@pytest.fixture(params=["memory", pytest.param("postgres", marks=pytest.mark.postgres)])
async def store(
    request: pytest.FixtureRequest, postgres_server: PostgresServer, engine_pool: EnginePool
) -> AsyncIterator[BrandStore]:
    """Each test once in memory and once on PostgreSQL (tables emptied around each test)."""
    if request.param == "memory":
        yield InMemoryBrandStore()
        return
    from fracm.db import SqlBrandStore  # noqa: PLC0415

    engine = await engine_pool.get(postgres_server.url())
    await reset_brand_tables(engine)
    try:
        yield SqlBrandStore(engine)
    finally:
        await reset_brand_tables(engine)


GOOD: list[BrandChange] = [
    PutBundle(a_bundle(changed_at=None)),
    PutEndpoint(an_endpoint()),
    PutBrand(a_brand()),
    PutLink(a_link()),
]


async def test_empty_store(store: BrandStore) -> None:
    data = await store.load()
    assert data.revision == 0
    assert await store.revision() == 0
    assert (data.bundles, data.brands, data.endpoints, data.links) == ((), (), (), ())


async def test_commit_sets_versions_and_timestamps(store: BrandStore) -> None:
    assert await store.commit(GOOD, expected_revision=0, now=WHEN) == 1
    data = await store.load()
    assert data.revision == 1
    assert await store.revision() == 1
    assert data.bundles == (a_bundle(version=1, created_at=WHEN, updated_at=WHEN),)
    assert data.brands == (a_brand(version=1, created_at=WHEN, updated_at=WHEN),)
    assert data.endpoints == (an_endpoint(version=1, created_at=WHEN, updated_at=WHEN),)
    assert data.links == (a_link(version=1, updated_at=WHEN),)


async def test_replace_bumps_version_and_keeps_created(store: BrandStore) -> None:
    await store.commit(GOOD, expected_revision=0, now=WHEN)
    renamed = a_brand(name="Good Health Ltd", website=Absent(DataAbsentReason.ASKED_DECLINED))
    await store.commit([PutBrand(renamed, 1)], expected_revision=1, now=LATER)
    data = await store.load()
    assert data.brands == (replace(renamed, version=2, created_at=WHEN, updated_at=LATER),)
    assert data.bundles[0].changed_at == LATER
    assert data.bundles[0].version == 1
    await store.commit([PutLink(a_link(identifier=None), 1)], expected_revision=2, now=LATER)
    assert (await store.load()).links[0].identifier is None


async def test_changed_at_only_on_touched_bundles(store: BrandStore) -> None:
    other = a_bundle("other", url="https://x.example.org/other.json")
    await store.commit([*GOOD, PutBundle(other)], expected_revision=0, now=WHEN)
    await store.commit(
        [PutEndpoint(an_endpoint("peer", "other", served_base_url=FHIR_R5))],
        expected_revision=1,
        now=LATER,
    )
    data = await store.load()
    assert {b.id: b.changed_at for b in data.bundles} == {"good-health": WHEN, "other": LATER}
    moved = a_link(bundle_id="other")
    await store.commit([PutLink(moved, 1)], expected_revision=2, now=LATER + timedelta(1))
    data = await store.load()
    assert {b.changed_at for b in data.bundles} == {LATER + timedelta(1)}


async def test_deletes(store: BrandStore) -> None:
    await store.commit(GOOD, expected_revision=0, now=WHEN)
    with pytest.raises(BundleNotEmpty):
        await store.commit([DeleteBundle("good-health", 1)], expected_revision=1, now=LATER)
    await store.commit(
        [
            DeleteLink(a_link().fhir_base_url, 1),
            DeleteBrand("good-health", "gh", 1),
            DeleteEndpoint("good-health", "gh-r4", 1),
        ],
        expected_revision=1,
        now=LATER,
    )
    data = await store.load()
    assert (data.brands, data.endpoints, data.links) == ((), (), ())
    assert data.bundles[0].changed_at == LATER
    await store.commit([DeleteBundle("good-health", 1)], expected_revision=2, now=LATER)
    assert (await store.load()).bundles == ()


async def test_commit_is_all_or_nothing(store: BrandStore) -> None:
    await store.commit(GOOD, expected_revision=0, now=WHEN)
    before = await store.load()
    with pytest.raises(BrandVersionConflict):
        await store.commit(
            [PutBrand(a_brand(name="X"), 1), PutEndpoint(an_endpoint(), 7)],
            expected_revision=1,
            now=LATER,
        )
    assert await store.load() == before


@pytest.mark.parametrize(
    ("change", "error"),
    [
        (PutBundle(a_bundle()), BrandAlreadyExists),
        (PutBrand(a_brand()), BrandAlreadyExists),
        (PutBrand(a_brand("new"), 1), BrandNotFound),
        (PutBrand(a_brand(bundle_id="ghost")), BrandNotFound),
        (PutEndpoint(an_endpoint(bundle_id="ghost")), BrandNotFound),
        (PutLink(a_link(bundle_id="ghost")), BrandNotFound),
        (PutLink(a_link()), BrandAlreadyExists),
        (PutLink(a_link(), 9), BrandVersionConflict),
        (DeleteBrand("good-health", "ghost", 1), BrandNotFound),
        (DeleteBrand("good-health", "gh", 2), BrandVersionConflict),
        (DeleteEndpoint("good-health", "ghost", 1), BrandNotFound),
        (DeleteLink("https://nowhere.example.org", 1), BrandNotFound),
        (DeleteBundle("ghost", 1), BrandNotFound),
    ],
)
async def test_errors(store: BrandStore, change: BrandChange, error: type[Exception]) -> None:
    await store.commit(GOOD, expected_revision=0, now=WHEN)
    with pytest.raises(error):
        await store.commit([change], expected_revision=1, now=LATER)
    assert await store.revision() == 1


async def test_stale_revision_conflicts(store: BrandStore) -> None:
    await store.commit(GOOD, expected_revision=0, now=WHEN)
    with pytest.raises(BrandStoreConflict):
        await store.commit([PutBrand(a_brand(name="X"), 1)], expected_revision=0, now=LATER)


async def test_load_is_sorted_by_key(store: BrandStore) -> None:
    await store.commit(
        [
            PutBundle(a_bundle("zeta", url="https://x.example.org/z.json")),
            PutBundle(a_bundle("alpha")),
            PutBrand(a_brand("b", "zeta")),
            PutBrand(a_brand("a", "zeta")),
            PutBrand(a_brand("c", "alpha")),
            PutEndpoint(an_endpoint("y", "alpha")),
            PutEndpoint(an_endpoint("x", "alpha")),
            PutLink(a_link(FHIR_R5, "zeta")),
            PutLink(a_link(bundle_id="alpha")),
        ],
        expected_revision=0,
        now=WHEN,
    )
    data = await store.load()
    assert [b.id for b in data.bundles] == ["alpha", "zeta"]
    assert [(b.bundle_id, b.id) for b in data.brands] == [
        ("alpha", "c"),
        ("zeta", "a"),
        ("zeta", "b"),
    ]
    assert [e.id for e in data.endpoints] == ["x", "y"]
    assert [x.fhir_base_url for x in data.links] == sorted(x.fhir_base_url for x in data.links)


async def test_concurrent_commits_at_one_revision(store: BrandStore) -> None:
    await store.commit([PutBundle(a_bundle())], expected_revision=0, now=WHEN)
    outcomes: list[str] = []

    async def attempt(index: int) -> None:
        try:
            await store.commit([PutBrand(a_brand(f"b{index}"))], expected_revision=1, now=LATER)
            outcomes.append("ok")
        except BrandStoreConflict:
            outcomes.append("conflict")

    async with anyio.create_task_group() as group:
        for index in range(20):
            group.start_soon(attempt, index)
    assert outcomes.count("ok") == 1
    assert outcomes.count("conflict") == 19
    data = await store.load()
    assert data.revision == 2
    assert len(data.brands) == 1


@pytest.mark.postgres
async def test_sql_store_inside_a_connection_transaction(
    postgres_server: PostgresServer, engine_pool: EnginePool
) -> None:
    """Bound to a connection, every operation is a SAVEPOINT of the caller's transaction."""
    from fracm.db import SqlBrandStore  # noqa: PLC0415

    engine = await engine_pool.get(postgres_server.url())
    await reset_brand_tables(engine)
    async with engine.connect() as connection:
        transaction = await connection.begin()
        try:
            store = SqlBrandStore(connection)
            assert await store.commit(GOOD, expected_revision=0, now=WHEN) == 1
            assert await store.revision() == 1
            assert [b.id for b in (await store.load()).brands] == ["gh"]
        finally:
            await transaction.rollback()
    assert await SqlBrandStore(engine).revision() == 0
