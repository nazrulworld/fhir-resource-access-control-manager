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


async def check_guarded_fhir(browser: Browser, access: str) -> None:
    """The example's /fhir is guarded: only the launch patient's data comes back."""
    guarded = await browser.http.get(
        "/fhir/Observation", headers={"Authorization": f"Bearer {access}"}
    )
    assert guarded.status_code == 200, guarded.text
    assert [e["resource"]["id"] for e in guarded.json()["entry"]] == ["obs-p1"]
    assert (await browser.http.get("/fhir/Observation")).status_code == 401


async def check_app_state(browser: Browser, access: str) -> None:
    """The example serves App State (experimental) at /appstate for the app's own origin."""
    doc = (await browser.http.get("/fhir/.well-known/smart-configuration")).json()
    assert "smart-app-state" in doc["capabilities"]
    assert doc["associated_endpoints"] == [
        {"url": f"{BASE}/appstate", "capabilities": ["smart-app-state"]}
    ]
    auth = {"Authorization": f"Bearer {access}"}
    state = {
        "resourceType": "Basic",
        "code": {"coding": [{"system": "https://app.example.org/state", "code": "prefs"}]},
        "subject": {"reference": f"{BASE}/fhir/Patient/p1"},
    }
    created = await browser.http.post("/appstate/Basic", json=state, headers=auth)
    assert created.status_code == 201, created.text
    found = await browser.http.get(
        "/appstate/Basic",
        params={
            "code": "https://app.example.org/state|prefs",
            "subject": f"{BASE}/fhir/Patient/p1",
        },
        headers=auth,
    )
    assert found.json()["total"] == 1
    gone = await browser.http.delete(
        f"/appstate/Basic/{created.json()['id']}", headers={**auth, "If-Match": 'W/"1"'}
    )
    assert gone.status_code == 204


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
            assert "client_credentials" in doc["grant_types_supported"]
            assert doc["introspection_endpoint"] == f"{BASE}/introspect"
            assert doc["revocation_endpoint"] == f"{BASE}/revoke"
            admin = {"Authorization": "Bearer demo-token"}
            fhir = await browser.http.post(
                "/admin/resource-servers",
                json={"name": "FHIR", "fhir_base_urls": [f"{BASE}/fhir"]},
                headers=admin,
            )
            assert fhir.status_code == 201, fhir.text
            rs_id = fhir.json()["resource_server"]["id"]
            credential = fhir.json()["credential"]
            assert len((await browser.http.get("/jwks")).json()["keys"]) == 2
            created = await browser.http.post(
                "/admin/clients",
                json={
                    "redirect_uris": [REDIRECT],
                    "scope": "launch/patient patient/*.rs patient/Basic.cruds openid",
                },
                headers=admin,
            )
            client_id = created.json()["client_id"]
            verifier = "v" * 50
            query = {
                "response_type": "code",
                "client_id": client_id,
                "redirect_uri": REDIRECT,
                "state": "s",
                "aud": f"{BASE}/fhir",
                "scope": "launch/patient patient/*.rs patient/Basic.cruds openid",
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
            access = token.json()["access_token"]
            await check_guarded_fhir(browser, access)
            await check_app_state(browser, access)
            bearer = {"Authorization": f"Bearer {credential}"}
            active = await browser.http.post("/introspect", data={"token": access}, headers=bearer)
            assert active.json()["active"] is True
            revoked = await browser.http.post(
                "/revoke", data={"token": access, "client_id": client_id}
            )
            assert revoked.status_code == 200
            after = await browser.http.post("/introspect", data={"token": access}, headers=bearer)
            assert after.content == b'{"active":false}'
            grants = await browser.http.get(
                "/admin/grants", params={"user_id": "alice"}, headers=admin
            )
            assert grants.status_code == 200
            await browser.http.delete(f"/admin/resource-servers/{rs_id}", headers=admin)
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
