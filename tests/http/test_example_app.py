"""Smoke-test examples/minimal_server.py against the testcontainers database (SC-005)."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from typing import TYPE_CHECKING, cast

import httpx
import pytest
from asgi_lifespan import LifespanManager

if TYPE_CHECKING:
    from fastapi import FastAPI

    from tests.support.postgres import EnginePool, PostgresServer

pytestmark = [pytest.mark.anyio, pytest.mark.postgres]
EXAMPLE = Path(__file__).resolve().parents[2] / "examples" / "minimal_server.py"


def load_example(monkeypatch: pytest.MonkeyPatch, url: str, token: str | None) -> object:
    monkeypatch.setenv("FRACM_DATABASE_URL", url)
    if token is None:
        monkeypatch.delenv("FRACM_DEMO_ADMIN_TOKEN", raising=False)
    else:
        monkeypatch.setenv("FRACM_DEMO_ADMIN_TOKEN", token)
    spec = importlib.util.spec_from_file_location("minimal_server", EXAMPLE)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, "minimal_server", module)
    spec.loader.exec_module(module)
    return module


async def test_example_serves_discovery_and_admin(
    monkeypatch: pytest.MonkeyPatch, postgres_server: PostgresServer, engine_pool: EnginePool
) -> None:
    url = postgres_server.url()
    await engine_pool.get(url)  # ensures migrations are applied
    module = load_example(monkeypatch, url, "demo-token")
    app = cast("FastAPI", getattr(module, "app"))  # noqa: B009
    async with LifespanManager(app):
        transport = httpx.ASGITransport(app)
        async with httpx.AsyncClient(transport=transport, base_url="http://localhost:8000") as http:
            doc = (await http.get("/fhir/.well-known/smart-configuration")).json()
            assert doc["code_challenge_methods_supported"] == ["S256"]
            denied = await http.post("/admin/clients", json={})
            assert denied.status_code == 401
            created = await http.post(
                "/admin/clients",
                json={
                    "redirect_uris": ["https://app.example.org/cb"],
                    "scope": "launch/patient patient/*.rs",
                },
                headers={"Authorization": "Bearer demo-token"},
            )
            assert created.status_code == 201
            client_id = created.json()["client_id"]
            deleted = await http.delete(
                f"/admin/clients/{client_id}", headers={"Authorization": "Bearer demo-token"}
            )
            assert deleted.status_code == 204


def test_example_refuses_to_start_without_admin_token(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with pytest.raises(RuntimeError, match="FRACM_DEMO_ADMIN_TOKEN"):
        load_example(monkeypatch, "postgresql+asyncpg://u:p@localhost/db", None)
