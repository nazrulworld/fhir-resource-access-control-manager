"""The administrator-only ``fracm_app_state_trust`` client field (feature 006 FR-012, T007)."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from tests.http.test_registration_api import META, bearer, iat
from tests.support.app import ADMIN, build_app

if TYPE_CHECKING:
    from fracm.clients import SessionProvider

pytestmark = pytest.mark.anyio
CLIENT = {"redirect_uris": ["https://app.example.org/cb"], "scope": "launch/patient patient/*.rs"}
EXACT = {"system": "https://app.example.org/state", "code": "keys", "contexts": ["patient"]}
ORIGIN = {"system_origin": "https://app.example.org", "contexts": ["global", "user"]}
FIELD = "fracm_app_state_trust"


async def test_admin_create_patch_put_and_storage(sessions: SessionProvider) -> None:
    async with build_app(sessions).client() as http:
        created = await http.post(
            "/admin/clients", json={**CLIENT, FIELD: [EXACT, ORIGIN]}, headers=ADMIN
        )
        assert created.status_code == 201, created.text
        assert created.json()[FIELD] == [EXACT, ORIGIN]
        url = f"/admin/clients/{created.json()['client_id']}"
        patched = await http.patch(
            url,
            json={"client_name": "Renamed"},
            headers={**ADMIN, "If-Match": created.headers["etag"]},
        )
        assert patched.json()[FIELD] == [EXACT, ORIGIN]  # kept by a merge patch
        cleared = await http.patch(
            url, json={FIELD: []}, headers={**ADMIN, "If-Match": patched.headers["etag"]}
        )
        assert cleared.json()[FIELD] == []
        replaced = await http.put(
            url,
            json={**CLIENT, "client_type": "public", FIELD: [ORIGIN]},
            headers={**ADMIN, "If-Match": cleared.headers["etag"]},
        )
        assert replaced.json()[FIELD] == [ORIGIN]
        assert (await http.get(url, headers=ADMIN)).json()[FIELD] == [ORIGIN]


@pytest.mark.parametrize(
    "value",
    [
        "not-a-list",
        ["not-an-object"],
        [{"system": "https://app.example.org/state"}],
        [
            {
                "system": "https://a.example.org",
                "system_origin": "https://a.example.org",
                "contexts": ["user"],
            }
        ],
        [{"system_origin": "https://a.example.org/path", "contexts": ["user"]}],
        [{"system": "https://a.example.org", "contexts": ["nobody"]}],
    ],
)
async def test_admin_rejects_malformed_trust(sessions: SessionProvider, value: object) -> None:
    async with build_app(sessions).client() as http:
        bad = await http.post("/admin/clients", json={**CLIENT, FIELD: value}, headers=ADMIN)
        assert bad.status_code == 400, bad.text


async def test_dynamic_registration_rejects_the_field(sessions: SessionProvider) -> None:
    async with build_app(sessions).client() as http:
        response = await http.post(
            "/register", json={**META, FIELD: [ORIGIN]}, headers=bearer(await iat(http))
        )
        assert response.status_code == 400
        assert response.json()["error"] == "invalid_client_metadata"
        ok = await http.post("/register", json=META, headers=bearer(await iat(http)))
        assert FIELD not in ok.json()
        token = ok.json()["registration_access_token"]
        url = ok.json()["registration_client_uri"]
        update = {k: v for k, v in ok.json().items() if k in META or k == "client_id"}
        changed = await http.put(url, json={**update, FIELD: [ORIGIN]}, headers=bearer(token))
        assert changed.status_code == 400
        assert changed.json()["error"] == "invalid_client_metadata"


async def test_self_update_keeps_administrator_fields(sessions: SessionProvider) -> None:
    """An RFC 7592 update cannot see or set admin-only fields, so it must not reset them."""
    async with build_app(sessions).client() as http:
        ok = await http.post("/register", json=META, headers=bearer(await iat(http)))
        client_id = ok.json()["client_id"]
        admin_url = f"/admin/clients/{client_id}"
        current = await http.get(admin_url, headers=ADMIN)
        patched = await http.patch(
            admin_url,
            json={FIELD: [ORIGIN], "fracm_pre_authorized": True},
            headers={**ADMIN, "If-Match": current.headers["etag"]},
        )
        assert patched.status_code == 200, patched.text
        update = {k: v for k, v in ok.json().items() if k in META or k == "client_id"}
        changed = await http.put(
            ok.json()["registration_client_uri"],
            json={**update, "client_name": "Renamed"},
            headers=bearer(ok.json()["registration_access_token"]),
        )
        assert changed.status_code == 200, changed.text
        after = (await http.get(admin_url, headers=ADMIN)).json()
        assert after["client_name"] == "Renamed"
        assert after[FIELD] == [ORIGIN]
        assert after["fracm_pre_authorized"] is True
