"""The resource-server administrative API (contracts/http-api.md "Resource servers")."""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

import httpx
import pytest
from fastapi import FastAPI

from fracm.admin import admin_router
from fracm.resource_servers import ResourceServerService
from fracm.storage import InMemorySessionProvider
from tests.support.app import ADMIN, static_authorizer
from tests.support.clients import AUTH, R4, R5, FakeClock, make_service, registry_settings

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

pytestmark = pytest.mark.anyio


@pytest.fixture
async def http() -> AsyncIterator[httpx.AsyncClient]:
    sessions = InMemorySessionProvider()
    settings = registry_settings()
    service = ResourceServerService(settings=settings, sessions=sessions, clock=FakeClock())
    app = FastAPI()
    app.include_router(
        admin_router(
            make_service(settings, sessions=sessions),
            None,
            authorize=static_authorizer,
            resource_servers=service,
        ),
        prefix="/admin",
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app), base_url=AUTH, headers=ADMIN
    ) as client:
        yield client


async def _create(http: httpx.AsyncClient, *urls: str) -> dict[str, object]:
    response = await http.post(
        "/admin/resource-servers", json={"name": "FHIR", "fhir_base_urls": list(urls or (R4,))}
    )
    assert response.status_code == 201, response.text
    return dict(response.json())


async def test_create_list_get_never_show_credentials(http: httpx.AsyncClient) -> None:
    created = await _create(http, R4, R5)
    credential = created["credential"]
    assert isinstance(credential, str)
    assert credential.startswith("frs_")
    view = created["resource_server"]
    assert isinstance(view, dict)
    rs_id = str(cast("dict[str, object]", view)["id"])
    assert view["fhir_base_urls"] == sorted([R4, R5])
    assert view["status"] == "active"
    listed = await http.get("/admin/resource-servers")
    fetched = await http.get(f"/admin/resource-servers/{rs_id}")
    assert fetched.headers["ETag"] == '"1"'
    for response in (listed, fetched):
        assert response.status_code == 200
        assert credential not in response.text
        assert "digest" not in response.text
    assert listed.json() == [fetched.json()] == [view]


async def test_patch_requires_if_match(http: httpx.AsyncClient) -> None:
    view = (await _create(http))["resource_server"]
    assert isinstance(view, dict)
    url = f"/admin/resource-servers/{view['id']}"
    assert (await http.patch(url, json={"name": "x"})).status_code == 428
    assert (await http.patch(url, json={"name": "x"}, headers={"If-Match": '"9"'})).status_code == (
        412
    )
    assert (
        await http.patch(url, json={"name": "x"}, headers={"If-Match": "nope"})
    ).status_code == (412)
    ok = await http.patch(
        url, json={"name": "Renamed", "fhir_base_urls": [R5]}, headers={"If-Match": '"1"'}
    )
    assert ok.status_code == 200
    assert ok.json()["name"] == "Renamed"
    assert ok.json()["fhir_base_urls"] == [R5]
    assert ok.headers["ETag"] == '"2"'
    bad = await http.patch(url, json={"extra": 1}, headers={"If-Match": '"2"'})
    assert bad.status_code == 422


async def test_rotate_disable_enable_delete(http: httpx.AsyncClient) -> None:
    created = await _create(http)
    view = created["resource_server"]
    assert isinstance(view, dict)
    base = f"/admin/resource-servers/{view['id']}"
    rotated = await http.post(f"{base}/rotate-credential", json={"grace_seconds": 60})
    assert rotated.status_code == 200
    assert rotated.headers["Cache-Control"] == "no-store"
    body = rotated.json()
    assert body["credential"] != created["credential"]
    assert body["previous_valid_until"] is not None
    assert body["resource_server"]["previous_valid_until"] == body["previous_valid_until"]
    default = await http.post(f"{base}/rotate-credential")
    assert default.status_code == 200
    too_long = await http.post(f"{base}/rotate-credential", json={"grace_seconds": 2592001})
    assert too_long.status_code == 422
    disabled = await http.post(f"{base}/disable")
    assert disabled.json()["status"] == "disabled"
    enabled = await http.post(f"{base}/enable")
    assert enabled.json()["status"] == "active"
    assert (await http.delete(base)).status_code == 204
    for response in (
        await http.get(base),
        await http.delete(base),
        await http.post(f"{base}/disable"),
        await http.post(f"{base}/rotate-credential"),
        await http.patch(base, json={"name": "x"}, headers={"If-Match": '"1"'}),
    ):
        assert response.status_code == 404
        assert response.json()["type"].endswith("resource-server-not-found")


async def test_validation_problems(http: httpx.AsyncClient) -> None:
    unknown = await http.post(
        "/admin/resource-servers", json={"name": "x", "fhir_base_urls": ["https://x.org"]}
    )
    assert unknown.status_code == 422
    assert unknown.json()["type"].endswith("unknown-fhir-base-url")
    empty = await http.post("/admin/resource-servers", json={"name": "x", "fhir_base_urls": []})
    assert empty.status_code == 422
    assert empty.json()["type"].endswith("empty-fhir-base-urls")
    nameless = await http.post("/admin/resource-servers", json={"name": "", "fhir_base_urls": [R4]})
    assert nameless.json()["type"].endswith("invalid-name")
    assert (await http.post("/admin/resource-servers", json={"name": "x"})).status_code == 422


async def test_admin_authorization_is_required(http: httpx.AsyncClient) -> None:
    for method, path in (
        ("POST", "/admin/resource-servers"),
        ("GET", "/admin/resource-servers"),
        ("GET", "/admin/resource-servers/rs_x"),
        ("POST", "/admin/resource-servers/rs_x/rotate-credential"),
    ):
        response = await http.request(method, path, headers={"Authorization": "Bearer nope"})
        assert response.status_code == 401
    assert (await http.get("/admin/resource-servers")).json() == []
