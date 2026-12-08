"""Brand publication (feature 008 T016, T019, T026, T039, T039a; research R6, R7)."""

from __future__ import annotations

import gzip
import logging
from dataclasses import replace
from typing import TYPE_CHECKING

import anyio
import anyio.lowlevel
import pytest

from fracm.brands import (
    BrandPublicationError,
    BrandPublicationFailed,
    BrandPublished,
    BrandPublisher,
    BrandService,
    InMemoryBrandStore,
    PutBrand,
)
from tests.support.brands import (
    FHIR_R4,
    GH_ID,
    GH_URL,
    BrandWorld,
    FrozenClock,
    a_brand,
    brand_settings,
)

if TYPE_CHECKING:
    from collections.abc import Sequence
    from datetime import datetime

    from fracm.brands import BrandChange, BrandData, BrandStore

pytestmark = pytest.mark.anyio


async def test_first_publication() -> None:
    world = BrandWorld()
    with pytest.raises(BrandPublicationError):
        _ = world.publisher.snapshot
    await world.service.seed_if_empty(world.settings.brands.seed)
    assert await world.publisher.refresh()
    snapshot = world.publisher.snapshot
    assert snapshot.generation == 1
    assert snapshot.revision == 1
    bundle = snapshot.bundles["good-health"]
    assert bundle.url == GH_URL
    assert gzip.decompress(bundle.gzip_body) == bundle.body
    assert bundle.etag.startswith('W/"')
    assert world.recorder.events == [BrandPublished(1, ("good-health",))]


async def test_first_publication_unchanged_revision_is_a_no_op() -> None:
    world = await BrandWorld().seeded()
    assert not await world.publisher.refresh()
    assert world.publisher.snapshot.generation == 1
    assert await world.publisher.refresh(force=True)
    assert world.publisher.snapshot.generation == 2


async def test_first_publication_invalid_data_leaves_no_snapshot(
    caplog: pytest.LogCaptureFixture,
) -> None:
    world = BrandWorld()
    await world.service.seed_if_empty(world.settings.brands.seed)
    await _break(world.store)
    with caplog.at_level(logging.ERROR, "fracm.brands"):
        assert not await world.publisher.refresh()
    with pytest.raises(BrandPublicationError) as exc:
        _ = world.publisher.snapshot
    assert {i.code for i in exc.value.issues} == {"name-missing"}
    assert "no bundle is published" in caplog.text
    assert "Good Health" not in caplog.text
    failed = world.recorder.events[-1]
    assert isinstance(failed, BrandPublicationFailed)
    assert not await world.publisher.refresh()  # same revision: not re-validated


async def _break(store: BrandStore) -> None:
    data = await store.load()
    broken = replace(data.brands[0], name="")
    now = data.bundles[0].changed_at
    assert now is not None
    await store.commit([PutBrand(broken, broken.version)], expected_revision=data.revision, now=now)


@pytest.mark.smart("SMART-BRANDS-06")
async def test_invalid_store_change_keeps_last_snapshot(caplog: pytest.LogCaptureFixture) -> None:
    """A direct store change that breaks a rule never reaches readers (FR-028, SC-007)."""
    world = await BrandWorld().seeded()
    before = world.publisher.snapshot
    data = await world.store.load()
    twin = a_brand("twin", identifiers=(GH_ID,))
    await world.store.commit(
        [PutBrand(twin)], expected_revision=data.revision, now=world.clock.now()
    )
    with caplog.at_level(logging.WARNING, "fracm.brands"):
        assert not await world.publisher.refresh()
    assert world.publisher.snapshot is before
    failed = world.recorder.events[-1]
    assert isinstance(failed, BrandPublicationFailed)
    assert {i.code for i in failed.issues} == {"identifier-duplicate", "link-identifier-unmatched"}
    assert "the last bundles stay" in caplog.text
    assert "goodhealth" not in caplog.text


async def test_snapshot_links_and_warnings() -> None:
    world = await BrandWorld().seeded()
    snapshot = world.publisher.snapshot
    assert snapshot.links == {FHIR_R4: (GH_URL, GH_ID)}
    assert [w.code for w in snapshot.warnings] == ["address-combination"]


async def test_max_age_falls_back_to_discovery() -> None:
    assert BrandWorld().publisher.max_age == 3600
    assert BrandWorld(settings=brand_settings(max_age=60)).publisher.max_age == 60


def test_publisher_needs_a_base_url() -> None:
    settings = brand_settings(enabled=False, base_url=None)
    with pytest.raises(ValueError, match="base_url"):
        BrandPublisher(settings=settings, store=InMemoryBrandStore())


class CountingStore(InMemoryBrandStore):
    """Counts ``revision()`` calls; can fail on demand."""

    def __init__(self) -> None:
        super().__init__()
        self.revision_calls = 0
        self.fail = False

    async def revision(self) -> int:
        self.revision_calls += 1
        if self.fail:
            msg = "database is down"
            raise RuntimeError(msg)
        await anyio.lowlevel.checkpoint()
        return await super().revision()


async def test_two_publishers_one_store() -> None:
    """FR-029: another process sees an admin write once revision_check_interval has passed."""
    store = CountingStore()
    clock = FrozenClock()
    a = await BrandWorld(store=store, clock=clock).seeded()
    b = BrandPublisher(settings=a.settings, store=store, clock=clock)
    await b.maybe_refresh()
    assert b.snapshot.generation == 1
    brand = await a.service.get_brand("good-health", "gh")
    await a.service.put_brand(replace(brand, name="Better Health"), expected_version=brand.version)
    assert b"Better Health" in a.publisher.snapshot.bundles["good-health"].body
    clock.advance(0.5)
    await b.maybe_refresh()
    assert b"Better Health" not in b.snapshot.bundles["good-health"].body
    clock.advance(0.6)
    calls = store.revision_calls
    async with anyio.create_task_group() as group:
        for _ in range(5):
            group.start_soon(b.maybe_refresh)
    assert store.revision_calls == calls + 1
    assert b"Better Health" in b.snapshot.bundles["good-health"].body


async def test_zero_interval_checks_every_time() -> None:
    store = CountingStore()
    world = await BrandWorld(
        settings=brand_settings(revision_check_interval=0), store=store
    ).seeded()
    calls = store.revision_calls
    await world.publisher.maybe_refresh()
    await world.publisher.maybe_refresh()
    assert store.revision_calls == calls + 2


async def test_store_failure_during_check_is_logged(caplog: pytest.LogCaptureFixture) -> None:
    store = CountingStore()
    world = await BrandWorld(store=store).seeded()
    store.fail = True
    with caplog.at_level(logging.ERROR, "fracm.brands"):
        await world.publisher.maybe_refresh()
    assert "brand store check failed" in caplog.text
    assert world.publisher.snapshot.generation == 1


async def test_refresh_forever_honours_interval_and_survives_errors(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    store = CountingStore()
    world = await BrandWorld(store=store).seeded()
    sleeps: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)
        if len(sleeps) == 2:
            store.fail = True
        if len(sleeps) == 3:
            raise anyio.get_cancelled_exc_class()

    monkeypatch.setattr("fracm.brands.publisher.anyio.sleep", fake_sleep)
    with (
        caplog.at_level(logging.ERROR, "fracm.brands"),
        pytest.raises(anyio.get_cancelled_exc_class()),
    ):
        await world.publisher.refresh_forever()
    assert sleeps == [300.0, 300.0, 300.0]
    assert "periodic brand refresh failed" in caplog.text


class DirectStore:
    """A minimal integrator store on a plain dict snapshot (spec US5 scenario 4, FR-029)."""

    def __init__(self) -> None:
        self.inner = InMemoryBrandStore()
        self.override: BrandData | None = None

    async def revision(self) -> int:
        return (self.override or await self.inner.load()).revision

    async def load(self) -> BrandData:
        return self.override or await self.inner.load()

    async def commit(
        self, changes: Sequence[BrandChange], *, expected_revision: int, now: datetime
    ) -> int:
        return await self.inner.commit(changes, expected_revision=expected_revision, now=now)


@pytest.mark.smart("SMART-BRANDS-06")
async def test_custom_store_direct_change() -> None:
    store = DirectStore()
    world = await BrandWorld(store=store).seeded()
    first = world.publisher.snapshot.bundles["good-health"]
    data = await store.load()
    later = world.clock.now().replace(hour=11)
    renamed = replace(data.brands[0], name="Renamed Health")
    # A direct edit that does not bump the revision is never published (Protocol obligation).
    store.override = replace(data, brands=(renamed,))
    assert not await world.publisher.refresh()
    assert world.publisher.snapshot.bundles["good-health"] == first
    # With a new revision and change time it is published without a restart.
    bundle = replace(data.bundles[0], changed_at=later)
    store.override = replace(data, revision=data.revision + 1, brands=(renamed,), bundles=(bundle,))
    assert await world.publisher.refresh()
    published = world.publisher.snapshot.bundles["good-health"]
    assert published.etag != first.etag
    assert published.timestamp == later
    assert b"Renamed Health" in published.body


async def test_service_is_constructible_without_events() -> None:
    world = BrandWorld()
    service = BrandService(publisher=world.publisher, store=world.store)
    assert await service.list_bundles() == []
