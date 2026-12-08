"""PostgreSQL brand store (feature 008 research R5; data-model.md §6).

Every commit runs in one transaction that first locks the single ``fracm_brand_state`` row with
``SELECT … FOR UPDATE``, so commits are serialised across processes and the compare-and-set on
the revision is race-free. Reads take the same row ``FOR SHARE``, so a snapshot never mixes two
commits. Brands and endpoints are stored as JSON documents in the admin representation
(:mod:`fracm.brands.codec`) beside their keys.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from dataclasses import replace
from typing import TYPE_CHECKING, TypeVar, cast

from sqlalchemy import and_, delete, insert, select, update
from sqlalchemy.ext.asyncio import AsyncConnection

from fracm.brands.codec import brand_from_json, endpoint_from_json, to_json
from fracm.brands.errors import BrandStoreConflict
from fracm.brands.model import BrandBundle, BrandData, DiscoveryLink, Identifier
from fracm.brands.store import apply_changes
from fracm.db.tables import brand as brand_t
from fracm.db.tables import brand_bundle as bundle_t
from fracm.db.tables import brand_endpoint as endpoint_t
from fracm.db.tables import brand_link as link_t
from fracm.db.tables import brand_state as state_t

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, Callable, Mapping, Sequence
    from datetime import datetime

    from sqlalchemy import ColumnElement, RowMapping, Table
    from sqlalchemy.ext.asyncio import AsyncEngine

    from fracm.brands.model import Brand, BrandEndpoint
    from fracm.brands.store import BrandChange

__all__ = ["SqlBrandStore"]

K = TypeVar("K")
V = TypeVar("V")


def _bundle(m: RowMapping) -> BrandBundle:
    return BrandBundle(
        id=cast("str", m["id"]),
        name=cast("str", m["name"]),
        url=cast("str | None", m["url"]),
        resource_base=cast("str | None", m["resource_base"]),
        changed_at=cast("datetime", m["changed_at"]),
        version=cast("int", m["version"]),
        created_at=cast("datetime", m["created_at"]),
        updated_at=cast("datetime", m["updated_at"]),
    )


def _link(m: RowMapping) -> DiscoveryLink:
    value = cast("str | None", m["identifier_value"])
    return DiscoveryLink(
        fhir_base_url=cast("str", m["fhir_base_url"]),
        bundle_id=cast("str", m["bundle_id"]),
        identifier=(
            None if value is None else Identifier(value, cast("str | None", m["identifier_system"]))
        ),
        version=cast("int", m["version"]),
        updated_at=cast("datetime", m["updated_at"]),
    )


def _bundle_values(b: BrandBundle) -> dict[str, object]:
    return {
        "id": b.id,
        "name": b.name,
        "url": b.url,
        "resource_base": b.resource_base,
        "changed_at": b.changed_at,
        "version": b.version,
        "created_at": b.created_at,
        "updated_at": b.updated_at,
    }


def _brand_values(b: Brand) -> dict[str, object]:
    return {
        "bundle_id": b.bundle_id,
        "id": b.id,
        "status": b.status.value,
        "document": to_json(b),
        "version": b.version,
        "created_at": b.created_at,
        "updated_at": b.updated_at,
    }


def _endpoint_values(e: BrandEndpoint) -> dict[str, object]:
    return {
        "bundle_id": e.bundle_id,
        "id": e.id,
        "status": e.status.value,
        "served_base_url": e.served_base_url,
        "document": to_json(e),
        "version": e.version,
        "created_at": e.created_at,
        "updated_at": e.updated_at,
    }


def _link_values(x: DiscoveryLink) -> dict[str, object]:
    return {
        "fhir_base_url": x.fhir_base_url,
        "bundle_id": x.bundle_id,
        "identifier_system": None if x.identifier is None else x.identifier.system,
        "identifier_value": None if x.identifier is None else x.identifier.value,
        "version": x.version,
        "updated_at": x.updated_at,
    }


class SqlBrandStore:
    """Brand data in the ``fracm_brand_*`` tables (migration ``0008``).

    Args:
        bind: An engine (each operation is its own transaction) or a connection (each
            operation is a SAVEPOINT inside the connection's transaction).
    """

    def __init__(self, bind: AsyncEngine | AsyncConnection) -> None:
        self._bind = bind

    @asynccontextmanager
    async def _connection(self) -> AsyncGenerator[AsyncConnection]:
        if isinstance(self._bind, AsyncConnection):
            async with self._bind.begin_nested():
                yield self._bind
        else:
            async with self._bind.begin() as connection:
                yield connection

    async def revision(self) -> int:
        """Return the current revision."""
        async with self._connection() as c:
            value = (await c.execute(select(state_t.c.revision))).scalar_one()
        return int(value)

    async def load(self) -> BrandData:
        """Return a consistent snapshot (the revision row is held ``FOR SHARE`` meanwhile)."""
        async with self._connection() as c:
            return await self._load(c, exclusive=False)

    async def _load(self, c: AsyncConnection, *, exclusive: bool) -> BrandData:
        lock = select(state_t.c.revision).with_for_update(read=not exclusive)
        revision = int((await c.execute(lock)).scalar_one())
        bundles = (await c.execute(select(bundle_t).order_by(bundle_t.c.id))).mappings().all()
        brands = (
            (
                await c.execute(
                    select(
                        brand_t.c.bundle_id,
                        brand_t.c.document,
                        brand_t.c.version,
                        brand_t.c.created_at,
                        brand_t.c.updated_at,
                    ).order_by(brand_t.c.bundle_id, brand_t.c.id)
                )
            )
            .mappings()
            .all()
        )
        endpoints = (
            (
                await c.execute(
                    select(
                        endpoint_t.c.bundle_id,
                        endpoint_t.c.document,
                        endpoint_t.c.version,
                        endpoint_t.c.created_at,
                        endpoint_t.c.updated_at,
                    ).order_by(endpoint_t.c.bundle_id, endpoint_t.c.id)
                )
            )
            .mappings()
            .all()
        )
        links = (await c.execute(select(link_t).order_by(link_t.c.fhir_base_url))).mappings().all()
        return BrandData(
            revision=revision,
            bundles=tuple(_bundle(m) for m in bundles),
            brands=tuple(_brand(m) for m in brands),
            endpoints=tuple(_endpoint(m) for m in endpoints),
            links=tuple(_link(m) for m in links),
        )

    async def commit(
        self, changes: Sequence[BrandChange], *, expected_revision: int, now: datetime
    ) -> int:
        """Apply ``changes`` atomically (see :func:`fracm.brands.store.apply_changes`).

        Raises:
            BrandStoreConflict: The revision is no longer ``expected_revision``.
        """
        async with self._connection() as c:
            before = await self._load(c, exclusive=True)
            if before.revision != expected_revision:
                raise BrandStoreConflict
            after = apply_changes(before, changes, now)
            await _write(c, before, after)
            await c.execute(update(state_t).values(revision=after.revision, changed_at=now))
        return after.revision


def _brand(m: RowMapping) -> Brand:
    entity = brand_from_json(m["document"], cast("str", m["bundle_id"]))
    return replace(
        entity,
        version=cast("int", m["version"]),
        created_at=cast("datetime", m["created_at"]),
        updated_at=cast("datetime", m["updated_at"]),
    )


def _endpoint(m: RowMapping) -> BrandEndpoint:
    entity = endpoint_from_json(m["document"], cast("str", m["bundle_id"]))
    return replace(
        entity,
        version=cast("int", m["version"]),
        created_at=cast("datetime", m["created_at"]),
        updated_at=cast("datetime", m["updated_at"]),
    )


def _brand_key(key: tuple[str, str]) -> ColumnElement[bool]:
    return and_(brand_t.c.bundle_id == key[0], brand_t.c.id == key[1])


def _endpoint_key(key: tuple[str, str]) -> ColumnElement[bool]:
    return and_(endpoint_t.c.bundle_id == key[0], endpoint_t.c.id == key[1])


async def _sync(
    c: AsyncConnection,
    table: Table,
    old: Mapping[K, V],
    new: Mapping[K, V],
    where: Callable[[K], ColumnElement[bool]],
    values: Callable[[V], dict[str, object]],
) -> None:
    """Insert new rows and update changed ones."""
    for key, entity in new.items():
        if key not in old:
            await c.execute(insert(table).values(**values(entity)))
        elif old[key] != entity:
            await c.execute(update(table).where(where(key)).values(**values(entity)))


async def _delete_missing(
    c: AsyncConnection,
    table: Table,
    old: Mapping[K, V],
    new: Mapping[K, V],
    where: Callable[[K], ColumnElement[bool]],
) -> None:
    for key in old.keys() - new.keys():
        await c.execute(delete(table).where(where(key)))


async def _write(c: AsyncConnection, before: BrandData, after: BrandData) -> None:
    """Write the difference between two snapshots (children deleted first, parents first in)."""
    links = ({x.fhir_base_url: x for x in before.links}, {x.fhir_base_url: x for x in after.links})
    brands = (
        {(b.bundle_id, b.id): b for b in before.brands},
        {(b.bundle_id, b.id): b for b in after.brands},
    )
    endpoints = (
        {(e.bundle_id, e.id): e for e in before.endpoints},
        {(e.bundle_id, e.id): e for e in after.endpoints},
    )
    bundles = ({b.id: b for b in before.bundles}, {b.id: b for b in after.bundles})

    def link_key(key: str) -> ColumnElement[bool]:
        return link_t.c.fhir_base_url == key

    def bundle_key(key: str) -> ColumnElement[bool]:
        return bundle_t.c.id == key

    await _delete_missing(c, link_t, *links, link_key)
    await _delete_missing(c, brand_t, *brands, _brand_key)
    await _delete_missing(c, endpoint_t, *endpoints, _endpoint_key)
    await _delete_missing(c, bundle_t, *bundles, bundle_key)
    await _sync(c, bundle_t, *bundles, bundle_key, _bundle_values)
    await _sync(c, brand_t, *brands, _brand_key, _brand_values)
    await _sync(c, endpoint_t, *endpoints, _endpoint_key, _endpoint_values)
    await _sync(c, link_t, *links, link_key, _link_values)
