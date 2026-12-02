from __future__ import annotations

import pytest

from fracm.admin import admin_router
from fracm.clients import ClientEventType, SessionProvider
from tests.support.app import ADMIN, build_app
from tests.support.clients import REDIRECT, make_service
from tests.support.keys import public_jwks, rsa_key

pytestmark = pytest.mark.anyio

PUBLIC = {
    "client_type": "public",
    "redirect_uris": [REDIRECT],
    "scope": "launch/patient patient/*.rs openid fhirUser",
    "client_name": "Demo",
}


async def test_requires_admin_authorization(sessions: SessionProvider) -> None:
    async with build_app(sessions).client() as http:
        assert (await http.get("/admin/clients")).status_code == 401
        assert (
            await http.get("/admin/clients", headers={"Authorization": "Bearer x"})
        ).status_code == 401


def test_router_cannot_be_built_without_authorizer() -> None:
    with pytest.raises(TypeError):
        admin_router(make_service(), None)  # type: ignore[call-arg]


async def test_create_public_and_symmetric(sessions: SessionProvider) -> None:
    app = build_app(sessions)
    async with app.client() as http:
        created = await http.post("/admin/clients", json=PUBLIC, headers=ADMIN)
        assert created.status_code == 201
        body = created.json()
        assert body["token_endpoint_auth_method"] == "none"
        assert "client_secret" not in body
        assert created.headers["etag"] == '"1"'
        assert created.headers["location"].endswith(f"/admin/clients/{body['client_id']}")
        assert "cache-control" not in created.headers

        sym = await http.post(
            "/admin/clients",
            json={**PUBLIC, "client_type": "confidential-symmetric"},
            headers=ADMIN,
        )
        assert sym.status_code == 201
        assert len(sym.json()["client_secret"]) == 43
        assert sym.headers["cache-control"] == "no-store"
    assert app.listener.events[0].actor == "admin-1"


async def test_validation_and_duplicate_errors(sessions: SessionProvider) -> None:
    async with build_app(sessions).client() as http:
        bad = await http.post(
            "/admin/clients",
            json={
                **PUBLIC,
                "redirect_uris": ["http://app.example.org/cb"],
                "scope": "patient/X.sr",
            },
            headers=ADMIN,
        )
        assert bad.status_code == 400
        assert bad.headers["content-type"] == "application/problem+json"
        problem = bad.json()
        assert problem["type"] == "urn:fracm:problem:invalid-client"
        assert {i["code"] for i in problem["issues"]} == {"redirect-uri-insecure", "invalid-scope"}
        not_json = await http.post("/admin/clients", content=b"{", headers=ADMIN)
        assert not_json.json()["type"] == "urn:fracm:problem:invalid-json"
        array = await http.post("/admin/clients", json=[1], headers=ADMIN)
        assert array.status_code == 400
        await http.post("/admin/clients", json={**PUBLIC, "client_id": "fixed"}, headers=ADMIN)
        dup = await http.post(
            "/admin/clients", json={**PUBLIC, "client_id": "fixed"}, headers=ADMIN
        )
        assert dup.status_code == 409
        assert dup.json()["type"] == "urn:fracm:problem:duplicate-client-id"


async def test_list_get_and_pagination(sessions: SessionProvider) -> None:
    app = build_app(sessions)
    async with app.client() as http:
        for n in range(3):
            await http.post("/admin/clients", json={**PUBLIC, "client_id": f"c{n}"}, headers=ADMIN)
            app.clock.advance(seconds=1)
        page = (await http.get("/admin/clients?limit=2", headers=ADMIN)).json()
        assert [c["client_id"] for c in page["items"]] == ["c0", "c1"]
        rest = (
            await http.get(f"/admin/clients?cursor={page['next_cursor']}", headers=ADMIN)
        ).json()
        assert [c["client_id"] for c in rest["items"]] == ["c2"]
        assert rest["next_cursor"] is None
        filtered = (await http.get("/admin/clients?status=disabled", headers=ADMIN)).json()
        assert filtered["items"] == []
        assert (await http.get("/admin/clients?cursor=@@", headers=ADMIN)).status_code == 400
        one = await http.get("/admin/clients/c1", headers=ADMIN)
        assert one.json()["client_name"] == "Demo"
        assert one.headers["etag"] == '"1"'
        assert (await http.get("/admin/clients/nope", headers=ADMIN)).status_code == 404


async def test_put_and_patch_with_if_match(sessions: SessionProvider) -> None:
    async with build_app(sessions).client() as http:
        await http.post("/admin/clients", json={**PUBLIC, "client_id": "c"}, headers=ADMIN)
        missing = await http.put("/admin/clients/c", json=PUBLIC, headers=ADMIN)
        assert missing.status_code == 428
        stale = await http.put(
            "/admin/clients/c", json=PUBLIC, headers={**ADMIN, "If-Match": '"9"'}
        )
        assert stale.status_code == 412
        garbage = await http.put(
            "/admin/clients/c", json=PUBLIC, headers={**ADMIN, "If-Match": "x"}
        )
        assert garbage.status_code == 412
        put = await http.put(
            "/admin/clients/c",
            json={**PUBLIC, "client_name": "Put"},
            headers={**ADMIN, "If-Match": '"1"'},
        )
        assert put.status_code == 200
        assert put.json()["client_name"] == "Put"
        assert put.headers["etag"] == '"2"'
        patch = await http.patch(
            "/admin/clients/c",
            json={"client_name": None, "tos_uri": "https://app.example.org/tos"},
            headers={**ADMIN, "If-Match": 'W/"2"'},
        )
        assert patch.status_code == 200
        assert "client_name" not in patch.json()
        assert patch.json()["tos_uri"] == "https://app.example.org/tos"
        assert (await http.patch("/admin/clients/c", json={}, headers=ADMIN)).status_code == 428
        bad = await http.patch(
            "/admin/clients/c", json={"redirect_uris": []}, headers={**ADMIN, "If-Match": '"3"'}
        )
        assert bad.status_code == 400


async def test_disable_enable_rotate_delete(sessions: SessionProvider) -> None:
    app = build_app(sessions)
    async with app.client() as http:
        await http.post("/admin/clients", json={**PUBLIC, "client_id": "pub"}, headers=ADMIN)
        sym = (
            await http.post(
                "/admin/clients",
                json={**PUBLIC, "client_id": "sym", "client_type": "confidential-symmetric"},
                headers=ADMIN,
            )
        ).json()
        disabled = await http.post("/admin/clients/pub/disable", headers=ADMIN)
        assert disabled.json()["status"] == "disabled"
        enabled = await http.post("/admin/clients/pub/enable", headers=ADMIN)
        assert enabled.json()["status"] == "active"
        rotated = await http.post(
            "/admin/clients/sym/rotate-secret", json={"grace_period_seconds": 60}, headers=ADMIN
        )
        assert rotated.status_code == 200
        assert rotated.headers["cache-control"] == "no-store"
        new_secret = rotated.json()["client_secret"]
        assert rotated.json()["client_secret_expires_at"] == 0
        assert await app.clients.verify_secret("sym", new_secret)
        assert await app.clients.verify_secret("sym", sym["client_secret"])
        no_body = await http.post("/admin/clients/sym/rotate-secret", headers=ADMIN)
        assert no_body.status_code == 200
        assert not await app.clients.verify_secret("sym", new_secret)
        not_sym = await http.post("/admin/clients/pub/rotate-secret", headers=ADMIN)
        assert not_sym.status_code == 409
        too_long = await http.post(
            "/admin/clients/sym/rotate-secret", json={"grace_period_seconds": 10**9}, headers=ADMIN
        )
        assert too_long.status_code == 422
        assert (await http.delete("/admin/clients/pub", headers=ADMIN)).status_code == 204
        assert (await http.delete("/admin/clients/pub", headers=ADMIN)).status_code == 404
    kinds = [e.type for e in app.listener.events]
    assert ClientEventType.DELETED in kinds
    assert ClientEventType.SECRET_ROTATED in kinds


async def test_asymmetric_with_jwks(sessions: SessionProvider) -> None:
    async with build_app(sessions).client() as http:
        created = await http.post(
            "/admin/clients",
            json={
                "token_endpoint_auth_method": "private_key_jwt",
                "grant_types": ["client_credentials"],
                "scope": "system/*.rs",
                "jwks": public_jwks(rsa_key()),
            },
            headers=ADMIN,
        )
        assert created.status_code == 201
        assert created.json()["client_type"] == "confidential-asymmetric"


async def test_admin_router_without_registration(sessions: SessionProvider) -> None:
    import httpx  # noqa: PLC0415
    from fastapi import FastAPI  # noqa: PLC0415

    from tests.support.app import static_authorizer  # noqa: PLC0415

    app = FastAPI()
    app.include_router(
        admin_router(make_service(sessions=sessions), None, authorize=static_authorizer)
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app), base_url="https://a.example.org"
    ) as http:
        assert (await http.get("/clients", headers=ADMIN)).status_code == 200
        assert (await http.get("/initial-access-tokens", headers=ADMIN)).status_code == 404
