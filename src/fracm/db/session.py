"""Engine creation and the SQL session provider."""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import TYPE_CHECKING

from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, create_async_engine

from fracm.db.repositories import SqlUnitOfWork

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator

    from fracm.clients.ports import SessionProvider, UnitOfWork

__all__ = ["create_engine", "session_provider"]


def create_engine(
    url: str, *, pool_size: int = 5, max_overflow: int = 10, echo: bool = False
) -> AsyncEngine:
    """Create an async engine for a ``postgresql+asyncpg://`` URL."""
    return create_async_engine(
        url, pool_size=pool_size, max_overflow=max_overflow, echo=echo, pool_pre_ping=True
    )


def session_provider(bind: AsyncEngine | AsyncConnection) -> SessionProvider:
    """Return a :class:`~fracm.clients.ports.SessionProvider` for ``bind``.

    With an engine, each unit of work is its own transaction on a pooled connection. With a
    connection, each unit of work is a SAVEPOINT inside that connection's transaction. Tests
    use this, and so can integrators who want fracm's changes inside their own transaction.
    """

    @asynccontextmanager
    async def open_unit_of_work() -> AsyncGenerator[UnitOfWork]:
        if isinstance(bind, AsyncConnection):
            async with bind.begin_nested():
                yield SqlUnitOfWork(bind)
        else:
            async with bind.begin() as connection:
                yield SqlUnitOfWork(connection)

    return open_unit_of_work
