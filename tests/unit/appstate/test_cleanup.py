"""Retention of App State after apps are removed (feature 006 FR-016, research R9; T026)."""

from __future__ import annotations

import json
from datetime import timedelta

import pytest

from fracm.appstate import CleanupReport, StateCode
from fracm.clients import ClientStatus
from tests.support.app_state import (
    A_CONFIG,
    A_KEYS,
    B_KEYS,
    PATIENT_A,
    AppStateWorld,
    app_state_settings,
    app_state_world,
)

pytestmark = pytest.mark.anyio


def body(code: str, subject: str | None = PATIENT_A) -> bytes:
    system, _, value = code.partition("|")
    resource: dict[str, object] = {
        "resourceType": "Basic",
        "code": {"coding": [{"system": system, "code": value}]},
    }
    if subject:
        resource["subject"] = {"reference": subject}
    return json.dumps(resource).encode()


async def seeded(grace_days: int = 30) -> AppStateWorld:
    world = await app_state_world()
    service = world.service(settings=app_state_settings(retention_grace=timedelta(days=grace_days)))
    for client_id, code in (("app-a", A_KEYS), ("app-b", B_KEYS)):
        assert (
            await service.create(await world.token(client_id=client_id), body(code))
        ).status == 201
    admin = await world.token(client_id="admin-app", patient=None, fhir_user=None)
    assert (await service.create(admin, body(A_CONFIG, None))).status == 201
    return world


async def codes(world: AppStateWorld) -> set[str]:
    return {str(c) for c in await world.store.codes()}


async def test_trusted_codes_are_untouched() -> None:
    world = await seeded()
    service = world.service()
    await world.tokens.clients.set_status("app-b", ClientStatus.DISABLED, actor=None)
    assert await service.cleanup() == CleanupReport()
    assert await codes(world) == {A_KEYS, B_KEYS, A_CONFIG}
    assert await world.store.orphans() == {}


async def test_state_is_kept_through_the_grace_period_then_removed() -> None:
    world = await seeded()
    service = world.service()
    await world.tokens.clients.delete("app-b", actor=None)
    assert await service.cleanup() == CleanupReport(marked=1)
    world.tokens.clock.advance(seconds=int(timedelta(days=29).total_seconds()))
    assert await service.cleanup() == CleanupReport()
    assert B_KEYS in await codes(world)
    world.tokens.clock.advance(seconds=int(timedelta(days=1).total_seconds()))
    assert await service.cleanup() == CleanupReport(deleted_codes=1, deleted_records=1)
    assert await codes(world) == {A_KEYS, A_CONFIG}
    assert await world.store.orphans() == {}


async def test_trust_restored_within_the_period_keeps_the_state() -> None:
    world = await seeded()
    service = world.service()
    await world.tokens.clients.delete("app-b", actor=None)
    await service.cleanup()
    from tests.support.clients import public_draft  # noqa: PLC0415

    await world.tokens.clients.create(
        public_draft(
            client_id="app-b2", redirect_uris=("https://b.example.org/new",), allowed_audiences=()
        ),
        actor=None,
    )
    assert await service.cleanup() == CleanupReport(cleared=1)
    world.tokens.clock.advance(seconds=int(timedelta(days=60).total_seconds()))
    assert await service.cleanup() == CleanupReport()
    assert B_KEYS in await codes(world)


async def test_zero_grace_removes_on_the_first_run() -> None:
    world = await seeded(grace_days=0)
    service = world.service(settings=app_state_settings(retention_grace=timedelta(0)))
    await world.tokens.clients.delete("app-b", actor=None)
    report = await service.cleanup()
    assert report == CleanupReport(marked=1, deleted_codes=1, deleted_records=1)
    assert await codes(world) == {A_KEYS, A_CONFIG}


async def test_trust_in_any_context_keeps_a_code() -> None:
    """Retention is per code: app-a's origin trust still covers hospital-config (FR-016)."""
    world = await seeded(grace_days=0)
    service = world.service(settings=app_state_settings(retention_grace=timedelta(0)))
    await world.tokens.clients.delete("admin-app", actor=None)
    assert await service.cleanup() == CleanupReport()
    assert A_CONFIG in await codes(world)


async def test_stale_marks_of_vanished_codes_are_dropped() -> None:
    world = await seeded()
    gone = StateCode("https://gone.example.org", "x")
    await world.store.mark_orphan(gone, world.tokens.clock.now())
    assert await world.service().cleanup() == CleanupReport()
    assert await world.store.orphans() == {}


async def test_cleanup_pages_through_many_clients() -> None:
    world = await seeded()
    from tests.support.clients import public_draft  # noqa: PLC0415

    for n in range(205):
        await world.tokens.clients.create(
            public_draft(client_id=f"filler-{n:03d}", allowed_audiences=()), actor=None
        )
    assert await world.service().cleanup() == CleanupReport()
