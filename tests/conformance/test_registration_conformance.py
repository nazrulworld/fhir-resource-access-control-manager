"""Conformance tests for RFC 7591 / RFC 7592 and SMART asymmetric-client registration."""

from __future__ import annotations

from typing import TYPE_CHECKING

import httpx
import pytest

from fracm.clients import InMemorySessionProvider
from fracm.config import RegistrationSettings
from tests.support.app import ADMIN, build_app
from tests.support.clients import REDIRECT, registry_settings
from tests.support.keys import public_jwk, public_jwks, rsa_key
from tests.support.statements import statement, trusted_issuer

if TYPE_CHECKING:
    from collections.abc import Mapping

pytestmark = pytest.mark.anyio
META = {"redirect_uris": [REDIRECT], "scope": "launch/patient patient/*.rs"}
BACKEND = {
    "token_endpoint_auth_method": "private_key_jwt",
    "grant_types": ["client_credentials"],
    "scope": "system/*.rs",
}


async def _registered(http: httpx.AsyncClient, body: Mapping[str, object]) -> httpx.Response:
    token = (
        await http.post("/admin/initial-access-tokens", json={"expires_in": 60}, headers=ADMIN)
    ).json()["token"]
    return await http.post("/register", json=body, headers={"Authorization": f"Bearer {token}"})


def _http(**settings: object) -> httpx.AsyncClient:
    app = build_app(
        InMemorySessionProvider(), settings=registry_settings(**settings) if settings else None
    )
    return app.client()


@pytest.mark.smart("RFC7591-01")
@pytest.mark.smart("RFC7591-03")
@pytest.mark.smart("RFC7591-08")
async def test_successful_registration_response() -> None:
    async with _http() as http:
        response = await _registered(
            http, {**META, "token_endpoint_auth_method": "client_secret_basic"}
        )
    body = response.json()
    assert response.status_code == 201
    assert {"client_id", "client_id_issued_at", "client_secret", "client_secret_expires_at"} <= set(
        body
    )
    assert body["redirect_uris"] == [REDIRECT]
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["pragma"] == "no-cache"


@pytest.mark.smart("RFC7591-02")
async def test_server_reports_replaced_values() -> None:
    async with _http(
        registration=RegistrationSettings(enabled=True, open_registration=True)
    ) as http:
        response = await http.post("/register", json={**META, "scope": "user/*.cruds patient/*.rs"})
    assert response.json()["scope"] == "patient/*.rs"


@pytest.mark.smart("RFC7591-04")
async def test_error_codes() -> None:
    async with _http() as http:
        redirect = await _registered(http, {**META, "redirect_uris": ["http://x.example.org"]})
        metadata = await _registered(http, {**META, "grant_types": ["implicit"]})
    assert (redirect.status_code, redirect.json()["error"]) == (400, "invalid_redirect_uri")
    assert (metadata.status_code, metadata.json()["error"]) == (400, "invalid_client_metadata")


@pytest.mark.smart("RFC7591-05")
async def test_initial_access_token_is_a_bearer_token() -> None:
    async with _http() as http:
        assert (await http.post("/register", json=META)).status_code == 401
        assert (await _registered(http, META)).status_code == 201


@pytest.mark.smart("RFC7591-06")
async def test_statement_values_take_precedence() -> None:
    settings = {
        "registration": RegistrationSettings(
            enabled=True, trusted_statement_issuers=(trusted_issuer(),)
        )
    }
    async with _http(**settings) as http:
        signed = statement({"client_name": "Signed"})
        response = await http.post(
            "/register", json={**META, "client_name": "Plain", "software_statement": signed}
        )
    assert response.json()["client_name"] == "Signed"


@pytest.mark.smart("RFC7591-07")
async def test_unknown_metadata_has_no_effect() -> None:
    async with _http() as http:
        response = await _registered(http, {**META, "x-unknown": {"anything": True}})
    assert response.status_code == 201
    assert response.json()["token_endpoint_auth_method"] == "none"


@pytest.mark.smart("RFC7592-01")
@pytest.mark.smart("RFC7592-02")
@pytest.mark.smart("RFC7592-03")
@pytest.mark.smart("RFC7592-04")
async def test_client_configuration_endpoint() -> None:
    async with _http() as http:
        body = (await _registered(http, META)).json()
        path = httpx.URL(body["registration_client_uri"]).path
        auth = {"Authorization": f"Bearer {body['registration_access_token']}"}
        assert (await http.get(path, headers=auth)).status_code == 200
        put = await http.put(
            path, json={**META, "client_id": body["client_id"], "client_name": "x"}, headers=auth
        )
        assert put.json()["client_name"] == "x"
        assert (
            await http.put(
                path,
                json={**META, "client_id": body["client_id"], "registration_client_uri": "x"},
                headers=auth,
            )
        ).status_code == 400
        assert (await http.get("/register/unknown", headers=auth)).status_code == 401
        assert (await http.delete(path, headers=auth)).status_code == 204
        assert (await http.get(path, headers=auth)).status_code == 401


@pytest.mark.smart("SMART-ASYM-01")
@pytest.mark.smart("SMART-ASYM-02")
async def test_jwks_by_value_and_by_url() -> None:
    async with _http() as http:
        by_value = await _registered(http, {**BACKEND, "jwks": public_jwks(rsa_key())})
        by_url = await _registered(
            http, {**BACKEND, "jwks_uri": "https://keys.example.org/jwks.json"}
        )
    assert by_value.status_code == 201
    assert by_value.json()["jwks"] == public_jwks(rsa_key())
    assert by_url.json()["jwks_uri"] == "https://keys.example.org/jwks.json"


@pytest.mark.smart("SMART-ASYM-03")
@pytest.mark.smart("SMART-ASYM-04")
@pytest.mark.smart("SMART-ASYM-05")
async def test_key_registration_rules() -> None:
    no_kid = public_jwk(rsa_key())
    del no_kid["kid"]
    private = {**public_jwk(rsa_key()), "d": "AAAA"}
    async with _http() as http:
        for body in (
            {**BACKEND, "jwks_uri": "http://keys.example.org/jwks.json"},
            {**BACKEND, "jwks": {"keys": [no_kid]}},
            {**BACKEND, "jwks": {"keys": [private]}},
        ):
            response = await _registered(http, body)
            assert response.json()["error"] == "invalid_client_metadata", body
