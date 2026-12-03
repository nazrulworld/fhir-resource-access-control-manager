"""The grant administration API (contracts/http-api.md "Grants"; US3-7, US3-8, SC-008a)."""

from __future__ import annotations

from typing import TYPE_CHECKING
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI

from fracm.admin import admin_router
from fracm.context import LaunchContext
from fracm.revocation import GrantAdministration
from fracm.scopes import parse_scopes
from fracm.storage import InMemorySessionProvider
from fracm.storage.records import ConsentRecord
from fracm.tokens import GrantContext, RedeemedCode, TokenInspector, TokenService
from tests.support.app import ADMIN, static_authorizer
from tests.support.authz import KEYS, Recorder
from tests.support.clients import (
    AUTH,
    R4,
    FakeClock,
    make_service,
    public_draft,
    registry_settings,
)

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from fracm.tokens import IssuedTokens

pytestmark = pytest.mark.anyio


class Harness:
    def __init__(self) -> None:
        self.clock = FakeClock()
        self.sessions = InMemorySessionProvider()
        settings = registry_settings()
        self.clients = make_service(settings, sessions=self.sessions, clock=self.clock)
        self.tokens = TokenService(
            settings=settings, keys=KEYS, sessions=self.sessions, clock=self.clock
        )
        self.inspector = TokenInspector(
            settings=settings, keys=KEYS, sessions=self.sessions, clock=self.clock
        )
        self.recorder = Recorder()
        grants = GrantAdministration(
            sessions=self.sessions, events=[self.recorder], clock=self.clock
        )
        app = FastAPI()
        app.include_router(
            admin_router(self.clients, None, authorize=static_authorizer, grants=grants),
            prefix="/admin",
        )
        self.app = app

    async def issue(
        self, client_id: str, scopes: str = "patient/*.rs offline_access"
    ) -> IssuedTokens:
        client = await self.clients.get(client_id)
        code = RedeemedCode(
            code_id=uuid4(),
            client_id=client_id,
            user_id="alice",
            session_id=uuid4(),
            aud=R4,
            scopes=parse_scopes(scopes),
            context=GrantContext(LaunchContext()),
            auth_time=self.clock.now(),
        )
        return await self.tokens.issue_for_code(code, client=client)

    async def active(self, token: str) -> bool:
        found = await self.inspector.inspect(token)
        return found is not None and found.is_active(self.clock.now())


@pytest.fixture
async def harness() -> Harness:
    h = Harness()
    scope = "launch/patient patient/*.rs offline_access"
    for client_id in ("app", "other"):
        await h.clients.create(public_draft(client_id=client_id, scope=scope), actor=None)
    return h


@pytest.fixture
async def http(harness: Harness) -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(harness.app), base_url=AUTH, headers=ADMIN
    ) as client:
        yield client


async def test_list_user_grants(harness: Harness, http: httpx.AsyncClient) -> None:
    offline = await harness.issue("app")
    await harness.issue("other", "patient/*.rs")
    response = await http.get("/admin/grants", params={"user_id": "alice"})
    assert response.status_code == 200
    grants = response.json()
    assert [g["kind"] for g in grants] == ["offline", "access"]
    assert set(grants[0]) == {
        "id",
        "kind",
        "client_id",
        "user_id",
        "aud",
        "scopes",
        "created_at",
        "expires_at",
    }
    assert offline.access_token not in response.text
    assert offline.refresh_token is not None
    assert offline.refresh_token not in response.text
    only_app = await http.get("/admin/grants", params={"user_id": "alice", "client_id": "app"})
    assert [g["client_id"] for g in only_app.json()] == ["app"]
    assert (await http.get("/admin/grants")).status_code == 422


async def test_revoke_all_of_a_user_cuts_off_access(
    harness: Harness, http: httpx.AsyncClient
) -> None:
    first = await harness.issue("app")
    second = await harness.issue("other", "patient/*.rs")
    now = harness.clock.now()
    async with harness.sessions() as uow:
        await uow.consents.put(ConsentRecord("alice", "app", "patient/*.rs", now, now))
    response = await http.post("/admin/grants/revoke", json={"user_id": "alice"})
    assert response.status_code == 200
    assert response.json() == {"revoked": 2}
    for token in (first.access_token, first.refresh_token, second.access_token):
        assert token is not None
        assert not await harness.active(token)
    assert harness.sessions.store.consents == {}
    assert (await http.get("/admin/grants", params={"user_id": "alice"})).json() == []
    [event] = harness.recorder.events
    assert event.details["actor"] == "admin-1"


async def test_revoke_single_grant_and_by_client(harness: Harness, http: httpx.AsyncClient) -> None:
    await harness.issue("app")
    await harness.issue("other")
    grants = (await http.get("/admin/grants", params={"user_id": "alice"})).json()
    app_grant = next(g["id"] for g in grants if g["client_id"] == "app")
    one = await http.post("/admin/grants/revoke", json={"grant_id": app_grant})
    assert one.json() == {"revoked": 1}
    again = await http.post("/admin/grants/revoke", json={"grant_id": app_grant})
    assert again.json() == {"revoked": 0}
    by_client = await http.post(
        "/admin/grants/revoke", json={"client_id": "other", "user_id": "alice"}
    )
    assert by_client.json() == {"revoked": 1}


async def test_revoke_problems(harness: Harness, http: httpx.AsyncClient) -> None:
    del harness
    for body in ({}, {"grant_id": "f.x", "user_id": "alice"}, {"user_id": ""}):
        response = await http.post("/admin/grants/revoke", json=body)
        assert response.status_code == 400
        assert response.json()["type"].endswith("invalid-revocation-filter")
    unknown = await http.post("/admin/grants/revoke", json={"grant_id": f"f.{uuid4()}"})
    assert unknown.status_code == 404
    assert unknown.json()["type"].endswith("grant-not-found")
    extra = await http.post("/admin/grants/revoke", json={"user_id": "a", "bogus": 1})
    assert extra.status_code == 422


async def test_administrator_authorization_is_required(
    harness: Harness, http: httpx.AsyncClient
) -> None:
    issued = await harness.issue("app")
    denied = {"Authorization": "Bearer nope"}
    revoke = await http.post("/admin/grants/revoke", json={"user_id": "alice"}, headers=denied)
    listing = await http.get("/admin/grants", params={"user_id": "alice"}, headers=denied)
    assert revoke.status_code == listing.status_code == 401
    assert await harness.active(issued.access_token)
    assert harness.recorder.events == []
