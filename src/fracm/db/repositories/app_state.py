"""PostgreSQL App State store (feature 006, experimental, research R7, R9, R13)."""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import TYPE_CHECKING, cast

from sqlalchemy import and_, delete, false, insert, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncConnection

from fracm.appstate.model import AppStateRecord, StateCode
from fracm.db.tables import app_state as state_t
from fracm.db.tables import app_state_orphan as orphan_t

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, Mapping, Sequence
    from datetime import datetime

    from pydantic import JsonValue
    from sqlalchemy import ColumnElement, RowMapping
    from sqlalchemy.ext.asyncio import AsyncEngine

    from fracm.appstate.model import StateCodeTrust, TrustContext

__all__ = ["SqlAppStateStore"]


def _record(m: RowMapping) -> AppStateRecord:
    return AppStateRecord(
        id=cast("str", m["id"]),
        version=cast("int", m["version"]),
        code=StateCode(cast("str", m["code_system"]), cast("str", m["code_value"])),
        subject=cast("str | None", m["subject"]),
        resource=cast("Mapping[str, JsonValue]", m["resource"]),
        last_updated=cast("datetime", m["last_updated"]),
    )


def _values(record: AppStateRecord) -> dict[str, object]:
    return {
        "code_system": record.code.system,
        "code_value": record.code.code,
        "subject": record.subject,
        "version": record.version,
        "resource": dict(record.resource),
        "last_updated": record.last_updated,
    }


def _subject_is(subject: str | None) -> ColumnElement[bool]:
    column = state_t.c.subject
    return column.is_(None) if subject is None else column == subject


def _like_escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _trust_filter(trust: StateCodeTrust) -> ColumnElement[bool]:
    """Pre-filter for one trust entry; every candidate is re-checked with ``matches``."""
    system = state_t.c.code_system
    if trust.system is not None:
        condition = system == trust.system
    else:
        origin = cast("str", trust.system_origin)
        condition = or_(system == origin, system.like(f"{_like_escape(origin)}/%", escape="\\"))
    if trust.code is not None:
        condition = and_(condition, state_t.c.code_value == trust.code)
    return condition


class SqlAppStateStore:
    """App State records in ``fracm_app_state``, **experimental** (feature 006).

    Args:
        bind: An engine (each operation is its own transaction) or a connection (each
            operation is a SAVEPOINT inside the connection's transaction, as in
            :func:`fracm.db.session_provider`).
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

    async def create(self, record: AppStateRecord) -> None:
        """Insert a new record."""
        async with self._connection() as c:
            await c.execute(insert(state_t).values(id=record.id, **_values(record)))

    async def search(self, code: StateCode, subject: str | None) -> list[AppStateRecord]:
        """Return the records with exactly ``code`` and ``subject``, sorted by id."""
        query = (
            select(state_t)
            .where(
                state_t.c.code_system == code.system,
                state_t.c.code_value == code.code,
                _subject_is(subject),
            )
            .order_by(state_t.c.id)
        )
        async with self._connection() as c:
            rows = (await c.execute(query)).mappings().all()
        return [_record(m) for m in rows]

    async def get(self, record_id: str) -> AppStateRecord | None:
        """Return the record, or None."""
        async with self._connection() as c:
            row = (
                (await c.execute(select(state_t).where(state_t.c.id == record_id)))
                .mappings()
                .first()
            )
        return None if row is None else _record(row)

    async def update(self, record: AppStateRecord, *, expected_version: int) -> bool:
        """Replace the record if it is at ``expected_version`` (one conditional UPDATE)."""
        statement = (
            update(state_t)
            .where(state_t.c.id == record.id, state_t.c.version == expected_version)
            .values(**_values(record))
        )
        async with self._connection() as c:
            result = await c.execute(statement)
        return result.rowcount == 1

    async def delete(self, record_id: str, *, expected_version: int) -> bool:
        """Delete the record if it is at ``expected_version`` (one conditional DELETE)."""
        statement = delete(state_t).where(
            state_t.c.id == record_id, state_t.c.version == expected_version
        )
        async with self._connection() as c:
            result = await c.execute(statement)
        return result.rowcount == 1

    async def count(
        self, subject: str | None, trust: Sequence[StateCodeTrust], context: TrustContext
    ) -> int:
        """Count records of ``subject`` whose code ``trust`` matches in ``context``."""
        relevant = [t for t in trust if context in t.contexts]
        condition = or_(false(), *(_trust_filter(t) for t in relevant))
        query = select(state_t.c.code_system, state_t.c.code_value).where(
            _subject_is(subject), condition
        )
        async with self._connection() as c:
            rows = (await c.execute(query)).all()
        codes = (StateCode(system, value) for system, value in rows)
        return sum(1 for code in codes if any(t.matches(code, context) for t in relevant))

    async def codes(self) -> list[StateCode]:
        """Return the distinct stored codes."""
        query = (
            select(state_t.c.code_system, state_t.c.code_value)
            .distinct()
            .order_by(state_t.c.code_system, state_t.c.code_value)
        )
        async with self._connection() as c:
            rows = (await c.execute(query)).all()
        return [StateCode(system, value) for system, value in rows]

    async def delete_code(self, code: StateCode) -> int:
        """Delete every record with ``code``."""
        statement = delete(state_t).where(
            state_t.c.code_system == code.system, state_t.c.code_value == code.code
        )
        async with self._connection() as c:
            result = await c.execute(statement)
        return result.rowcount

    async def orphans(self) -> Mapping[StateCode, datetime]:
        """Return the orphan marks."""
        async with self._connection() as c:
            rows = (await c.execute(select(orphan_t))).mappings().all()
        return {StateCode(m["code_system"], m["code_value"]): m["orphaned_since"] for m in rows}

    async def mark_orphan(self, code: StateCode, since: datetime) -> None:
        """Mark ``code``, keeping an existing mark."""
        statement = (
            pg_insert(orphan_t)
            .values(code_system=code.system, code_value=code.code, orphaned_since=since)
            .on_conflict_do_nothing()
        )
        async with self._connection() as c:
            await c.execute(statement)

    async def clear_orphan(self, code: StateCode) -> None:
        """Remove the mark of ``code``."""
        statement = delete(orphan_t).where(
            orphan_t.c.code_system == code.system, orphan_t.c.code_value == code.code
        )
        async with self._connection() as c:
            await c.execute(statement)
