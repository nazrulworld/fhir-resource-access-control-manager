"""End to end: smart_server issues tokens and SmartServer.guard() protects a FHIR server."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import httpx
import pytest
from pydantic import SecretStr

from fracm.guard import AccessContext, Guard, GuardMiddleware, IntrospectionValidator
from fracm.guard.testing import ReferenceFhirServer
from fracm.resource_servers import ResourceServerDraft
from fracm.storage import InMemorySessionProvider
from fracm.token_endpoint import JWT_BEARER
from tests.e2e.app import build_app
from tests.e2e.browser import Browser
from tests.e2e.test_ehr_launch import approve, create_launch, launch, sign_in
from tests.e2e.test_standalone_flow import authorize, exchange, final_query, sign_in_and_approve
from tests.support.assertions import assertion
from tests.support.clients import AUTH, R4, REDIRECT, backend_draft, registry_settings
from tests.support.guard import SEED, endpoint, guard_settings
from tests.support.keys import rsa_key

if TYPE_CHECKING:
    from fracm.guard.types import Receive, Scope, Send
    from fracm.storage import SessionProvider
    from tests.e2e.app import TestServer

pytestmark = pytest.mark.anyio
EHR = "https://ehr.example.org"
SETTINGS = registry_settings(
    introspection_endpoint=f"{AUTH}/introspect", revocation_endpoint=f"{AUTH}/revoke"
)


class Deployment:
    """The authorization server and a guarded FHIR server on one ASGI app."""

    def __init__(self, server: TestServer, guard: Guard) -> None:
        self.server = server
        self.fhir = ReferenceFhirServer(endpoint=endpoint())
        self.fhir.seed(SEED)
        self.app = GuardMiddleware(self._route, guard=guard, capabilities=self.fhir.capabilities)

    async def _route(self, scope: Scope, receive: Receive, send: Send) -> None:
        if str(scope.get("path", "")).startswith("/r4"):
            await self.fhir(scope, receive, send)
        else:
            await self.server.app(scope, receive, send)

    def http(self, base: str = EHR) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.ASGITransport(self.app), base_url=base)


async def deployment(
    sessions: SessionProvider | None = None, *, guard: Guard | None = None
) -> Deployment:
    server = await build_app(sessions or InMemorySessionProvider(), SETTINGS)
    await server.server.clients.create(backend_draft(client_id="svc"), actor=None)
    return Deployment(server, guard or server.server.guard())


async def standalone(d: Deployment, scope: str) -> dict[str, Any]:
    async with Browser(d.server.app, base_url=AUTH, stop_at=REDIRECT) as browser:
        page = await sign_in_and_approve(browser, await authorize(browser, scope=scope))
        response = await exchange(browser, final_query(page)["code"])
    assert response.status_code == 200, response.text
    return dict(response.json())


async def get(d: Deployment, token: str, path: str, **params: str) -> httpx.Response:
    async with d.http() as http:
        return await http.get(path, params=params, headers={"Authorization": f"Bearer {token}"})


def ids(response: httpx.Response) -> list[str]:
    assert response.status_code == 200, response.text
    return sorted(e["resource"]["id"] for e in response.json().get("entry", []))


@pytest.mark.smart("SMART-GUARD-03")
async def test_standalone_patient_token_sees_its_patient_only() -> None:
    d = await deployment()
    issued = await standalone(d, "launch/patient patient/*.rs")
    assert issued["patient"] == "p2"
    token = issued["access_token"]
    assert ids(await get(d, token, "/r4/Observation")) == ["o3"]
    assert (await get(d, token, "/r4/Observation/o1")).status_code == 404
    assert (await get(d, token, "/r4/Patient/p1")).status_code == 403


@pytest.mark.smart("SMART-GUARD-08")
async def test_ehr_launch_context_reaches_the_fhir_server() -> None:
    from fracm.guard import access_context  # noqa: PLC0415

    d = await deployment()
    seen: list[object] = []
    fhir = d.fhir

    async def spying(scope: Scope, receive: Receive, send: Send) -> None:
        seen.append(access_context(scope))
        await fhir(scope, receive, send)

    d.fhir = spying  # type: ignore[assignment]
    async with Browser(d.server.app, base_url=AUTH, stop_at=REDIRECT) as browser:
        value = await create_launch(browser, user_id="alice", patient="p1")
        done = await approve(
            browser, await sign_in(browser, await launch(browser, value, "launch patient/*.rs"))
        )
        token = (await exchange(browser, final_query(done)["code"])).json()["access_token"]
    assert ids(await get(d, token, "/r4/Observation")) == ["o1", "o2"]
    [context] = seen
    assert isinstance(context, AccessContext)
    assert context.patient == "p1"
    items = context.fhir_context
    assert [(i.reference, i.canonical) for i in items] == [
        ("Appointment/789", None),
        (None, "https://x.org/Questionnaire/q|1"),
    ]


@pytest.mark.smart("SMART-GUARD-07")
async def test_backend_token_reads_across_patients() -> None:
    d = await deployment()
    async with d.http(AUTH) as http:
        response = await http.post(
            "/token",
            data={
                "grant_type": "client_credentials",
                "scope": "system/Observation.rs",
                "client_assertion_type": JWT_BEARER,
                "client_assertion": assertion(rsa_key("backend-rsa"), "svc"),
            },
        )
    token = response.json()["access_token"]
    assert ids(await get(d, token, "/r4/Observation")) == ["o1", "o2", "o3"]
    assert (await get(d, token, "/r4/Patient/p1")).status_code == 403


async def _revoke(d: Deployment, token: str) -> None:
    async with d.http(AUTH) as http:
        response = await http.post("/revoke", data={"token": token, "client_id": "app"})
    assert response.status_code == 200


async def test_revocation_is_immediate_in_process() -> None:
    d = await deployment()
    token = (await standalone(d, "launch/patient patient/*.rs"))["access_token"]
    assert (await get(d, token, "/r4/Observation")).status_code == 200
    await _revoke(d, token)
    assert (await get(d, token, "/r4/Observation")).status_code == 401


async def test_revocation_is_immediate_with_introspection() -> None:
    d = await deployment()
    registry = d.server.server.resource_servers
    assert registry is not None
    credential = (await registry.register(ResourceServerDraft("FHIR", frozenset({R4})))).credential
    settings = guard_settings(
        validation="introspection",
        introspection_endpoint=f"{AUTH}/introspect",
        resource_server_credential=SecretStr(credential),
    )
    validator = IntrospectionValidator(
        settings=settings, transport=httpx.ASGITransport(d.server.app)
    )
    d.app.guard = Guard(settings=settings, validator=validator)
    token = (await standalone(d, "launch/patient patient/*.rs"))["access_token"]
    assert (await get(d, token, "/r4/Observation")).status_code == 200
    await _revoke(d, token)
    assert (await get(d, token, "/r4/Observation")).status_code == 401


@pytest.mark.postgres
async def test_revocation_is_immediate_on_postgres(pg_engine: Any) -> None:
    from fracm.db import session_provider  # noqa: PLC0415
    from fracm.db import tables as t  # noqa: PLC0415

    d = await deployment(session_provider(pg_engine))
    try:
        token = (await standalone(d, "launch/patient patient/*.rs"))["access_token"]
        assert (await get(d, token, "/r4/Observation")).status_code == 200
        await _revoke(d, token)
        assert (await get(d, token, "/r4/Observation")).status_code == 401
    finally:
        async with pg_engine.begin() as connection:
            for owner in ("app", "svc"):
                for table in (t.access_token, t.refresh_family, t.client_assertion_jti):
                    await connection.execute(table.delete().where(table.c.client_id == owner))
                await connection.execute(t.client.delete().where(t.client.c.client_id == owner))
            await connection.execute(t.auth_session.delete())
