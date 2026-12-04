"""HTTP mapping of App State (feature 006 contracts/http-behaviour.md; T013)."""

from __future__ import annotations

import json

import httpx
import pytest
from fastapi import FastAPI

from fracm.appstate import AppStateService, app_state_router
from tests.support.app_state import (
    A_PREFS,
    DOCTOR,
    AppStateWorld,
    app_state_settings,
    app_state_world,
)
from tests.support.clients import R4, R5

pytestmark = pytest.mark.anyio
BODY = json.dumps(
    {
        "resourceType": "Basic",
        "code": {"coding": [{"system": A_PREFS.split("|")[0], "code": "display-preferences"}]},
        "subject": {"reference": DOCTOR},
    }
).encode()


def client(service: AppStateService) -> httpx.AsyncClient:
    app = FastAPI()
    app.include_router(app_state_router(service))
    transport = httpx.ASGITransport(app)
    return httpx.AsyncClient(transport=transport, base_url="https://ehr.example.org")


async def setup(**overrides: object) -> tuple[AppStateWorld, AppStateService, dict[str, str]]:
    world = await app_state_world()
    service = world.service(settings=app_state_settings(**overrides))
    return world, service, {"Authorization": f"Bearer {await world.token()}"}


async def test_round_trip_over_http() -> None:
    _, service, auth = await setup()
    async with client(service) as http:
        created = await http.post("/appstate/Basic", content=BODY, headers=auth)
        assert created.status_code == 201
        assert created.headers["content-type"] == "application/fhir+json"
        assert created.headers["cache-control"] == "no-store"
        assert created.headers["etag"] == 'W/"1"'
        record = created.json()
        url = f"/appstate/Basic/{record['id']}"
        search = await http.get(
            "/appstate/Basic", params={"code": A_PREFS, "subject": DOCTOR}, headers=auth
        )
        assert search.json()["total"] == 1
        updated = await http.put(
            url,
            content=json.dumps({**json.loads(BODY), "id": record["id"]}),
            headers={**auth, "If-Match": 'W/"1"'},
        )
        assert updated.status_code == 200
        assert updated.headers["etag"] == 'W/"2"'
        deleted = await http.delete(url, headers={**auth, "If-Match": 'W/"2"'})
        assert deleted.status_code == 204
        assert deleted.content == b""
        assert "content-type" not in deleted.headers


async def test_authentication_errors() -> None:
    _, service, _ = await setup()
    async with client(service) as http:
        missing = await http.get("/appstate/Basic", params={"code": A_PREFS, "subject": DOCTOR})
        assert missing.status_code == 401
        assert missing.headers["www-authenticate"] == 'Bearer realm="appstate"'
        assert missing.json()["resourceType"] == "OperationOutcome"
        for header in ("Basic dXNlcjpwYXNz", "Bearer ", "Bearer junk"):
            response = await http.post(
                "/appstate/Basic", content=BODY, headers={"Authorization": header}
            )
            assert response.status_code == 401
        query_token = await http.get(
            "/appstate/Basic",
            params={"code": A_PREFS, "subject": DOCTOR, "access_token": "x"},
        )
        assert query_token.status_code == 401


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/appstate/Basic/abc"),
        ("GET", "/appstate/Basic/abc/_history"),
        ("GET", "/appstate/Basic/abc/_history/1"),
        ("PATCH", "/appstate/Basic/abc"),
        ("POST", "/appstate/Basic/_search"),
        ("PUT", "/appstate/Basic"),
        ("DELETE", "/appstate/Basic"),
        ("PATCH", "/appstate/Basic"),
        ("PUT", "/appstate/Basic/abc/_history/1"),
    ],
)
async def test_unsupported_interactions_are_405(method: str, path: str) -> None:
    _, service, auth = await setup()
    async with client(service) as http:
        response = await http.request(method, path, headers=auth)
    assert response.status_code == 405
    assert response.json()["issue"][0]["code"] == "not-supported"


async def test_other_paths_are_not_served() -> None:
    _, service, auth = await setup()
    async with client(service) as http:
        assert (await http.get("/appstate/Observation", headers=auth)).status_code == 404
        assert (await http.get("/r4/Basic", headers=auth)).status_code == 404


async def test_oversized_bodies_are_cut_short() -> None:
    _, service, auth = await setup()
    big = b"{" + b" " * (256 * 1024 + 10) + b"}"
    async with client(service) as http:
        response = await http.post("/appstate/Basic", content=big, headers=auth)
    assert response.status_code == 413


async def test_mounted_under_each_fhir_base() -> None:
    world, service, auth = await setup(url=None)
    async with client(service) as http:
        created = await http.post(
            f"{R4.removeprefix('https://ehr.example.org')}/Basic", content=BODY, headers=auth
        )
        assert created.status_code == 201
        r5_token = await world.token(aud=R5)
        r5_body = BODY.replace(DOCTOR.encode(), f"{R5}/Practitioner/b".encode())
        r5 = await http.post(
            "/r5/Basic", content=r5_body, headers={"Authorization": f"Bearer {r5_token}"}
        )
        assert r5.status_code == 201
        assert (await http.post("/appstate/Basic", content=BODY, headers=auth)).status_code == 404


async def test_mounted_routes_are_bound_to_their_fhir_base() -> None:
    world, service, _ = await setup(url=None)
    for_r5 = {"Authorization": f"Bearer {await world.token(aud=R5)}"}
    body = BODY.replace(R4.encode(), R5.encode())
    async with client(service) as http:
        crossed = await http.post("/r4/Basic", content=body, headers=for_r5)
        assert crossed.status_code == 401
        own = await http.post("/r5/Basic", content=body, headers=for_r5)
        assert own.status_code == 201
        assert own.headers["location"].startswith(f"{R5}/Basic/")
