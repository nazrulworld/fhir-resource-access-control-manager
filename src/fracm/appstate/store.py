"""Where App State records live, **experimental** (feature 006 FR-018, research R2, R7)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from datetime import datetime

    from fracm.appstate.model import AppStateRecord, StateCode, StateCodeTrust, TrustContext

__all__ = ["AppStateStore"]


class AppStateStore(Protocol):
    """Persistence of App State records, **experimental**; replaceable by integrators (FR-018).

    fracm enforces every App State rule before calling the store. A store must match codes and
    subjects exactly and make :meth:`update` and :meth:`delete` atomic compare-and-set
    operations on the version (FR-004, FR-005).
    """

    async def create(self, record: AppStateRecord) -> None:
        """Insert a new record (its id is new)."""
        ...

    async def create_within(
        self,
        record: AppStateRecord,
        *,
        limit: int,
        trust: Sequence[StateCodeTrust],
        context: TrustContext,
    ) -> bool:
        """Insert ``record`` unless :meth:`count` for it already reaches ``limit``; atomic.

        The count and the insert must not interleave with another ``create_within`` for the
        same subject (or, for global records, the same ``fhir_base``), so concurrent creates
        cannot exceed ``limit``. Return False, inserting nothing, when the limit is reached.
        """
        ...

    async def search(
        self, code: StateCode, subject: str | None, *, fhir_base: str | None = None
    ) -> list[AppStateRecord]:
        """Return the records with exactly ``code`` and ``subject`` (None: global), by id.

        Global records match only when their ``fhir_base`` equals ``fhir_base``.
        """
        ...

    async def get(self, record_id: str) -> AppStateRecord | None:
        """Return the record, or None."""
        ...

    async def update(self, record: AppStateRecord, *, expected_version: int) -> bool:
        """Replace the record if it exists at ``expected_version``; False otherwise (atomic)."""
        ...

    async def delete(self, record_id: str, *, expected_version: int) -> bool:
        """Delete the record if it exists at ``expected_version``; False otherwise (atomic)."""
        ...

    async def count(
        self,
        subject: str | None,
        trust: Sequence[StateCodeTrust],
        context: TrustContext,
        *,
        fhir_base: str | None = None,
    ) -> int:
        """Count records of ``subject`` (None: global) whose code ``trust`` matches in ``context``.

        Global records count only when their ``fhir_base`` equals ``fhir_base``.

        Implementations may pre-filter, but every counted record must satisfy
        :meth:`StateCodeTrust.matches` for some entry (data-model.md §6).
        """
        ...

    async def codes(self) -> list[StateCode]:
        """Return the distinct stored codes."""
        ...

    async def delete_code(self, code: StateCode) -> int:
        """Delete every record with ``code``; return how many were deleted."""
        ...

    async def orphans(self) -> Mapping[StateCode, datetime]:
        """Return the codes marked as trusted by no app, with the time they were first seen so."""
        ...

    async def mark_orphan(self, code: StateCode, since: datetime) -> None:
        """Mark ``code`` as trusted by no app since ``since`` (keeps an existing mark)."""
        ...

    async def clear_orphan(self, code: StateCode) -> None:
        """Remove the mark of ``code``, if any."""
        ...
