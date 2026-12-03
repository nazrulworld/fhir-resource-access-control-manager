"""PostgreSQL repository for registered resource servers (``fracm_resource_server``)."""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

from sqlalchemy import delete, insert, or_, select, update

from fracm.db.tables import resource_server as rs_t
from fracm.storage.errors import ResourceServerVersionConflict
from fracm.storage.records import ResourceServerRecord, ResourceServerState

if TYPE_CHECKING:
    from sqlalchemy import RowMapping
    from sqlalchemy.ext.asyncio import AsyncConnection

__all__ = ["SqlResourceServerRepository"]


def _record(m: RowMapping) -> ResourceServerRecord:
    return ResourceServerRecord(
        id=m["id"],
        name=m["name"],
        fhir_base_urls=frozenset(m["fhir_base_urls"]),
        status=cast("ResourceServerState", m["status"]),
        credential_digest=m["credential_digest"],
        created_at=m["created_at"],
        updated_at=m["updated_at"],
        version=m["version"],
        previous_digest=m["previous_digest"],
        previous_valid_until=m["previous_valid_until"],
    )


def _values(record: ResourceServerRecord) -> dict[str, object]:
    return {
        "name": record.name,
        "fhir_base_urls": sorted(record.fhir_base_urls),
        "status": record.status,
        "credential_digest": record.credential_digest,
        "previous_digest": record.previous_digest,
        "previous_valid_until": record.previous_valid_until,
        "created_at": record.created_at,
        "updated_at": record.updated_at,
        "version": record.version,
    }


class SqlResourceServerRepository:
    """Resource servers in ``fracm_resource_server``."""

    def __init__(self, connection: AsyncConnection) -> None:
        self._c = connection

    async def add(self, record: ResourceServerRecord) -> None:
        """Insert a resource server."""
        await self._c.execute(insert(rs_t).values(id=record.id, **_values(record)))

    async def get(self, rs_id: str) -> ResourceServerRecord | None:
        """Return the resource server, or None."""
        result = await self._c.execute(select(rs_t).where(rs_t.c.id == rs_id))
        m = result.mappings().first()
        return None if m is None else _record(m)

    async def list(self) -> list[ResourceServerRecord]:
        """Return every resource server ordered by creation time and id."""
        result = await self._c.execute(select(rs_t).order_by(rs_t.c.created_at, rs_t.c.id))
        return [_record(m) for m in result.mappings()]

    async def update(self, record: ResourceServerRecord, *, expected_version: int) -> None:
        """Replace a resource server with optimistic concurrency."""
        result = await self._c.execute(
            update(rs_t)
            .where(rs_t.c.id == record.id, rs_t.c.version == expected_version)
            .values(**_values(record))
        )
        if result.rowcount != 1:
            raise ResourceServerVersionConflict(record.id, expected_version)

    async def delete(self, rs_id: str) -> bool:
        """Delete a resource server."""
        result = await self._c.execute(delete(rs_t).where(rs_t.c.id == rs_id))
        return result.rowcount == 1

    async def find_by_digest(self, digest: bytes) -> ResourceServerRecord | None:
        """Return the resource server whose current or previous credential has ``digest``."""
        result = await self._c.execute(
            select(rs_t).where(
                or_(rs_t.c.credential_digest == digest, rs_t.c.previous_digest == digest)
            )
        )
        m = result.mappings().first()
        return None if m is None else _record(m)
