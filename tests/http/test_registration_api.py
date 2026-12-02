from __future__ import annotations

from datetime import timedelta

import httpx
import pytest
from fastapi import HTTPException, Request

from fracm.clients import ClientEventType, RegistrationOrigin, SessionProvider
from fracm.config import PolicyProfile, RegistrationSettings
from fracm.scopes import parse_scopes
from tests.support.app import ADMIN, AppHarness, build_app
from tests.support.clients import R4, REDIRECT, registry_settings
from tests.support.keys import public_jwks, rsa_key
from tests.support.statements import statement, trusted_issuer

pytestmark = pytest.mark.anyio
META = {
    "redirect_uris": [REDIRECT],
    "client_name": "Self-registered",
    "scope": "launch/patient patient/*.rs",
}


async def iat(http: httpx.AsyncClient, **body: object) -> str:
    response = await http.post(
        "/admin/initial-access-tokens", json={"expires_in": 3600, **body}, headers=ADMIN
    )
    assert response.status_code == 201
    assert response.headers["cache-control"] == "no-store"
    return str(response.json()["token"])


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def test_full_lifecycle_with_plain_http(sessions: SessionProvider) -> None:
    app = build_app(sessions)
    async with app.client() as http:
        token = await iat(http)
        created = await http.post("/register", json=META, headers=bearer(token))
        assert created.status_code == 201
        assert created.headers["cache-control"] == "no-store"
        assert created.headers["pragma"] == "no-cache"
        body = created.json()
        for field in (
            "client_id",
            "client_id_issued_at",
            "registration_access_token",
            "registration_client_uri",
        ):
            assert field in body
        assert body["token_endpoint_auth_method"] == "none"
        assert body["client_name"] == "Self-registered"
        assert "client_secret" not in body
        uri = httpx.URL(body["registration_client_uri"])
        rat = bearer(body["registration_access_token"])

        read = await http.get(uri.path, headers=rat)
        assert read.status_code == 200
        assert read.json()["client_id"] == body["client_id"]
        assert "registration_access_token" not in read.json()

        update = {
            **META,
            "client_id": body["client_id"],
            "client_name": "Renamed",
            "scope": "launch/patient patient/*.cruds",
        }
        updated = await http.put(uri.path, json=update, headers=rat)
        assert updated.status_code == 200
        assert updated.json()["client_name"] == "Renamed"
        assert updated.json()["scope"] == "launch/patient patient/*.rs"  # cannot broaden

        assert (await http.delete(uri.path, headers=rat)).status_code == 204
        assert (await http.get(uri.path, headers=rat)).status_code == 401
    assert [e.type for e in app.listener.events] == [
        ClientEventType.CREATED,
        ClientEventType.DELETED,
    ]
    assert all(e.origin is RegistrationOrigin.DYNAMIC for e in app.listener.events)


async def test_symmetric_registration_returns_secret(sessions: SessionProvider) -> None:
    async with build_app(sessions).client() as http:
        token = await iat(http)
        created = await http.post(
            "/register",
            json={**META, "token_endpoint_auth_method": "client_secret_basic"},
            headers=bearer(token),
        )
        body = created.json()
        assert len(body["client_secret"]) == 43
        assert body["client_secret_expires_at"] == 0


async def test_initial_access_token_rules(sessions: SessionProvider) -> None:
    app = build_app(sessions)
    async with app.client() as http:
        missing = await http.post("/register", json=META)
        assert missing.status_code == 401
        assert missing.headers["www-authenticate"] == 'Bearer error="invalid_token"'
        assert missing.json()["error"] == "invalid_token"
        wrong = await http.post("/register", json=META, headers=bearer("nope"))
        assert wrong.status_code == 401
        basic = await http.post("/register", json=META, headers={"Authorization": "Basic abc"})
        assert basic.status_code == 401
        token = await iat(http)
        assert (await http.post("/register", json=META, headers=bearer(token))).status_code == 201
        assert (await http.post("/register", json=META, headers=bearer(token))).status_code == 401
        expiring = await iat(http, expires_in=60)
        app.clock.advance(seconds=120)
        assert (
            await http.post("/register", json=META, headers=bearer(expiring))
        ).status_code == 401
        listed = (await http.get("/admin/initial-access-tokens", headers=ADMIN)).json()
        assert len(listed) == 2
        assert all("token" not in t for t in listed)
        revoked_token = await iat(http, max_uses=5)
        token_id = (await http.get("/admin/initial-access-tokens", headers=ADMIN)).json()[0]["id"]
        assert (
            await http.delete(f"/admin/initial-access-tokens/{token_id}", headers=ADMIN)
        ).status_code == 204
        assert (
            await http.post("/register", json=META, headers=bearer(revoked_token))
        ).status_code == 401
        missing_id = "00000000-0000-0000-0000-000000000000"
        assert (
            await http.delete(f"/admin/initial-access-tokens/{missing_id}", headers=ADMIN)
        ).status_code == 404
        unknown = await http.post(
            "/admin/initial-access-tokens",
            json={"expires_in": 60, "profile": "nope"},
            headers=ADMIN,
        )
        assert unknown.status_code == 400


async def test_profile_narrows_scope(sessions: SessionProvider) -> None:
    settings = registry_settings(
        registration=RegistrationSettings(
            enabled=True,
            profiles={
                "default": PolicyProfile(),
                "open": PolicyProfile(),
                "partner": PolicyProfile(
                    scope_ceiling=parse_scopes("patient/Observation.rs"),
                    audience_ceiling=frozenset({R4}),
                ),
            },
        )
    )
    async with build_app(sessions, settings=settings).client() as http:
        token = await iat(http, profile="partner")
        created = await http.post(
            "/register", json={**META, "scope": "patient/*.cruds"}, headers=bearer(token)
        )
        assert created.json()["scope"] == "patient/Observation.rs"
        assert created.json()["fhir_audiences"] == [R4]


async def test_metadata_errors(sessions: SessionProvider) -> None:
    async with build_app(sessions).client() as http:
        token = await iat(http, max_uses=20)
        auth = bearer(token)
        insecure = await http.post(
            "/register", json={**META, "redirect_uris": ["http://app.example.org/cb"]}, headers=auth
        )
        assert insecure.status_code == 400
        assert insecure.json()["error"] == "invalid_redirect_uri"
        both = await http.post(
            "/register",
            json={
                "token_endpoint_auth_method": "private_key_jwt",
                "grant_types": ["client_credentials"],
                "scope": "system/*.rs",
                "jwks": public_jwks(rsa_key()),
                "jwks_uri": "https://keys.example.org/jwks",
            },
            headers=auth,
        )
        assert both.json()["error"] == "invalid_client_metadata"
        for bad in (
            {**META, "client_id": "mine"},
            {**META, "status": "active"},
            {**META, "client_secret": "x"},
            {**META, "response_types": ["token"]},
        ):
            response = await http.post("/register", json=bad, headers=auth)
            assert response.json()["error"] == "invalid_client_metadata", bad
        not_json = await http.post(
            "/register", content=b"{", headers={**auth, "Content-Type": "application/json"}
        )
        assert not_json.status_code == 400
        array = await http.post("/register", json=[], headers=auth)
        assert array.status_code == 400
        wrong_type = await http.post(
            "/register",
            content=b"a=b",
            headers={**auth, "Content-Type": "application/x-www-form-urlencoded"},
        )
        assert wrong_type.status_code == 415
        statement_type = await http.post(
            "/register", json={**META, "software_statement": 5}, headers=auth
        )
        assert statement_type.json()["error"] == "invalid_software_statement"


async def test_open_registration(sessions: SessionProvider) -> None:
    settings = registry_settings(
        registration=RegistrationSettings(enabled=True, open_registration=True)
    )
    async with build_app(sessions, settings=settings).client() as http:
        created = await http.post(
            "/register", json={**META, "scope": "user/*.cruds patient/*.rs openid"}
        )
        assert created.status_code == 201
        assert created.json()["scope"] == "openid patient/*.rs"
        symmetric = await http.post(
            "/register", json={**META, "token_endpoint_auth_method": "client_secret_basic"}
        )
        assert symmetric.json()["error"] == "invalid_client_metadata"


async def test_software_statements(sessions: SessionProvider) -> None:
    settings = registry_settings(
        registration=RegistrationSettings(
            enabled=True,
            trusted_statement_issuers=(trusted_issuer(),),
            profiles={
                "default": PolicyProfile(),
                "open": PolicyProfile(),
                "vendor": PolicyProfile(),
            },
        )
    )
    app = build_app(sessions, settings=settings)
    async with app.client() as http:
        signed = statement(
            {
                "software_id": "vendor-app",
                "client_name": "From statement",
                "redirect_uris": [REDIRECT],
            }
        )
        created = await http.post(
            "/register",
            json={
                "client_name": "Plain",
                "redirect_uris": ["https://evil.example.org/cb"],
                "software_statement": signed,
            },
        )
        assert created.status_code == 201
        body = created.json()
        assert body["client_name"] == "From statement"
        assert body["redirect_uris"] == [REDIRECT]
        assert body["software_id"] == "vendor-app"
        assert "software_statement" not in body
        untrusted = statement({"iss": "https://other.example.org"})
        rejected = await http.post("/register", json={**META, "software_statement": untrusted})
        assert rejected.json()["error"] == "unapproved_software_statement"
        tampered = await http.post(
            "/register", json={**META, "software_statement": signed[:-4] + "AAAA"}
        )
        assert tampered.json()["error"] == "invalid_software_statement"
        token = await iat(http)
        both = await http.post(
            "/register", json={"software_statement": signed}, headers=bearer(token)
        )
        assert both.status_code == 201


async def test_rfc7592_errors(sessions: SessionProvider) -> None:
    async with build_app(sessions).client() as http:
        token = await iat(http, max_uses=2)
        first = (await http.post("/register", json=META, headers=bearer(token))).json()
        second = (await http.post("/register", json=META, headers=bearer(token))).json()
        path = httpx.URL(first["registration_client_uri"]).path
        other_token = bearer(second["registration_access_token"])
        assert (await http.get(path, headers=other_token)).status_code == 401
        assert (await http.get(path)).status_code == 401
        assert (await http.get("/register/unknown", headers=other_token)).status_code == 401
        own = bearer(first["registration_access_token"])
        no_id = await http.put(path, json=META, headers=own)
        assert no_id.json()["error"] == "invalid_client_metadata"
        for field in ("registration_access_token", "client_id_issued_at", "status"):
            response = await http.put(
                path, json={**META, "client_id": first["client_id"], field: "x"}, headers=own
            )
            assert response.json()["error"] == "invalid_client_metadata", field
        bad_redirect = await http.put(
            path,
            json={
                **META,
                "client_id": first["client_id"],
                "redirect_uris": ["http://x.example.org"],
            },
            headers=own,
        )
        assert bad_redirect.json()["error"] == "invalid_redirect_uri"
        bad_json = await http.put(path, content=b"[", headers=own)
        assert bad_json.status_code == 400
        assert (await http.delete("/register/unknown", headers=own)).status_code == 401


async def test_token_rotation_on_update(sessions: SessionProvider) -> None:
    settings = registry_settings(
        registration=RegistrationSettings(enabled=True, registration_access_token_rotation=True)
    )
    async with build_app(sessions, settings=settings).client() as http:
        token = await iat(http)
        created = (await http.post("/register", json=META, headers=bearer(token))).json()
        path = httpx.URL(created["registration_client_uri"]).path
        old = bearer(created["registration_access_token"])
        updated = await http.put(
            path, json={**META, "client_id": created["client_id"]}, headers=old
        )
        new = updated.json()["registration_access_token"]
        assert new != created["registration_access_token"]
        assert (await http.get(path, headers=old)).status_code == 401
        assert (await http.get(path, headers=bearer(new))).status_code == 200


async def test_before_register_guard(sessions: SessionProvider) -> None:
    calls: list[str] = []

    async def limiter(request: Request) -> None:
        calls.append(request.url.path)
        raise HTTPException(status_code=429, headers={"Retry-After": "30"})

    app: AppHarness = build_app(sessions, before_register=limiter)
    async with app.client() as http:
        response = await http.post("/register", json=META)
    assert response.status_code == 429
    assert response.headers["retry-after"] == "30"
    assert calls == ["/register"]


async def test_disabled_registration(sessions: SessionProvider) -> None:
    settings = registry_settings(registration=RegistrationSettings(enabled=False))
    async with build_app(sessions, settings=settings).client() as http:
        response = await http.post("/register", json=META)
    assert response.json()["error"] == "invalid_client_metadata"


async def test_initial_access_tokens_can_be_disabled(sessions: SessionProvider) -> None:
    settings = registry_settings(
        registration=RegistrationSettings(enabled=True, initial_access_tokens=False)
    )
    app = build_app(sessions, settings=settings)
    issued = await app.registration.issue_initial_access_token(
        expires_in=timedelta(hours=1), actor=None
    )
    async with app.client() as http:
        response = await http.post("/register", json=META, headers=bearer(issued.value.reveal()))
    assert response.status_code == 401


async def test_concurrent_use_of_single_use_token() -> None:
    import anyio  # noqa: PLC0415

    from fracm.clients import InMemorySessionProvider  # noqa: PLC0415

    app = build_app(InMemorySessionProvider())
    issued = await app.registration.issue_initial_access_token(
        expires_in=timedelta(hours=1), actor=None
    )
    statuses: list[int] = []

    async def register() -> None:
        async with app.client() as http:
            response = await http.post(
                "/register", json=META, headers=bearer(issued.value.reveal())
            )
            statuses.append(response.status_code)

    async with anyio.create_task_group() as group:
        for _ in range(3):
            group.start_soon(register)
    assert sorted(statuses) == [201, 401, 401]
