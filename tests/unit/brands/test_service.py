"""Admin brand operations and seeding (feature 008 T038, T040; FR-027, FR-028; research R12)."""

from __future__ import annotations

import logging
from dataclasses import replace
from typing import TYPE_CHECKING

import pytest

from fracm.brands import (
    BrandAlreadyExists,
    BrandDataChanged,
    BrandIfMatchRequired,
    BrandNotFound,
    BrandPublished,
    BrandStoreConflict,
    BrandValidationError,
    BrandVersionConflict,
    BundleNotEmpty,
    EndpointStatus,
    InMemoryBrandStore,
    Portal,
)
from fracm.config import BrandSeed
from tests.support.brands import (
    FHIR_R4,
    FHIR_R5,
    BrandWorld,
    a_brand,
    a_bundle,
    a_link,
    an_endpoint,
    deep,
    good_health_seed,
)

if TYPE_CHECKING:
    from collections.abc import Sequence
    from datetime import datetime

    from fracm.brands import BrandChange

pytestmark = pytest.mark.anyio


class ConflictingStore(InMemoryBrandStore):
    """Raises ``BrandStoreConflict`` on the first ``conflicts`` commits."""

    def __init__(self, conflicts: int) -> None:
        super().__init__()
        self.conflicts = conflicts
        self.commits = 0

    async def commit(
        self, changes: Sequence[BrandChange], *, expected_revision: int, now: datetime
    ) -> int:
        self.commits += 1
        if self.commits > 1 and self.conflicts > 0:  # the seed commit always succeeds
            self.conflicts -= 1
            raise BrandStoreConflict
        return await super().commit(changes, expected_revision=expected_revision, now=now)


async def test_reads() -> None:
    world = await BrandWorld().seeded()
    service = world.service
    assert [b.id for b in await service.list_bundles()] == ["good-health"]
    assert (await service.get_bundle("good-health")).version == 1
    assert [b.id for b in await service.list_brands("good-health")] == ["gh"]
    assert (await service.get_brand("good-health", "gh")).name == "Good Health"
    assert [e.id for e in await service.list_endpoints("good-health")] == ["gh-r4"]
    assert (await service.get_endpoint("good-health", "gh-r4")).served_base_url == FHIR_R4
    assert [x.fhir_base_url for x in await service.list_links()] == [FHIR_R4]
    assert (await service.get_link(FHIR_R4)).bundle_id == "good-health"
    assert (await service.data()).revision == 1
    for call, kind in (
        (service.get_bundle("nope"), "bundle"),
        (service.list_brands("nope"), "bundle"),
        (service.list_endpoints("nope"), "bundle"),
        (service.get_brand("good-health", "nope"), "brand"),
        (service.get_endpoint("good-health", "nope"), "endpoint"),
        (service.get_link("https://nope.example.org"), "link"),
        (service.preview("nope"), "bundle"),
    ):
        with pytest.raises(BrandNotFound) as exc:
            await call
        assert exc.value.kind == kind


async def test_every_write_is_validated_published_and_announced() -> None:
    world = await BrandWorld().seeded()
    service, recorder = world.service, world.recorder
    recorder.events.clear()
    brand = await service.get_brand("good-health", "gh")
    world.clock.advance(60)
    saved = await service.put_brand(
        replace(brand, name="Better Health"), expected_version=1, admin="admin-1"
    )
    assert saved.version == 2
    assert saved.updated_at == world.clock.now()
    assert b"Better Health" in world.publisher.snapshot.bundles["good-health"].body
    assert recorder.events == [
        BrandPublished(2, ("good-health",)),
        BrandDataChanged("brand", "good-health", "gh", "updated", "admin-1"),
    ]
    with pytest.raises(BrandValidationError) as exc:
        await service.put_brand(replace(saved, name=""), expected_version=2)
    assert {i.code for i in exc.value.issues} == {"name-missing"}
    assert (await service.get_brand("good-health", "gh")).name == "Better Health"


async def test_create_replace_and_delete_every_kind() -> None:
    world = await BrandWorld().seeded()
    service = world.service
    other = await service.put_bundle(
        a_bundle("other", url="https://x.example.org/other.json"), expected_version=None
    )
    assert other.version == 1
    other = await service.put_bundle(replace(other, name="Other"), expected_version=1)
    # A new endpoint is left out of the bundle until a brand references it (FR-020).
    endpoint = await service.put_endpoint(
        an_endpoint("r5", "other", served_base_url=FHIR_R5), expected_version=None
    )
    assert b'"r5"' not in world.publisher.snapshot.bundles["other"].body
    brand = await service.put_brand(
        a_brand("ob", "other", identifiers=(), portals=(Portal(("r5",)),)),
        expected_version=None,
    )
    assert b'"r5"' in world.publisher.snapshot.bundles["other"].body
    endpoint = await service.put_endpoint(replace(endpoint, name="R5"), expected_version=1)
    link = await service.put_link(a_link(FHIR_R5, "other", identifier=None), expected_version=None)
    link = await service.put_link(replace(link, identifier=None), expected_version=1)
    assert link.version == 2
    await service.delete_link(FHIR_R5, expected_version=2)
    await service.delete_brand("other", "ob", expected_version=brand.version)
    await service.delete_endpoint("other", "r5", expected_version=endpoint.version)
    await service.delete_bundle("other", expected_version=other.version)
    assert [b.id for b in await service.list_bundles()] == ["good-health"]
    actions = [(e.kind, e.action) for e in world.recorder.events if isinstance(e, BrandDataChanged)]
    assert actions == [
        ("bundle", "created"),
        ("bundle", "updated"),
        ("endpoint", "created"),
        ("brand", "created"),
        ("endpoint", "updated"),
        ("link", "created"),
        ("link", "updated"),
        ("link", "deleted"),
        ("brand", "deleted"),
        ("endpoint", "deleted"),
        ("bundle", "deleted"),
    ]


async def test_create_semantics() -> None:
    world = await BrandWorld().seeded()
    service = world.service
    with pytest.raises(BrandIfMatchRequired):
        await service.put_brand(a_brand(), expected_version=None)
    with pytest.raises(BrandAlreadyExists):
        await service.put_brand(a_brand(), expected_version=None, create_only=True)
    with pytest.raises(BrandIfMatchRequired):
        await service.put_bundle(a_bundle(), expected_version=None)
    with pytest.raises(BrandAlreadyExists):
        await service.put_endpoint(an_endpoint(), expected_version=None, create_only=True)
    with pytest.raises(BrandIfMatchRequired):
        await service.put_link(a_link(), expected_version=None)
    with pytest.raises(BrandVersionConflict):
        await service.put_brand(a_brand(), expected_version=9)
    with pytest.raises(BrandNotFound):
        await service.put_brand(a_brand(bundle_id="ghost"), expected_version=None)
    with pytest.raises(BundleNotEmpty):
        await service.delete_bundle("good-health", expected_version=1)


async def test_referenced_deletes_are_refused() -> None:
    world = await BrandWorld().seeded()
    with pytest.raises(BrandValidationError) as exc:
        await world.service.delete_endpoint("good-health", "gh-r4", expected_version=1)
    assert {i.code for i in exc.value.issues} >= {"reference-unknown", "link-endpoint-absent"}


async def test_linked_served_endpoint_cannot_be_switched_off() -> None:
    world = await BrandWorld().seeded()
    endpoint = await world.service.get_endpoint("good-health", "gh-r4")
    off = replace(endpoint, status=EndpointStatus.OFF)
    with pytest.raises(BrandValidationError) as exc:
        await world.service.put_endpoint(off, expected_version=1)
    assert "link-endpoint-absent" in {i.code for i in exc.value.issues}


@pytest.mark.parametrize("conflicts", [1, 3])
async def test_conflicts_are_retried(conflicts: int) -> None:
    store = ConflictingStore(conflicts)
    world = await BrandWorld(store=store).seeded()
    brand = await world.service.get_brand("good-health", "gh")
    saved = await world.service.put_brand(replace(brand, name="X"), expected_version=1)
    assert saved.name == "X"
    assert store.commits == 1 + conflicts + 1


async def test_conflicts_give_up_after_three_retries() -> None:
    store = ConflictingStore(4)
    world = await BrandWorld(store=store).seeded()
    brand = await world.service.get_brand("good-health", "gh")
    with pytest.raises(BrandStoreConflict):
        await world.service.put_brand(replace(brand, name="X"), expected_version=1)
    assert store.commits == 1 + 4


async def test_preview_returns_bundle_and_warnings() -> None:
    world = await BrandWorld().seeded()
    bundle, warnings = await world.service.preview("good-health")
    assert bundle["id"] == "good-health"
    assert [w.code for w in warnings] == ["address-combination"]


async def test_seed_if_empty() -> None:
    world = BrandWorld()
    assert not await world.service.seed_if_empty(None)
    assert await world.service.seed_if_empty(world.settings.brands.seed)
    data = await world.store.load()
    assert (len(data.bundles), len(data.brands), len(data.endpoints), len(data.links)) == (
        1,
        1,
        1,
        1,
    )


async def test_seed_ignored_when_store_has_data(caplog: pytest.LogCaptureFixture) -> None:
    world = await BrandWorld().seeded()
    before = await world.store.load()
    with caplog.at_level(logging.WARNING, "fracm.brands"):
        assert not await world.service.seed_if_empty(world.settings.brands.seed)
    assert caplog.records == []
    changed = deep(good_health_seed())
    changed["bundles"][0]["brands"][0]["name"] = "Changed Health"
    with caplog.at_level(logging.WARNING, "fracm.brands"):
        assert not await world.service.seed_if_empty(BrandSeed.model_validate(changed))
    assert [r.getMessage() for r in caplog.records] == [
        "brand seed ignored: store already holds brand data"
    ]
    assert "Changed Health" not in caplog.text
    assert await world.store.load() == before


async def test_concurrent_seeding_keeps_the_first() -> None:
    class SeededMeanwhile(InMemoryBrandStore):
        async def commit(
            self, changes: Sequence[BrandChange], *, expected_revision: int, now: datetime
        ) -> int:
            del changes, expected_revision, now
            raise BrandStoreConflict

    world = BrandWorld(store=SeededMeanwhile())
    assert not await world.service.seed_if_empty(world.settings.brands.seed)
