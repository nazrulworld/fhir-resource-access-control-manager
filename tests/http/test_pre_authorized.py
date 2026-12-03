"""The administrator-only ``fracm_pre_authorized`` client field (FR-025a, research R9)."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from tests.http.test_registration_api import META, bearer, iat
from tests.support.app import ADMIN, build_app

if TYPE_CHECKING:
    from fracm.clients import SessionProvider

pytestmark = pytest.mark.anyio
CLIENT = {"redirect_uris": ["https://app.example.org/cb"], "scope": "launch/patient patient/*.rs"}


async def test_admin_create_put_and_patch(sessions: SessionProvider) -> None:
    async with build_app(sessions).client() as http:
        created = await http.post(
            "/admin/clients", json={**CLIENT, "fracm_pre_authorized": True}, headers=ADMIN
        )
        assert created.status_code == 201, created.text
        body = created.json()
        assert body["fracm_pre_authorized"] is True
        url = f"/admin/clients/{body['client_id']}"
        patched = await http.patch(
            url,
            json={"client_name": "Renamed"},
            headers={**ADMIN, "If-Match": created.headers["etag"]},
        )
        assert patched.json()["fracm_pre_authorized"] is True  # kept by a merge patch
        cleared = await http.patch(
            url,
            json={"fracm_pre_authorized": False},
            headers={**ADMIN, "If-Match": patched.headers["etag"]},
        )
        assert cleared.json()["fracm_pre_authorized"] is False
        replaced = await http.put(
            url,
            json={**CLIENT, "client_type": "public", "fracm_pre_authorized": True},
            headers={**ADMIN, "If-Match": cleared.headers["etag"]},
        )
        assert replaced.json()["fracm_pre_authorized"] is True
        stored = await http.get(url, headers=ADMIN)
        assert stored.json()["fracm_pre_authorized"] is True
        bad = await http.post(
            "/admin/clients", json={**CLIENT, "fracm_pre_authorized": "yes"}, headers=ADMIN
        )
        assert bad.status_code == 400


async def test_dynamic_registration_rejects_the_field(sessions: SessionProvider) -> None:
    async with build_app(sessions).client() as http:
        token = await iat(http)
        response = await http.post(
            "/register", json={**META, "fracm_pre_authorized": True}, headers=bearer(token)
        )
        assert response.status_code == 400
        assert response.json()["error"] == "invalid_client_metadata"
        ok = await http.post("/register", json=META, headers=bearer(await iat(http)))
        assert "fracm_pre_authorized" not in ok.json()
