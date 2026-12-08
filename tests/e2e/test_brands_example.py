"""Run examples/brands_server.py: its bundle and discovery agree (feature 008 T046)."""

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

pytestmark = pytest.mark.anyio
EXAMPLE = Path(__file__).resolve().parents[2] / "examples" / "brands_server.py"


async def test_example_bundle_and_discovery_agree(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FRACM_PUBLIC_URL", "http://localhost:8000")
    spec = importlib.util.spec_from_file_location("brands_server_example", EXAMPLE)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, "brands_server_example", module)
    spec.loader.exec_module(module)
    app = cast("FastAPI", module.app)
    transport = httpx.ASGITransport(app)
    async with (
        LifespanManager(app),
        httpx.AsyncClient(transport=transport, base_url="http://localhost:8000") as http,
    ):
        discovery = (await http.get("/fhir/r4/.well-known/smart-configuration")).json()
        bundle_url = discovery["user_access_brand_bundle"]
        bundle = await http.get(bundle_url)
    assert bundle_url == "http://localhost:8000/brands/good-health.json"
    assert bundle.status_code == 200
    assert bundle.headers["access-control-allow-origin"] == "*"
    organizations = [
        e["resource"]
        for e in bundle.json()["entry"]
        if discovery["user_access_brand_identifier"] in e["resource"].get("identifier", [])
    ]
    assert [o["id"] for o in organizations] == ["gh"]
