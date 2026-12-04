"""Run examples/backend_services.py against examples/smart_server.py (backend-services guide)."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from typing import TYPE_CHECKING, cast

import httpx
import pytest
from asgi_lifespan import LifespanManager

from tests.e2e.test_smart_example import BASE, load

if TYPE_CHECKING:
    from types import ModuleType

    from fastapi import FastAPI

    from tests.support.postgres import EnginePool, PostgresServer

pytestmark = [pytest.mark.anyio, pytest.mark.postgres]
EXAMPLE = Path(__file__).resolve().parents[2] / "examples" / "backend_services.py"


def load_example(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    spec = importlib.util.spec_from_file_location("backend_services_example", EXAMPLE)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, "backend_services_example", module)
    spec.loader.exec_module(module)
    return module


async def test_backend_service_gets_a_short_system_token(
    monkeypatch: pytest.MonkeyPatch, postgres_server: PostgresServer, engine_pool: EnginePool
) -> None:
    url = postgres_server.url()
    engine = await engine_pool.get(url)
    server = load(monkeypatch, url)
    example = load_example(monkeypatch)
    app = cast("FastAPI", getattr(server, "app"))  # noqa: B009
    client_id = ""
    try:
        async with (
            LifespanManager(app),
            httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=BASE) as http,
        ):
            key = example.generate_key()
            client_id = await example.register_backend_client(http, "demo-token", key)
            tokens = await example.request_token(http, key, client_id)
            assert tokens["token_type"] == "Bearer"
            assert tokens["scope"] == "system/Observation.rs"
            assert tokens["expires_in"] <= 300
            assert "refresh_token" not in tokens
            assert "id_token" not in tokens
            form = {
                "grant_type": "client_credentials",
                "scope": "system/Observation.rs",
                "client_assertion_type": "urn:ietf:params:oauth:client-assertion-type:jwt-bearer",
                "client_assertion": example.client_assertion(key, client_id),
            }
            assert (await http.post("/token", data=form)).status_code == 200
            replayed = await http.post("/token", data=form)
            assert replayed.status_code in {400, 401}, "an assertion is single-use (jti)"
    finally:
        from fracm.db import tables as t  # noqa: PLC0415

        async with engine.begin() as connection:
            await connection.execute(t.client.delete().where(t.client.c.client_id == client_id))
            await connection.execute(
                t.access_token.delete().where(t.access_token.c.client_id == client_id)
            )
            await connection.execute(t.signing_key.delete())
