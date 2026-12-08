"""The brand administrative API (feature 008 T037, T041; contracts/admin-api.md; FR-027a)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import httpx
import pytest
from fastapi import FastAPI, HTTPException, Request

from fracm.admin import AdminPrincipal, admin_router
from fracm.admin.brands import MAX_BRAND_BODY_BYTES
from fracm.brands import BrandStoreConflict, InMemoryBrandStore, brand_bundle_router
from fracm.storage import InMemorySessionProvider
from tests.support.app import ADMIN, ADMIN_TOKEN
from tests.support.brands import FHIR_R4, FHIR_R5, GH_URL, BrandWorld
from tests.support.clients import make_service, registry_settings

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Sequence
    from datetime import datetime

    from fracm.brands import BrandChange

pytestmark = pytest.mark.anyio
B = "/admin/brand-bundles"
GH = f"{B}/good-health/brands/gh"
EP = f"{B}/good-health/endpoints/gh-r4"
Json = dict[str, Any]


async def authorize(request: Request) -> AdminPrincipal:
    header = request.headers.get("authorization")
    if header == "Bearer reader":
        raise HTTPException(status_code=403, detail="forbidden")
    if header != f"Bearer {ADMIN_TOKEN}":
        raise HTTPException(status_code=401, detail="unauthorized")
    return AdminPrincipal(id="admin-1")


class Harness:
    def __init__(self, world: BrandWorld) -> None:
        self.world = world
        app = FastAPI()
        settings = registry_settings()
        app.include_router(
            admin_router(
                make_service(settings, sessions=InMemorySessionProvider()),
                None,
                authorize=authorize,
                brands=world.service,
            ),
            prefix="/admin",
        )
        app.include_router(brand_bundle_router(world.publisher))
        self.http = httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="https://ehr.example.org", headers=ADMIN
        )


@pytest.fixture
async def h() -> AsyncIterator[Harness]:
    harness = Harness(await BrandWorld().seeded())
    async with harness.http:
        yield harness


def issue_codes(response: httpx.Response) -> set[str]:
    return {i["code"] for i in response.json()["issues"]}


async def test_auth_is_required() -> None:
    harness = Harness(await BrandWorld().seeded())
    async with harness.http as http:
        assert (await http.get(B, headers={"Authorization": ""})).status_code == 401
        assert (await http.get(B, headers={"Authorization": "Bearer reader"})).status_code == 403
        assert (
            await http.put("/admin/brand-links", headers={"Authorization": ""})
        ).status_code == 401


async def test_list_and_get(h: Harness) -> None:
    bundles = (await h.http.get(B)).json()
    assert bundles[0]["id"] == "good-health"
    assert bundles[0]["url"] == GH_URL
    assert (bundles[0]["brand_count"], bundles[0]["endpoint_count"]) == (1, 1)
    one = await h.http.get(f"{B}/good-health")
    assert one.headers["etag"] == '"1"'
    assert one.json()["changed_at"].startswith("2026-12-04T10:00:00")
    brand = await h.http.get(GH)
    assert brand.headers["etag"] == '"1"'
    assert brand.json()["name"] == "Good Health"
    assert brand.json()["version"] == 1
    assert [b["id"] for b in (await h.http.get(f"{B}/good-health/brands")).json()] == ["gh"]
    assert [e["id"] for e in (await h.http.get(f"{B}/good-health/endpoints")).json()] == ["gh-r4"]
    endpoint = await h.http.get(EP)
    assert endpoint.json()["served_base_url"] == FHIR_R4
    links = (await h.http.get("/admin/brand-links")).json()
    assert links[0]["fhir_base_url"] == FHIR_R4
    assert links[0]["version"] == 1


async def test_not_found_codes(h: Harness) -> None:
    for path, code in (
        (f"{B}/nope", "brand-bundle-not-found"),
        (f"{B}/nope/brands", "brand-bundle-not-found"),
        (f"{B}/nope/endpoints", "brand-bundle-not-found"),
        (f"{B}/good-health/brands/nope", "brand-not-found"),
        (f"{B}/good-health/endpoints/nope", "brand-endpoint-not-found"),
        (f"{B}/nope/preview", "brand-bundle-not-found"),
    ):
        response = await h.http.get(path)
        assert response.status_code == 404, path
        assert response.json()["type"].endswith(code)
    response = await h.http.delete("/admin/brand-links", params={"fhir_base_url": FHIR_R5})
    assert response.json()["type"].endswith("brand-link-not-found")
    response = await h.http.post(f"{B}/nope/brands", json={})
    assert response.status_code == 404


@pytest.mark.smart("SMART-BRANDS-06")
async def test_admin_flow_reflects_writes_in_the_next_get(h: Harness) -> None:
    """Providers manage every must-support element; the public bundle follows at once."""
    before = await h.http.get("/brands/good-health.json")
    h.world.clock.advance(60)
    clinic: Json = {
        "id": "clinic",
        "name": "Good Health Clinic",
        "aliases": ["The Clinic"],
        "identifiers": [{"system": "urn:ietf:rfc:3986", "value": "https://clinic.example.org"}],
        "website": "https://clinic.example.org",
        "addresses": [
            {"lines": [], "city": "Odense", "state": "Syd", "postal_code": None, "country": "DK"}
        ],
        "categories": ["prov", "pharmacy"],
        "logo": {
            "url": "https://clinic.example.org/logo.png",
            "license_url": "https://clinic.example.org/l",
        },
        "related_bundles": [],
        "part_of": "gh",
        "portals": [],
        "extra_endpoints": [],
    }
    created = await h.http.post(f"{B}/good-health/brands", json=clinic)
    assert created.status_code == 201, created.text
    assert created.headers["etag"] == '"1"'
    after = await h.http.get("/brands/good-health.json")
    assert after.headers["etag"] != before.headers["etag"]
    assert after.json()["timestamp"] != before.json()["timestamp"]
    assert "Good Health Clinic" in after.text
    stale = await h.http.put(
        f"{B}/good-health/brands/clinic", json={**clinic, "name": "X"}, headers={"If-Match": '"9"'}
    )
    assert stale.status_code == 412
    blind = await h.http.put(f"{B}/good-health/brands/clinic", json=clinic)
    assert blind.status_code == 428
    updated = await h.http.put(
        f"{B}/good-health/brands/clinic",
        json={**clinic, "name": "Clinic 2"},
        headers={"If-Match": '"1"'},
    )
    assert updated.status_code == 200
    assert updated.headers["etag"] == '"2"'
    missing_if_match = await h.http.delete(f"{B}/good-health/brands/clinic")
    assert missing_if_match.status_code == 428
    deleted = await h.http.delete(f"{B}/good-health/brands/clinic", headers={"If-Match": '"2"'})
    assert deleted.status_code == 204
    assert "Clinic 2" not in (await h.http.get("/brands/good-health.json")).text


async def test_conflicts_and_invalid_bodies(h: Harness) -> None:
    gh = (await h.http.get(GH)).json()
    body = {k: v for k, v in gh.items() if k not in {"version", "created_at", "updated_at"}}
    exists = await h.http.post(f"{B}/good-health/brands", json=body)
    assert exists.status_code == 409
    assert exists.json()["type"].endswith("already-exists")
    invalid = await h.http.put(GH, json={**body, "name": ""}, headers={"If-Match": '"1"'})
    assert invalid.status_code == 422
    assert invalid.json()["type"].endswith("invalid-brand-data")
    assert issue_codes(invalid) == {"name-missing"}
    assert all(i["severity"] == "error" for i in invalid.json()["issues"])
    unknown = await h.http.put(GH, json={**body, "colour": "red"}, headers={"If-Match": '"1"'})
    assert unknown.status_code == 422
    assert issue_codes(unknown) == {"json-invalid"}
    mismatch = await h.http.put(GH, json={**body, "id": "other"}, headers={"If-Match": '"1"'})
    assert mismatch.status_code == 422
    assert mismatch.json()["type"].endswith("id-mismatch")
    not_json = await h.http.put(GH, content=b"{", headers={"If-Match": '"1"'})
    assert not_json.status_code == 400
    assert not_json.json()["type"].endswith("invalid-json")
    bad_if_match = await h.http.put(GH, json=body, headers={"If-Match": "abc"})
    assert bad_if_match.status_code == 412
    assert (await h.http.get(GH)).json()["name"] == "Good Health"


async def test_body_size_limit(h: Harness) -> None:
    big = b'{"id": "x", "name": "' + b"x" * MAX_BRAND_BODY_BYTES + b'"}'
    response = await h.http.post(f"{B}/good-health/brands", content=big)
    assert response.status_code == 413
    assert response.json()["type"].endswith("body-too-large")

    async def chunks() -> AsyncIterator[bytes]:
        yield big

    streamed = await h.http.post(f"{B}/good-health/brands", content=chunks())
    assert streamed.status_code == 413


async def test_bundle_routes(h: Harness) -> None:
    created = await h.http.post(B, json={"id": "other", "name": "Other provider"})
    assert created.status_code == 201
    assert created.json()["url"] == "https://ehr.example.org/brands/other.json"
    assert (await h.http.post(B, json={"id": "other", "name": "Other"})).status_code == 409
    put_new = await h.http.put(f"{B}/third", json={"id": "third", "name": "Third"})
    assert put_new.status_code == 201
    replaced = await h.http.put(
        f"{B}/third", json={"id": "third", "name": "Third!"}, headers={"If-Match": '"1"'}
    )
    assert replaced.status_code == 200
    assert replaced.json()["name"] == "Third!"
    not_empty = await h.http.delete(f"{B}/good-health", headers={"If-Match": '"1"'})
    assert not_empty.status_code == 422
    assert not_empty.json()["type"].endswith("bundle-not-empty")
    assert (await h.http.delete(f"{B}/third", headers={"If-Match": '"2"'})).status_code == 204
    preview = (await h.http.get(f"{B}/good-health/preview")).json()
    assert preview["bundle"]["resourceType"] == "Bundle"
    assert [w["code"] for w in preview["warnings"]] == ["address-combination"]


async def test_endpoint_and_link_routes(h: Harness) -> None:
    # Deleting an endpoint used by a portal and a link is refused, the store unchanged.
    refused = await h.http.delete(EP, headers={"If-Match": '"1"'})
    assert refused.status_code == 422
    assert {"reference-unknown", "link-endpoint-absent"} <= issue_codes(refused)
    # Switching a linked served endpoint off is refused until the link is removed (US5-8).
    endpoint = (await h.http.get(EP)).json()
    body = {k: v for k, v in endpoint.items() if k not in {"version", "created_at", "updated_at"}}
    off = await h.http.put(EP, json={**body, "status": "off"}, headers={"If-Match": '"1"'})
    assert off.status_code == 422
    assert "link-endpoint-absent" in issue_codes(off)
    # Making the linked brand inactive is refused and names the link (spec Edge Cases).
    gh = (await h.http.get(GH)).json()
    brand_body = {k: v for k, v in gh.items() if k not in {"version", "created_at", "updated_at"}}
    inactive = await h.http.put(
        GH, json={**brand_body, "status": "inactive"}, headers={"If-Match": '"1"'}
    )
    assert inactive.status_code == 422
    paths = {
        i["path"] for i in inactive.json()["issues"] if i["code"] == "link-identifier-unmatched"
    }
    assert paths == {"/links/https:~1~1ehr.example.org~1fhir~1r4/identifier"}
    assert (await h.http.get(GH)).json()["status"] == "active"
    removed = await h.http.delete(
        "/admin/brand-links", params={"fhir_base_url": FHIR_R4 + "/"}, headers={"If-Match": '"1"'}
    )
    assert removed.status_code == 204
    # The bundle has no links; its last brand becomes inactive and it is still served (valid).
    last = await h.http.put(
        GH, json={**brand_body, "status": "inactive"}, headers={"If-Match": '"1"'}
    )
    assert last.status_code == 200, last.text
    now_off = await h.http.put(EP, json={**body, "status": "off"}, headers={"If-Match": '"1"'})
    assert now_off.status_code == 200
    public = await h.http.get("/brands/good-health.json")
    assert public.status_code == 200
    assert public.json()["entry"] == []
    # Links: create, replace, conflict.
    on = await h.http.put(EP, json=body, headers={"If-Match": '"2"'})
    assert on.status_code == 200
    reactivated = await h.http.put(GH, json=brand_body, headers={"If-Match": '"2"'})
    assert reactivated.status_code == 200
    link = {"fhir_base_url": FHIR_R4, "bundle_id": "good-health", "identifier": None}
    made = await h.http.put("/admin/brand-links", json=link)
    assert made.status_code == 201
    again = await h.http.put("/admin/brand-links", json=link)
    assert again.status_code == 428
    replaced = await h.http.put("/admin/brand-links", json=link, headers={"If-Match": '"1"'})
    assert replaced.status_code == 200
    # Endpoints: create through POST and PUT.
    peer = {
        "id": "peer",
        "address": "https://peer.example.org/fhir",
        "fhir_versions": ["1.0.2"],
        "configuration_urls": ["https://dev.example.org"],
    }
    assert (await h.http.post(f"{B}/good-health/endpoints", json=peer)).status_code == 201
    assert (await h.http.post(f"{B}/good-health/endpoints", json=peer)).status_code == 409
    assert (
        await h.http.put(f"{B}/good-health/endpoints/peer2", json={**peer, "id": "peer2"})
    ).status_code == 201
    assert (await h.http.put(f"{B}/good-health/endpoints/peer3", json=peer)).status_code == 422
    assert (
        await h.http.delete(f"{B}/good-health/endpoints/peer2", headers={"If-Match": '"1"'})
    ).status_code == 204


async def test_concurrent_change_after_retries() -> None:
    class AlwaysConflicting(InMemoryBrandStore):
        armed = False

        async def commit(
            self, changes: Sequence[BrandChange], *, expected_revision: int, now: datetime
        ) -> int:
            if self.armed:
                raise BrandStoreConflict
            return await super().commit(changes, expected_revision=expected_revision, now=now)

    store = AlwaysConflicting()
    harness = Harness(await BrandWorld(store=store).seeded())
    store.armed = True
    async with harness.http as http:
        response = await http.post("/admin/brand-bundles", json={"id": "x", "name": "X"})
    assert response.status_code == 409
    assert response.json()["type"].endswith("concurrent-change")
