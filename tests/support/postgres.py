"""PostgreSQL fixtures backed by testcontainers (research R11).

The container starts lazily, the first time a ``postgres``-marked test needs it, so runs that
only touch the in-memory backend never start Docker. Each test works inside one outer
transaction that is rolled back afterwards.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import TYPE_CHECKING

import pytest

from fracm.clients import InMemorySessionProvider

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, AsyncIterator, Iterator

    from sqlalchemy.ext.asyncio import AsyncEngine
    from testcontainers.community.postgres import PostgresContainer

    from fracm.clients.ports import SessionProvider


class PostgresServer:
    """Starts one ``postgres:17`` container on first use."""

    def __init__(self) -> None:
        self._container: PostgresContainer | None = None
        self._url: str | None = None

    def url(self) -> str:
        """Return an asyncpg URL, starting the container if needed (skips without Docker)."""
        if self._url is None:
            from docker.errors import DockerException  # noqa: PLC0415
            from testcontainers.community.postgres import PostgresContainer  # noqa: PLC0415

            container = PostgresContainer("postgres:17", driver=None)
            try:
                container.start()
            except DockerException as exc:  # pragma: no cover - depends on the machine
                pytest.skip(f"Docker not available: {exc}")
            self._container = container
            host = container.get_container_host_ip()
            port = container.get_exposed_port(5432)
            self._url = (
                f"postgresql+asyncpg://{container.username}:{container.password}"
                f"@{host}:{port}/{container.dbname}"
            )
        return self._url

    def stop(self) -> None:
        """Stop the container if it was started."""
        if self._container is not None:
            self._container.stop()


class EnginePool:
    """Creates one migrated engine per URL and disposes them at the end of the session."""

    def __init__(self) -> None:
        self._engines: dict[str, AsyncEngine] = {}

    async def get(self, url: str) -> AsyncEngine:
        """Return a migrated engine for ``url``."""
        if url not in self._engines:
            from fracm.db import create_engine, upgrade  # noqa: PLC0415

            engine = create_engine(url)
            await upgrade(engine)
            self._engines[url] = engine
        return self._engines[url]

    async def dispose(self) -> None:
        """Dispose every engine."""
        for engine in self._engines.values():
            await engine.dispose()


@pytest.fixture(scope="session")
def postgres_server() -> Iterator[PostgresServer]:
    """Session-wide lazy PostgreSQL container."""
    server = PostgresServer()
    try:
        yield server
    finally:
        server.stop()


@pytest.fixture(scope="session")
async def engine_pool() -> AsyncIterator[EnginePool]:
    """Session-wide engine pool."""
    pool = EnginePool()
    try:
        yield pool
    finally:
        await pool.dispose()


@pytest.fixture
async def pg_engine(postgres_server: PostgresServer, engine_pool: EnginePool) -> AsyncEngine:
    """Return a migrated engine (tests using it must be marked ``postgres``)."""
    return await engine_pool.get(postgres_server.url())


@asynccontextmanager
async def rollback_sessions(engine: AsyncEngine) -> AsyncGenerator[SessionProvider]:
    """Yield a session provider whose work is rolled back when the context exits."""
    from fracm.db import session_provider  # noqa: PLC0415

    async with engine.connect() as connection:
        transaction = await connection.begin()
        try:
            yield session_provider(connection)
        finally:
            await transaction.rollback()


@pytest.fixture(params=["memory", pytest.param("postgres", marks=pytest.mark.postgres)])
async def sessions(
    request: pytest.FixtureRequest, postgres_server: PostgresServer, engine_pool: EnginePool
) -> AsyncIterator[SessionProvider]:
    """Run a test once on the in-memory backend and once on PostgreSQL."""
    if request.param == "memory":
        yield InMemorySessionProvider()
        return
    engine = await engine_pool.get(postgres_server.url())
    async with rollback_sessions(engine) as provider:
        yield provider
