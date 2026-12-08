"""In-memory brand store for tests and demos (feature 008 research R5)."""

from __future__ import annotations

from typing import TYPE_CHECKING

import anyio

from fracm.brands.errors import BrandStoreConflict
from fracm.brands.model import BrandData
from fracm.brands.store import apply_changes

if TYPE_CHECKING:
    from collections.abc import Sequence
    from datetime import datetime

    from fracm.brands.store import BrandChange

__all__ = ["InMemoryBrandStore"]


class InMemoryBrandStore:
    """Keeps one immutable :class:`BrandData` snapshot, replaced under one lock per commit.

    Data is lost when the process ends; use :class:`fracm.db.repositories.brands.SqlBrandStore`
    in production.
    """

    def __init__(self) -> None:
        self._data = BrandData(revision=0)
        self._lock = anyio.Lock()

    async def revision(self) -> int:
        """Return the current revision."""
        return self._data.revision

    async def load(self) -> BrandData:
        """Return the current snapshot (immutable, so it is shared without copying)."""
        return self._data

    async def commit(
        self, changes: Sequence[BrandChange], *, expected_revision: int, now: datetime
    ) -> int:
        """Apply ``changes`` atomically (see :func:`fracm.brands.store.apply_changes`).

        Raises:
            BrandStoreConflict: The revision is no longer ``expected_revision``.
        """
        async with self._lock:
            if self._data.revision != expected_revision:
                raise BrandStoreConflict
            self._data = apply_changes(self._data, changes, now)
            return self._data.revision
