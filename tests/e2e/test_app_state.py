"""End to end: smart_server issues tokens and serves App State (feature 006, T014).

The app ``app`` has redirect origin ``https://app.example.org``, so by default it is trusted with
state codes of that origin for patient and user state.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

import httpx
import pytest

from fracm.appstate import InMemoryAppStateStore
from fracm.config import AppStateSettings
from fracm.storage import InMemorySessionProvider
from tests.e2e.app import build_app
from tests.e2e.browser import Browser
from tests.e2e.test_standalone_flow import authorize, exchange, final_query, sign_in_and_approve
from tests.support.clients import AUTH, R4, REDIRECT, registry_settings

if TYPE_CHECKING:
    from tests.e2e.app import TestServer

pytestmark = pytest.mark.anyio
EHR = "https://ehr.example.org"
APP_STATE = f"{EHR}/appstate"
CODE = "https://app.example.org/state|display-preferences"
SCOPE = "launch/patient patient/Basic.cruds user/Basic.cruds openid fhirUser"
SETTINGS = registry_settings(
    revocation_endpoint=f"{AUTH}/revoke",
    app_state=AppStateSettings(enabled=True, url=APP_STATE, fhir_base_urls=(R4,)),
)


async def server() -> TestServer:
    return await build_app(
        InMemorySessionProvider(),
        SETTINGS,
        client_scope=SCOPE,
        app_state_store=InMemoryAppStateStore(),
    )


async def token(s: TestServer) -> dict[str, Any]:
    async with Browser(s.app, base_url=AUTH, stop_at=REDIRECT) as browser:
        page = await sign_in_and_approve(browser, await authorize(browser, scope=SCOPE))
        response = await exchange(browser, final_query(page)["code"])
    assert response.status_code == 200, response.text
    return dict(response.json())


def http(s: TestServer) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(s.app), base_url=EHR)


def preferences(subject: str, **extra: object) -> bytes:
    system, _, code = CODE.partition("|")
    return json.dumps(
        {
            "resourceType": "Basic",
            "code": {"coding": [{"system": system, "code": code}]},
            "subject": {"reference": subject},
            "extension": [
                {"url": "https://app.example.org/prefs-v2", "valueString": '{"zoom": 2}'}
            ],
            **extra,
        }
    ).encode()


@pytest.mark.smart("SMART-APPSTATE-03")
@pytest.mark.smart("SMART-APPSTATE-13")
async def test_user_preferences_round_trip_and_revocation() -> None:
    s = await server()
    issued = await token(s)
    access = issued["access_token"]
    me = f"{R4}/Practitioner/alice"  # FakeDirectory's fhirUser for alice
    auth = {"Authorization": f"Bearer {access}"}
    async with http(s) as client:
        created = await client.post("/appstate/Basic", content=preferences(me), headers=auth)
        assert created.status_code == 201, created.text
        record_id = created.json()["id"]
        found = await client.get(
            "/appstate/Basic", params={"code": CODE, "subject": me}, headers=auth
        )
        assert [e["resource"]["id"] for e in found.json()["entry"]] == [record_id]
        assert found.json()["entry"][0]["resource"]["extension"][0]["valueString"] == '{"zoom": 2}'
        url = f"/appstate/Basic/{record_id}"
        updated = await client.put(
            url, content=preferences(me, id=record_id), headers={**auth, "If-Match": 'W/"1"'}
        )
        assert updated.status_code == 200
        stale = await client.put(
            url, content=preferences(me, id=record_id), headers={**auth, "If-Match": 'W/"1"'}
        )
        assert stale.status_code == 412
        patient = f"{R4}/Patient/{issued['patient']}"
        mine = await client.post("/appstate/Basic", content=preferences(patient), headers=auth)
        assert mine.status_code == 201
        other = await client.post(
            "/appstate/Basic", content=preferences(f"{R4}/Patient/p1"), headers=auth
        )
        assert other.status_code == 403
        deleted = await client.delete(url, headers={**auth, "If-Match": 'W/"2"'})
        assert deleted.status_code == 204
        revoked = await client.post(f"{AUTH}/revoke", data={"token": access, "client_id": "app"})
        assert revoked.status_code == 200
        after = await client.get(
            "/appstate/Basic", params={"code": CODE, "subject": me}, headers=auth
        )
        assert after.status_code == 401
