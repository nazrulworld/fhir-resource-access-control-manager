"""In-memory App State store for tests and demos, **experimental** (feature 006 research R7)."""

from __future__ import annotations

from typing import TYPE_CHECKING

import anyio

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from datetime import datetime

    from fracm.appstate.model import AppStateRecord, StateCode, StateCodeTrust, TrustContext

__all__ = ["InMemoryAppStateStore"]


class InMemoryAppStateStore:
    """Keeps App State records in a dict, **experimental**; changes are serialised by one lock.

    Data is lost when the process ends; use :class:`fracm.db.SqlAppStateStore` in production.
    """

    def __init__(self) -> None:
        self._records: dict[str, AppStateRecord] = {}
        self._orphans: dict[StateCode, datetime] = {}
        self._lock = anyio.Lock()

    async def create(self, record: AppStateRecord) -> None:
        """Insert a new record."""
        async with self._lock:
            self._insert(record)

    def _insert(self, record: AppStateRecord) -> None:
        if record.id in self._records:
            msg = "the record id already exists"
            raise ValueError(msg)
        self._records[record.id] = record

    async def create_within(
        self,
        record: AppStateRecord,
        *,
        limit: int,
        trust: Sequence[StateCodeTrust],
        context: TrustContext,
    ) -> bool:
        """Insert ``record`` unless the count for its subject reaches ``limit`` (under the lock)."""
        async with self._lock:
            if self._count(record.subject, trust, context, record.fhir_base) >= limit:
                return False
            self._insert(record)
            return True

    async def search(
        self, code: StateCode, subject: str | None, *, fhir_base: str | None = None
    ) -> list[AppStateRecord]:
        """Return the records with exactly ``code`` and ``subject``, sorted by id."""
        found = [
            r
            for r in self._records.values()
            if r.code == code and _same_owner(r, subject, fhir_base)
        ]
        return sorted(found, key=lambda r: r.id)

    async def get(self, record_id: str) -> AppStateRecord | None:
        """Return the record, or None."""
        return self._records.get(record_id)

    async def update(self, record: AppStateRecord, *, expected_version: int) -> bool:
        """Replace the record if it is at ``expected_version``."""
        async with self._lock:
            current = self._records.get(record.id)
            if current is None or current.version != expected_version:
                return False
            self._records[record.id] = record
            return True

    async def delete(self, record_id: str, *, expected_version: int) -> bool:
        """Delete the record if it is at ``expected_version``."""
        async with self._lock:
            current = self._records.get(record_id)
            if current is None or current.version != expected_version:
                return False
            del self._records[record_id]
            return True

    async def count(
        self,
        subject: str | None,
        trust: Sequence[StateCodeTrust],
        context: TrustContext,
        *,
        fhir_base: str | None = None,
    ) -> int:
        """Count records of ``subject`` whose code ``trust`` matches in ``context``."""
        return self._count(subject, trust, context, fhir_base)

    def _count(
        self,
        subject: str | None,
        trust: Sequence[StateCodeTrust],
        context: TrustContext,
        fhir_base: str | None,
    ) -> int:
        return sum(
            1
            for r in self._records.values()
            if _same_owner(r, subject, fhir_base) and any(t.matches(r.code, context) for t in trust)
        )

    async def codes(self) -> list[StateCode]:
        """Return the distinct stored codes."""
        return sorted({r.code for r in self._records.values()}, key=str)

    async def delete_code(self, code: StateCode) -> int:
        """Delete every record with ``code``."""
        async with self._lock:
            doomed = [i for i, r in self._records.items() if r.code == code]
            for record_id in doomed:
                del self._records[record_id]
            return len(doomed)

    async def orphans(self) -> Mapping[StateCode, datetime]:
        """Return the orphan marks."""
        return dict(self._orphans)

    async def mark_orphan(self, code: StateCode, since: datetime) -> None:
        """Mark ``code``, keeping an existing mark."""
        self._orphans.setdefault(code, since)

    async def clear_orphan(self, code: StateCode) -> None:
        """Remove the mark of ``code``."""
        self._orphans.pop(code, None)


def _same_owner(record: AppStateRecord, subject: str | None, fhir_base: str | None) -> bool:
    """Match the subject; global records also match on their FHIR base."""
    if record.subject != subject:
        return False
    return subject is not None or record.fhir_base == fhir_base
