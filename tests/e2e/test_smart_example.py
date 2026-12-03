"""Smoke-test examples/smart_server.py against the testcontainers database."""

from __future__ import annotations

import base64
import importlib.util
import json
import sys
from pathlib import Path
from typing import TYPE_CHECKING, cast
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest
from asgi_lifespan import LifespanManager

from fracm.authz.pkce import s256
from tests.e2e.browser import Browser

if TYPE_CHECKING:
    from fastapi import FastAPI

    from tests.support.postgres import EnginePool, PostgresServer

pytestmark = [pytest.mark.anyio, pytest.mark.postgres]
EXAMPLE = Path(__file__).resolve().parents[2] / "examples" / "smart_server.py"
BASE = "http://localhost:8000"
REDIRECT = "https://app.example.org/cb"
USERS = {
    "alice": {
        "password": "wonderland",
        "name": "Dr Alice",
        "fhirUser": "Practitioner/1",
        "patients": {"p1": "Ann Smith"},
    }
}


def load(monkeypatch: pytest.MonkeyPatch, url: str, *, master: bool = True) -> object:
    monkeypatch.setenv("FRACM_DATABASE_URL", url)
    monkeypatch.setenv("FRACM_DEMO_ADMIN_TOKEN", "demo-token")
    if master:
        monkeypatch.setenv("FRACM_MASTER_KEY", base64.b64encode(b"k" * 32).decode())
    else:
        monkeypatch.delenv("FRACM_MASTER_KEY", raising=False)
    monkeypatch.setenv("FRACM_DEMO_USERS", json.dumps(USERS))
    spec = importlib.util.spec_from_file_location("smart_server_example", EXAMPLE)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, "smart_server_example", module)
    spec.loader.exec_module(module)
    return module


async def test_example_runs_a_full_flow(
    monkeypatch: pytest.MonkeyPatch, postgres_server: PostgresServer, engine_pool: EnginePool
) -> None:
    url = postgres_server.url()
    engine = await engine_pool.get(url)
    module = load(monkeypatch, url)
    app = cast("FastAPI", getattr(module, "app"))  # noqa: B009
    client_id = ""
    try:
        async with (
            LifespanManager(app),
            Browser(app, base_url=BASE, stop_at=REDIRECT) as browser,
        ):
            doc = (await browser.http.get("/fhir/.well-known/smart-configuration")).json()
            assert "authorize-post" in doc["capabilities"]
            assert len((await browser.http.get("/jwks")).json()["keys"]) == 2
            created = await browser.http.post(
                "/admin/clients",
                json={
                    "redirect_uris": [REDIRECT],
                    "scope": "launch/patient patient/*.rs openid",
                },
                headers={"Authorization": "Bearer demo-token"},
            )
            client_id = created.json()["client_id"]
            verifier = "v" * 50
            query = {
                "response_type": "code",
                "client_id": client_id,
                "redirect_uri": REDIRECT,
                "state": "s",
                "aud": f"{BASE}/fhir",
                "scope": "launch/patient patient/*.rs openid",
                "code_challenge": s256(verifier),
                "code_challenge_method": "S256",
            }
            page = await browser.get("/authorize?" + urlencode(query))
            page = await browser.submit(page, {"username": "alice", "password": "wonderland"})
            page = await browser.submit(page, button=("decision", "approve"))
            code = parse_qs(urlsplit(page.url).query)["code"][0]
            token = await browser.http.post(
                "/token",
                data={
                    "grant_type": "authorization_code",
                    "code": code,
                    "redirect_uri": REDIRECT,
                    "code_verifier": verifier,
                    "client_id": client_id,
                },
            )
        assert token.status_code == 200, token.text
        assert token.json()["patient"] == "p1"
    finally:
        from fracm.db import tables as t  # noqa: PLC0415

        async with engine.begin() as connection:
            await connection.execute(t.client.delete().where(t.client.c.client_id == client_id))
            await connection.execute(
                t.access_token.delete().where(t.access_token.c.client_id == client_id)
            )
            await connection.execute(t.auth_session.delete())
            await connection.execute(t.signing_key.delete())


def test_example_refuses_to_start_without_master_key(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(RuntimeError, match="FRACM_MASTER_KEY"):
        load(monkeypatch, "postgresql+asyncpg://u:p@localhost/db", master=False)
