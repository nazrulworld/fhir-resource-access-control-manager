"""US1 end to end: only valid tokens for this FHIR server reach FHIR data (RFC 6750)."""

from __future__ import annotations

import json
from typing import cast

import httpx
import pytest
from joserfc import jws
from pydantic import SecretStr

from fracm.clients import ClientStatus
from fracm.config import GuardEndpoint
from fracm.fhir import FhirVersion
from fracm.guard.validation import IntrospectionValidator
from tests.support.clients import AUTH, R4, R5
from tests.support.guard import GuardedApp, guard_settings, guarded_app, token_factory

pytestmark = pytest.mark.anyio
REALM_R4 = f'Bearer realm="{R4}"'
INVALID = f'{REALM_R4}, error="invalid_token"'
TWO = (GuardEndpoint(base_url=R4), GuardEndpoint(base_url=R5, fhir_version=FhirVersion.R5))


def http(app: GuardedApp) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="https://ehr.example.org")


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def outcome(response: httpx.Response) -> str:
    assert response.headers["content-type"] == "application/fhir+json"
    body = response.json()
    assert body["resourceType"] == "OperationOutcome"
    return str(body["issue"][0]["code"])


@pytest.mark.smart("RFC6750-04")
@pytest.mark.smart("RFC6750-05")
async def test_missing_or_foreign_credentials() -> None:
    app = guarded_app(await token_factory())
    async with http(app) as client:
        for headers in ({}, {"Authorization": "Basic YTpi"}, {"Authorization": "Digest x"}):
            response = await client.get("/r4/Patient/p1", headers=headers)
            assert response.status_code == 401
            assert response.headers["WWW-Authenticate"] == REALM_R4
            assert outcome(response) == "login"
    assert app.received == []


@pytest.mark.smart("RFC6750-01")
@pytest.mark.smart("RFC6750-06")
async def test_invalid_tokens_are_refused_identically() -> None:
    f = await token_factory()
    app = guarded_app(f)
    good = await f.user("patient/Patient.rs", patient="p1")
    revoked = await f.user("patient/Patient.rs", patient="p1")
    jti = json.loads(jws.extract_compact(revoked.encode()).payload)["jti"]
    await f.tokens.revoke_access_token(jti)
    other_server = await f.user("patient/Patient.rs", patient="p1", aud=R5)
    async with http(app) as client:
        assert (await client.get("/r4/Patient/p1", headers=bearer(good))).status_code == 200
        bodies: list[bytes] = []
        for token in ("garbage", "a.b.c", "Bearer", revoked, other_server):
            response = await client.get("/r4/Patient/p1", headers=bearer(token))
            assert response.status_code == 401
            assert response.headers["WWW-Authenticate"] == INVALID
            assert outcome(response) == "security"
            bodies.append(response.content)
        await f.clients.set_status("app", ClientStatus.DISABLED, actor=None)
        disabled = await client.get("/r4/Patient/p1", headers=bearer(good))
        assert disabled.status_code == 401
        bodies.append(disabled.content)
        await f.clients.set_status("app", ClientStatus.ACTIVE, actor=None)
        f.clock.advance(hours=2)
        expired = await client.get("/r4/Patient/p1", headers=bearer(good))
        assert expired.status_code == 401
        bodies.append(expired.content)
    assert len(set(bodies)) == 1
    assert len(app.received) == 1


@pytest.mark.smart("RFC6750-02")
@pytest.mark.smart("RFC6750-03")
@pytest.mark.smart("RFC6750-08")
async def test_token_presentation_methods() -> None:
    f = await token_factory()
    token = await f.user("patient/Patient.rs", patient="p1")
    strict = guarded_app(f)
    async with http(strict) as client:
        query = await client.get("/r4/Patient/p1", params={"access_token": token})
        form = await client.post("/r4/Patient/_search", data={"access_token": token, "_id": "p1"})
        both = await client.get(
            "/r4/Patient/p1", params={"access_token": token}, headers=bearer(token)
        )
    for response in (query, form, both):
        assert response.status_code == 400
        assert response.headers["WWW-Authenticate"] == f'{REALM_R4}, error="invalid_request"'
        assert outcome(response) == "invalid"
    assert strict.received == []
    lenient = guarded_app(f, settings=guard_settings(allow_query_token=True, allow_form_token=True))
    async with http(lenient) as client:
        query = await client.get("/r4/Patient/p1", params={"access_token": token, "x": "1"})
        form = await client.post("/r4/Patient/_search", data={"access_token": token, "_id": "p1"})
        both = await client.get(
            "/r4/Patient/p1", params={"access_token": token}, headers=bearer(token)
        )
    assert query.status_code == form.status_code == 200
    assert both.status_code == 400
    for scope in lenient.received:
        assert token.encode() not in cast("bytes", scope["query_string"])
        assert token.encode() not in lenient.bodies[id(scope)]


async def test_public_paths_and_unguarded_paths() -> None:
    app = guarded_app(await token_factory(), settings=guard_settings(endpoints=TWO))
    async with http(app) as client:
        for path in ("/r4/metadata", "/r5/.well-known/smart-configuration", "/outside/anything"):
            assert (await client.get(path)).status_code == 200, path
        cors = await client.options("/r4/Observation")
        assert cors.status_code == 200


async def test_each_endpoint_accepts_only_its_own_tokens() -> None:
    f = await token_factory()
    app = guarded_app(f, settings=guard_settings(endpoints=TWO))
    r4_token = await f.user("patient/Patient.rs", patient="p1")
    r5_token = await f.user("patient/Patient.rs", patient="p1", aud=R5)
    async with http(app) as client:
        assert (await client.get("/r4/Patient/p1", headers=bearer(r4_token))).status_code == 200
        assert (await client.get("/r5/Patient/p1", headers=bearer(r5_token))).status_code == 200
        wrong = await client.get("/r5/Patient/p1", headers=bearer(r4_token))
        assert wrong.status_code == 401
        assert wrong.headers["WWW-Authenticate"] == f'Bearer realm="{R5}", error="invalid_token"'


async def test_malformed_requests_are_400() -> None:
    f = await token_factory()
    token = await f.user("patient/Patient.rs", patient="p1")
    async with http(guarded_app(f)) as client:
        for path in ("/r4/NotAType/1", "/r4/Patient/1/extra/more", "/r4/Patient//1"):
            response = await client.get(path, headers=bearer(token))
            assert response.status_code == 400
            assert outcome(response) == "invalid"


async def test_authorization_server_outage_fails_closed() -> None:
    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down", request=request)

    settings = guard_settings(
        validation="introspection",
        introspection_endpoint=f"{AUTH}/introspect",
        resource_server_credential=SecretStr("frs_x"),
    )
    validator = IntrospectionValidator(settings=settings, transport=httpx.MockTransport(down))
    app = guarded_app(await token_factory(), settings=settings, validator=validator)
    async with http(app) as client:
        response = await client.get("/r4/Patient/p1", headers=bearer("tok"))
    assert response.status_code == 503
    assert response.headers["Retry-After"] == "5"
    assert outcome(response) == "transient"
    assert app.received == []


async def test_oversized_bodies_are_413() -> None:
    f = await token_factory()
    token = await f.user("patient/*.cruds", patient="p1")
    app = guarded_app(f, settings=guard_settings(max_body_bytes=1024))
    async with http(app) as client:
        response = await client.post("/r4/Observation", content=b"x" * 2048, headers=bearer(token))
    assert response.status_code == 413
    assert outcome(response) == "too-long"


async def test_undecodable_form_body_is_400() -> None:
    f = await token_factory()
    async with http(guarded_app(f)) as client:
        response = await client.post(
            "/r4/Patient/_search",
            content=b"_id=\xff",
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
    assert response.status_code == 400
