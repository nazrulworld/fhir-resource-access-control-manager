"""Migrations and schema drift (T032). These need Docker."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from sqlalchemy import Column, Integer, Table, inspect

from fracm.db import (
    MigrationDriftError,
    alembic_config,
    check,
    create_engine,
    downgrade,
    metadata,
    upgrade,
)
from fracm.db.__main__ import main

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncEngine

    from tests.support.postgres import PostgresServer

pytestmark = [pytest.mark.anyio, pytest.mark.postgres]

TABLES = {"fracm_client", "fracm_registration_access_token", "fracm_initial_access_token"}
AUTHZ_TABLES = {
    "fracm_signing_key",
    "fracm_auth_session",
    "fracm_authorization_transaction",
    "fracm_launch",
    "fracm_authorization_code",
    "fracm_access_token",
    "fracm_refresh_family",
    "fracm_refresh_token",
    "fracm_client_assertion_jti",
    "fracm_consent",
}


async def _tables(engine: AsyncEngine) -> set[str]:
    async with engine.connect() as connection:
        return set(await connection.run_sync(lambda c: inspect(c).get_table_names()))


async def test_upgrade_creates_tables_and_matches_metadata(pg_engine: AsyncEngine) -> None:
    assert await _tables(pg_engine) >= TABLES
    assert "fracm_alembic_version" in await _tables(pg_engine)
    await check(pg_engine)
    async with pg_engine.connect() as connection:
        indexes = await connection.run_sync(lambda c: inspect(c).get_indexes("fracm_client"))
    assert {i["name"] for i in indexes} == {
        "ix_fracm_client_status_type",
        "ix_fracm_client_created",
    }


async def _columns(engine: AsyncEngine, table: str) -> set[str]:
    async with engine.connect() as connection:
        columns = await connection.run_sync(lambda c: inspect(c).get_columns(table))
    return {c["name"] for c in columns}


async def test_feature_003_schema(pg_engine: AsyncEngine) -> None:
    assert await _tables(pg_engine) >= AUTHZ_TABLES
    assert "pre_authorized" in await _columns(pg_engine, "fracm_client")
    async with pg_engine.connect() as connection:
        indexes = await connection.run_sync(lambda c: inspect(c).get_indexes("fracm_access_token"))
    assert {i["name"] for i in indexes} >= {
        "ix_fracm_access_token_code_id",
        "ix_fracm_access_token_refresh_family_id",
        "ix_fracm_access_token_expires_at",
    }


async def test_feature_003_downgrade_round_trip(postgres_server: PostgresServer) -> None:
    engine = create_engine(postgres_server.url())
    try:
        await upgrade(engine)
        await downgrade(engine, "0002")
        assert not (AUTHZ_TABLES & await _tables(engine))
        assert "pre_authorized" not in await _columns(engine, "fracm_client")
        await upgrade(engine)
        assert await _tables(engine) >= AUTHZ_TABLES
        await check(engine)
    finally:
        await engine.dispose()


async def _index_names(engine: AsyncEngine, table: str) -> set[str]:
    async with engine.connect() as connection:
        indexes = await connection.run_sync(lambda c: inspect(c).get_indexes(table))
    return {str(i["name"]) for i in indexes}


async def test_feature_004_schema(pg_engine: AsyncEngine) -> None:
    assert "fracm_resource_server" in await _tables(pg_engine)
    assert await _index_names(pg_engine, "fracm_access_token") >= {
        "ix_fracm_access_token_user_id",
        "ix_fracm_access_token_client_id",
    }
    assert await _index_names(pg_engine, "fracm_refresh_family") >= {
        "ix_fracm_refresh_family_user_id",
        "ix_fracm_refresh_family_client_id",
    }
    assert "ix_fracm_consent_client_id" in await _index_names(pg_engine, "fracm_consent")


async def test_feature_004_downgrade_round_trip(postgres_server: PostgresServer) -> None:
    engine = create_engine(postgres_server.url())
    try:
        await upgrade(engine)
        await downgrade(engine, "0004")
        assert "fracm_resource_server" not in await _tables(engine)
        assert "ix_fracm_access_token_user_id" not in await _index_names(
            engine, "fracm_access_token"
        )
        await upgrade(engine)
        assert "fracm_resource_server" in await _tables(engine)
        await check(engine)
    finally:
        await engine.dispose()


APP_STATE_TABLES = {"fracm_app_state", "fracm_app_state_orphan"}


async def test_feature_006_schema(pg_engine: AsyncEngine) -> None:
    assert await _tables(pg_engine) >= APP_STATE_TABLES
    assert "app_state_trust" in await _columns(pg_engine, "fracm_client")
    assert "ix_fracm_app_state_code_subject" in await _index_names(pg_engine, "fracm_app_state")


async def test_feature_006_downgrade_round_trip(postgres_server: PostgresServer) -> None:
    engine = create_engine(postgres_server.url())
    try:
        await upgrade(engine)
        await downgrade(engine, "0005")
        assert not (APP_STATE_TABLES & await _tables(engine))
        assert "app_state_trust" not in await _columns(engine, "fracm_client")
        await upgrade(engine)
        assert await _tables(engine) >= APP_STATE_TABLES
        await check(engine)
    finally:
        await engine.dispose()


BRAND_TABLES = {
    "fracm_brand_state",
    "fracm_brand_bundle",
    "fracm_brand",
    "fracm_brand_endpoint",
    "fracm_brand_link",
}


async def test_feature_008_schema(pg_engine: AsyncEngine) -> None:
    from fracm.db import SqlBrandStore  # noqa: PLC0415

    assert await _tables(pg_engine) >= BRAND_TABLES
    assert await SqlBrandStore(pg_engine).revision() >= 0


async def test_feature_008_downgrade_round_trip(postgres_server: PostgresServer) -> None:
    from fracm.db import SqlBrandStore  # noqa: PLC0415

    engine = create_engine(postgres_server.url())
    try:
        await upgrade(engine)
        await downgrade(engine, "0007")
        assert not (BRAND_TABLES & await _tables(engine))
        await upgrade(engine)
        assert await _tables(engine) >= BRAND_TABLES
        assert await SqlBrandStore(engine).revision() == 0
        await check(engine)
    finally:
        await engine.dispose()


async def test_downgrade_and_upgrade_round_trip(postgres_server: PostgresServer) -> None:
    engine = create_engine(postgres_server.url())
    try:
        await upgrade(engine)
        await downgrade(engine, "0001")
        assert "fracm_initial_access_token" not in await _tables(engine)
        await downgrade(engine, "base")
        assert not (TABLES & await _tables(engine))
        await upgrade(engine)
        assert await _tables(engine) >= TABLES
    finally:
        await engine.dispose()


async def test_drift_is_detected(pg_engine: AsyncEngine) -> None:
    extra = Table("fracm_unmigrated", metadata, Column("id", Integer, primary_key=True))
    try:
        with pytest.raises(MigrationDriftError):
            await check(pg_engine)
    finally:
        metadata.remove(extra)
    await check(pg_engine)


def test_alembic_config_points_at_packaged_scripts() -> None:
    assert alembic_config().get_main_option("script_location") == "fracm.db:migrations"


def test_cli(postgres_server: PostgresServer, capsys: pytest.CaptureFixture[str]) -> None:
    url = postgres_server.url()
    assert main(["upgrade", "--url", url]) == 0
    assert main(["check", "--url", url]) == 0
    assert "fracm.db check: ok" in capsys.readouterr().out
    extra = Table("fracm_cli_unmigrated", metadata, Column("id", Integer, primary_key=True))
    try:
        assert main(["check", "--url", url]) == 1
        assert "schema drift detected" in capsys.readouterr().err
    finally:
        metadata.remove(extra)
    assert main(["downgrade", "--url", url]) == 0
    assert main(["upgrade", "head", "--url", url]) == 0


def test_cli_requires_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FRACM_DATABASE_URL", raising=False)
    with pytest.raises(SystemExit):
        main(["check"])
