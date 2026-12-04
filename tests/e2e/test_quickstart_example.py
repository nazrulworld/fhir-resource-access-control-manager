"""Run examples/quickstart_launch.py against examples/smart_server.py (docs quickstart, SC-001)."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from typing import TYPE_CHECKING, cast

import pytest
from asgi_lifespan import LifespanManager

from tests.e2e.browser import Browser
from tests.e2e.test_smart_example import BASE, load

if TYPE_CHECKING:
    from types import ModuleType

    from fastapi import FastAPI

    from tests.support.postgres import EnginePool, PostgresServer

pytestmark = [pytest.mark.anyio, pytest.mark.postgres]
QUICKSTART = Path(__file__).resolve().parents[2] / "examples" / "quickstart_launch.py"


def load_quickstart(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    spec = importlib.util.spec_from_file_location("quickstart_launch", QUICKSTART)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, "quickstart_launch", module)
    spec.loader.exec_module(module)
    return module


async def test_quickstart_gets_a_token(
    monkeypatch: pytest.MonkeyPatch, postgres_server: PostgresServer, engine_pool: EnginePool
) -> None:
    url = postgres_server.url()
    engine = await engine_pool.get(url)
    server = load(monkeypatch, url)
    quickstart = load_quickstart(monkeypatch)
    app = cast("FastAPI", getattr(server, "app"))  # noqa: B009
    client_id = ""
    try:
        async with (
            LifespanManager(app),
            Browser(app, base_url=BASE, stop_at=quickstart.REDIRECT_URI) as browser,
        ):
            client_id = await quickstart.register_client(browser.http, "demo-token")
            request = quickstart.authorization_request(client_id)
            assert request.url.startswith(f"{BASE}/authorize?")
            page = await browser.get(request.url.removeprefix(BASE))
            page = await browser.submit(page, {"username": "alice", "password": "wonderland"})
            page = await browser.submit(page, button=("decision", "approve"))
            with pytest.raises(ValueError, match="state does not match"):
                await quickstart.exchange_code(
                    browser.http, client_id, request, page.url.replace("state=", "state=x")
                )
            with pytest.raises(ValueError, match="unexpected issuer"):
                await quickstart.exchange_code(
                    browser.http, client_id, request, page.url.replace("iss=", "iss=x")
                )
            tokens = await quickstart.exchange_code(browser.http, client_id, request, page.url)
            assert tokens["token_type"] == "Bearer"
            assert tokens["patient"] == "p1"
            assert tokens["access_token"]
            assert tokens["id_token"]
    finally:
        from fracm.db import tables as t  # noqa: PLC0415

        async with engine.begin() as connection:
            await connection.execute(t.client.delete().where(t.client.c.client_id == client_id))
            await connection.execute(
                t.access_token.delete().where(t.access_token.c.client_id == client_id)
            )
            await connection.execute(t.auth_session.delete())
            await connection.execute(t.signing_key.delete())
