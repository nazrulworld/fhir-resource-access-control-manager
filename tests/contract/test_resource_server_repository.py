"""Contract tests for the resource-server repository (memory and PostgreSQL)."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING
from uuid import uuid4

import pytest

from fracm.clients import token_digest
from fracm.storage.errors import ResourceServerVersionConflict
from fracm.storage.records import ResourceServerRecord

if TYPE_CHECKING:
    from fracm.storage import SessionProvider

pytestmark = pytest.mark.anyio
NOW = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)


def _record(**overrides: object) -> ResourceServerRecord:
    data: dict[str, object] = {
        "id": f"rs_{uuid4().hex[:22]}",
        "name": "FHIR server",
        "fhir_base_urls": frozenset({"https://ehr.example.org/r4", "https://ehr.example.org/r5"}),
        "status": "active",
        "credential_digest": token_digest(str(uuid4())),
        "created_at": NOW,
        "updated_at": NOW,
        "version": 1,
    }
    data.update(overrides)
    return ResourceServerRecord(**data)  # type: ignore[arg-type]


async def test_crud_and_ordering(sessions: SessionProvider) -> None:
    second = _record(id="rs_b", created_at=NOW + timedelta(minutes=1))
    first = _record(id="rs_a")
    async with sessions() as uow:
        await uow.resource_servers.add(second)
        await uow.resource_servers.add(first)
    async with sessions() as uow:
        assert await uow.resource_servers.get("rs_a") == first
        assert await uow.resource_servers.get("missing") is None
        assert [r.id for r in await uow.resource_servers.list()] == ["rs_a", "rs_b"]
        changed = replace(first, name="Renamed", status="disabled", version=2)
        await uow.resource_servers.update(changed, expected_version=1)
        assert await uow.resource_servers.get("rs_a") == changed
        with pytest.raises(ResourceServerVersionConflict):
            await uow.resource_servers.update(replace(changed, version=3), expected_version=1)
        with pytest.raises(ResourceServerVersionConflict):
            await uow.resource_servers.update(_record(id="ghost"), expected_version=1)
        assert await uow.resource_servers.delete("rs_a")
        assert not await uow.resource_servers.delete("rs_a")
        assert await uow.resource_servers.get("rs_a") is None


async def test_find_by_current_or_previous_digest(sessions: SessionProvider) -> None:
    current, previous = token_digest("current"), token_digest("previous")
    record = _record(
        credential_digest=current,
        previous_digest=previous,
        previous_valid_until=NOW + timedelta(hours=1),
    )
    async with sessions() as uow:
        await uow.resource_servers.add(record)
    async with sessions() as uow:
        assert await uow.resource_servers.find_by_digest(current) == record
        assert await uow.resource_servers.find_by_digest(previous) == record
        assert await uow.resource_servers.find_by_digest(token_digest("other")) is None


def test_repr_hides_digests() -> None:
    record = _record(previous_digest=b"secret-digest")
    assert "credential_digest" not in repr(record)
    assert "secret-digest" not in repr(record)
