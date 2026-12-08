from __future__ import annotations

import json
from typing import TYPE_CHECKING

import httpx
import pytest
from fastapi import FastAPI

from fracm.discovery import discovery_router
from tests.support.settings_factory import capability_set, two_endpoints

if TYPE_CHECKING:
    from fracm.config import AuthorizationServerSettings

pytestmark = pytest.mark.anyio


def client_for(settings: AuthorizationServerSettings, path_prefix: str = "") -> httpx.AsyncClient:
    app = FastAPI()
    app.include_router(discovery_router(settings, path_prefix=path_prefix))
    return httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="https://ehr.example.org")


@pytest.mark.smart("SMART-CONF-01")
@pytest.mark.smart("SMART-CONF-02")
async def test_served_under_base_path_as_json_whatever_accept() -> None:
    settings = capability_set("patient-standalone", base_url="https://ehr.example.org/apis/fhir")
    async with client_for(settings) as client:
        for accept in ("application/json", "text/html", None):
            headers = {"Accept": accept} if accept else {}
            response = await client.get(
                "/apis/fhir/.well-known/smart-configuration", headers=headers
            )
            assert response.status_code == 200
            assert response.headers["content-type"] == "application/json"
            assert response.json()["token_endpoint"] == "https://auth.example.org/token"
        assert (await client.get("/fhir/.well-known/smart-configuration")).status_code == 404


async def test_caching_etag_and_cors() -> None:
    async with client_for(capability_set("patient-ehr")) as client:
        response = await client.get("/fhir/.well-known/smart-configuration")
        assert response.headers["cache-control"] == "public, max-age=3600"
        assert response.headers["access-control-allow-origin"] == "*"
        assert response.headers["access-control-expose-headers"] == "ETag"
        etag = response.headers["etag"]
        assert etag.startswith('"')
        for value in (etag, f"W/{etag}", f'"other", {etag}', "*"):
            cached = await client.get(
                "/fhir/.well-known/smart-configuration", headers={"If-None-Match": value}
            )
            assert cached.status_code == 304
            assert cached.content == b""
            assert cached.headers["etag"] == etag
        stale = await client.get(
            "/fhir/.well-known/smart-configuration", headers={"If-None-Match": '"stale"'}
        )
        assert stale.status_code == 200


async def test_preflight() -> None:
    async with client_for(capability_set("patient-ehr")) as client:
        response = await client.options("/fhir/.well-known/smart-configuration")
        assert response.status_code == 204
        assert response.headers["access-control-allow-methods"] == "GET"
        assert response.headers["access-control-allow-headers"] == "Accept, If-None-Match"


async def test_two_endpoints_share_the_authorization_server() -> None:
    async with client_for(two_endpoints()) as client:
        r4 = (await client.get("/r4/.well-known/smart-configuration")).json()
        r5 = (await client.get("/r5/.well-known/smart-configuration")).json()
    assert r4["issuer"] == r5["issuer"]
    assert r4["token_endpoint"] == r5["token_endpoint"]
    assert r4["scopes_supported"] != r5["scopes_supported"]


async def test_path_prefix_and_root_base_url() -> None:
    settings = capability_set("patient-ehr", base_url="https://ehr.example.org")
    async with client_for(settings, path_prefix="/api/") as client:
        response = await client.get("/api/.well-known/smart-configuration")
    assert response.status_code == 200
    assert json.loads(response.content)["capabilities"]
