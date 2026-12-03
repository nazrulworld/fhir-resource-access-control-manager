"""The resource-server registry and its credentials (FR-008, FR-008a; research R9)."""

from __future__ import annotations

import base64
from contextlib import asynccontextmanager
from datetime import timedelta
from typing import TYPE_CHECKING, cast

import pytest

from fracm.clients import token_digest
from fracm.resource_servers import (
    CREDENTIAL_PREFIX,
    ResourceServerAuthenticationError,
    ResourceServerConflict,
    ResourceServerDraft,
    ResourceServerNotFound,
    ResourceServerService,
    ResourceServerStatus,
    ResourceServerValidationError,
)
from fracm.storage import InMemorySessionProvider
from fracm.storage.errors import ResourceServerVersionConflict
from tests.support.clients import R4, R5, FakeClock, registry_settings

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator

    from fracm.storage.ports import ResourceServerRepository, UnitOfWork
    from fracm.storage.records import ResourceServerRecord

pytestmark = pytest.mark.anyio


def _service() -> tuple[ResourceServerService, InMemorySessionProvider, FakeClock]:
    sessions = InMemorySessionProvider()
    clock = FakeClock()
    service = ResourceServerService(settings=registry_settings(), sessions=sessions, clock=clock)
    return service, sessions, clock


def _basic(rs_id: str, credential: str) -> str:
    return "Basic " + base64.b64encode(f"{rs_id}:{credential}".encode()).decode()


async def test_register_returns_credential_once_and_stores_only_a_digest() -> None:
    service, sessions, clock = _service()
    issued = await service.register(ResourceServerDraft(" FHIR ", frozenset({R4 + "/", R5})))
    rs = issued.resource_server
    assert rs.id.startswith("rs_")
    assert len(rs.id) == 25
    assert rs.name == "FHIR"
    assert rs.fhir_base_urls == frozenset({R4, R5})
    assert rs.status is ResourceServerStatus.ACTIVE
    assert (rs.created_at, rs.updated_at, rs.version) == (clock.now(), clock.now(), 1)
    assert rs.previous_valid_until is None
    assert issued.credential.startswith(CREDENTIAL_PREFIX)
    assert len(issued.credential) == len(CREDENTIAL_PREFIX) + 43
    assert issued.credential not in repr(issued)
    record = sessions.store.resource_servers[rs.id]
    assert record.credential_digest == token_digest(issued.credential)
    assert issued.credential.encode() not in repr(record).encode()
    assert await service.get(rs.id) == rs
    assert await service.list() == [rs]


@pytest.mark.parametrize(
    ("draft", "code"),
    [
        (ResourceServerDraft("", frozenset({R4})), "invalid-name"),
        (ResourceServerDraft("x" * 201, frozenset({R4})), "invalid-name"),
        (ResourceServerDraft("ok", frozenset()), "empty-fhir-base-urls"),
        (
            ResourceServerDraft("ok", frozenset({"https://other.example.org"})),
            "unknown-fhir-base-url",
        ),
    ],
)
async def test_register_validation(draft: ResourceServerDraft, code: str) -> None:
    service, _, _ = _service()
    with pytest.raises(ResourceServerValidationError) as caught:
        await service.register(draft)
    assert caught.value.code == code
    assert await service.list() == []


async def test_update_and_version_conflicts() -> None:
    service, _, clock = _service()
    rs = (await service.register(ResourceServerDraft("one", frozenset({R4})))).resource_server
    clock.advance(minutes=1)
    renamed = await service.update(rs.id, name="two", expected_version=1)
    assert (renamed.name, renamed.version, renamed.updated_at) == ("two", 2, clock.now())
    moved = await service.update(rs.id, fhir_base_urls=frozenset({R5}), expected_version=2)
    assert moved.fhir_base_urls == frozenset({R5})
    assert moved.name == "two"
    with pytest.raises(ResourceServerConflict):
        await service.update(rs.id, name="stale", expected_version=1)
    with pytest.raises(ResourceServerValidationError):
        await service.update(rs.id, fhir_base_urls=frozenset(), expected_version=3)
    with pytest.raises(ResourceServerNotFound):
        await service.update("rs_missing", name="x", expected_version=1)
    with pytest.raises(ResourceServerNotFound):
        await service.get("rs_missing")


async def test_rotation_grace_and_authentication() -> None:
    service, _, clock = _service()
    first = await service.register(ResourceServerDraft("one", frozenset({R4})))
    rs_id = first.resource_server.id
    assert (await service.authenticate(f"Bearer {first.credential}")).id == rs_id
    assert (await service.authenticate(_basic(rs_id, first.credential))).id == rs_id
    second = await service.rotate_credential(rs_id)
    assert second.resource_server.previous_valid_until == clock.now() + timedelta(hours=24)
    assert second.resource_server.version == 2
    assert (await service.authenticate(f"Bearer {first.credential}")).id == rs_id
    assert (await service.authenticate(f"Bearer {second.credential}")).id == rs_id
    clock.advance(hours=24)
    with pytest.raises(ResourceServerAuthenticationError):
        await service.authenticate(f"Bearer {first.credential}")
    third = await service.rotate_credential(rs_id, grace=timedelta(days=30))
    fourth = await service.rotate_credential(rs_id, grace=timedelta(0))
    for old in (second.credential, third.credential):
        with pytest.raises(ResourceServerAuthenticationError):
            await service.authenticate(f"Bearer {old}")
    assert (await service.authenticate(f"Bearer {fourth.credential}")).id == rs_id
    for grace in (timedelta(seconds=-1), timedelta(days=30, seconds=1)):
        with pytest.raises(ResourceServerValidationError) as caught:
            await service.rotate_credential(rs_id, grace=grace)
        assert caught.value.code == "invalid-grace"
    with pytest.raises(ResourceServerNotFound):
        await service.rotate_credential("rs_missing")


async def test_disabled_and_deleted_servers_cannot_authenticate() -> None:
    service, _, _ = _service()
    issued = await service.register(ResourceServerDraft("one", frozenset({R4})))
    rs_id = issued.resource_server.id
    disabled = await service.set_status(rs_id, ResourceServerStatus.DISABLED)
    assert disabled.status is ResourceServerStatus.DISABLED
    with pytest.raises(ResourceServerAuthenticationError):
        await service.authenticate(f"Bearer {issued.credential}")
    await service.set_status(rs_id, ResourceServerStatus.ACTIVE)
    assert (await service.authenticate(f"Bearer {issued.credential}")).id == rs_id
    await service.delete(rs_id)
    with pytest.raises(ResourceServerAuthenticationError):
        await service.authenticate(f"Bearer {issued.credential}")
    with pytest.raises(ResourceServerNotFound):
        await service.delete(rs_id)
    with pytest.raises(ResourceServerNotFound):
        await service.set_status(rs_id, ResourceServerStatus.ACTIVE)


@pytest.mark.smart("RFC7662-02")
async def test_malformed_and_mismatched_authorization_is_rejected() -> None:
    service, _, _ = _service()
    issued = await service.register(ResourceServerDraft("one", frozenset({R4})))
    other = await service.register(ResourceServerDraft("two", frozenset({R4})))
    for header in (
        None,
        "",
        "Bearer",
        "Bearer ",
        f"Digest {issued.credential}",
        "Basic !!!",
        "Basic " + base64.b64encode(b"no-colon").decode(),
        "Basic " + base64.b64encode(b"\xff:\xfe").decode(),
        _basic(other.resource_server.id, issued.credential),
        _basic(issued.resource_server.id, "frs_wrong"),
        "Bearer frs_wrong",
    ):
        with pytest.raises(ResourceServerAuthenticationError):
            await service.authenticate(header)


class _RacingResourceServers:
    """Delegates to the real repository but loses every update race."""

    def __init__(self, inner: ResourceServerRepository) -> None:
        self._inner = inner

    def __getattr__(self, name: str) -> object:
        return getattr(self._inner, name)

    async def update(self, record: ResourceServerRecord, *, expected_version: int) -> None:
        raise ResourceServerVersionConflict(record.id, expected_version)


class _RacingUnitOfWork:
    def __init__(self, inner: UnitOfWork) -> None:
        self._inner = inner
        self.resource_servers = _RacingResourceServers(inner.resource_servers)

    def __getattr__(self, name: str) -> object:
        return getattr(self._inner, name)


async def test_concurrent_update_in_storage_is_a_conflict() -> None:
    service, sessions, clock = _service()
    rs = (await service.register(ResourceServerDraft("one", frozenset({R4})))).resource_server

    @asynccontextmanager
    async def racing() -> AsyncGenerator[UnitOfWork]:
        async with sessions() as uow:
            yield cast("UnitOfWork", _RacingUnitOfWork(uow))

    raced = ResourceServerService(settings=registry_settings(), sessions=racing, clock=clock)
    with pytest.raises(ResourceServerConflict):
        await raced.set_status(rs.id, ResourceServerStatus.DISABLED)
