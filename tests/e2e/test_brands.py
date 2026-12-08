"""End to end: smart_server publishes Brand Bundles and links discovery (feature 008).

T022, T028, T030, T043, T044 and the startup behaviour of T021.
"""

from __future__ import annotations

import json
import logging
from contextlib import asynccontextmanager
from dataclasses import replace
from typing import TYPE_CHECKING, Any

import httpx
import pytest
from asgi_lifespan import LifespanManager
from fastapi import FastAPI

from fracm.admin import admin_router
from fracm.brands import InMemoryBrandStore, PutBrand
from fracm.config import ConfigurationError, FhirEndpointSettings
from fracm.fhir import FhirVersion
from fracm.server import smart_server
from fracm.storage import InMemorySessionProvider
from fracm.storage.ports import SystemClock
from tests.support.app import ADMIN, static_authorizer
from tests.support.authz import KEYS, FakeAuthenticator, FakeDirectory
from tests.support.brands import (
    FHIR_R4,
    FHIR_R5,
    GH_URL,
    FrozenClock,
    brand_settings,
    deep,
    good_health_seed,
    reset_brand_tables,
)
from tests.unit.brands.test_render import EXPECTED

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator

    from fracm.brands import BrandStore
    from fracm.config import AuthorizationServerSettings
    from fracm.server import SmartServer
    from tests.support.postgres import EnginePool, PostgresServer

pytestmark = pytest.mark.anyio
EHR = "https://ehr.example.org"
R4_DISCOVERY = "/fhir/r4/.well-known/smart-configuration"
R5_DISCOVERY = "/fhir/r5/.well-known/smart-configuration"


def build(
    settings: AuthorizationServerSettings,
    store: BrandStore | None,
    clock: FrozenClock | None = None,
) -> tuple[SmartServer, FastAPI]:
    server = smart_server(
        settings=settings,
        sessions=InMemorySessionProvider(),
        keys=KEYS,
        authenticator=FakeAuthenticator(SystemClock()),  # type: ignore[arg-type]
        directory=FakeDirectory(),
        brand_store=store,
        clock=clock or FrozenClock(),
    )
    app = FastAPI(lifespan=server.lifespan)
    for router in server.routers:
        app.include_router(router)
    if server.brands is not None:
        app.include_router(
            admin_router(server.clients, None, authorize=static_authorizer, brands=server.brands),
            prefix="/admin",
        )
    return server, app


@asynccontextmanager
async def running(
    settings: AuthorizationServerSettings, store: BrandStore, clock: FrozenClock | None = None
) -> AsyncGenerator[tuple[SmartServer, httpx.AsyncClient]]:
    server, app = build(settings, store, clock)
    async with (
        LifespanManager(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url=EHR) as http,
    ):
        yield server, http


@pytest.mark.smart("SMART-BRANDS-06")
async def test_publish_one_brand() -> None:
    """A seeded brand is public; the Endpoint's address and version come from settings."""
    async with running(brand_settings(), InMemoryBrandStore()) as (_, http):
        response = await http.get("/brands/good-health.json")
    assert response.status_code == 200
    assert response.json() == json.loads(EXPECTED)
    endpoint = response.json()["entry"][1]["resource"]
    assert endpoint["address"] == FHIR_R4
    assert endpoint["extension"][0]["valueCode"] == "4.0.1"


def test_brands_need_a_store() -> None:
    with pytest.raises(ConfigurationError, match="brand_store"):
        build(brand_settings(), None)


async def test_invalid_store_at_startup() -> None:
    """Invalid stored data: sign-in keeps working, bundles answer 503, discovery omits fields."""
    store = InMemoryBrandStore()
    settings = brand_settings()
    server, _ = build(settings, store)
    assert server.brands is not None
    await server.brands.seed_if_empty(settings.brands.seed)
    data = await store.load()
    broken = replace(data.brands[0], name="")
    await store.commit(
        [PutBrand(broken, broken.version)], expected_revision=data.revision, now=FrozenClock().now()
    )
    async with running(settings, store) as (_, http):
        bundle = await http.get("/brands/good-health.json")
        discovery = await http.get(R4_DISCOVERY)
        jwks = await http.get("/jwks")
    assert bundle.status_code == 503
    assert discovery.status_code == 200
    assert "user_access_brand_bundle" not in discovery.json()
    assert jwks.status_code == 200


@pytest.mark.smart("SMART-BRANDS-11")
@pytest.mark.smart("SMART-BRANDS-12")
async def test_discovery_matches_bundle() -> None:
    async with running(brand_settings(), InMemoryBrandStore()) as (_, http):
        discovery = (await http.get(R4_DISCOVERY)).json()
        bundle = (await http.get(discovery["user_access_brand_bundle"].removeprefix(EHR))).json()
    assert discovery["user_access_brand_bundle"] == GH_URL
    wanted = discovery["user_access_brand_identifier"]
    matches = [
        e["resource"]
        for e in bundle["entry"]
        if e["resource"]["resourceType"] == "Organization"
        and wanted in e["resource"].get("identifier", [])
    ]
    assert len(matches) == 1


def _two_brand_seed() -> dict[str, Any]:
    seed: dict[str, Any] = deep(good_health_seed())
    bundle = seed["bundles"][0]
    second = deep(bundle["brands"][0])
    assert isinstance(second, dict)
    second["id"] = "gh2"
    second["identifiers"] = [{"system": "urn:ietf:rfc:3986", "value": "https://gh2.example.org"}]
    bundle["brands"].append(second)
    return seed


@pytest.mark.smart("SMART-BRANDS-09")
@pytest.mark.smart("SMART-BRANDS-11")
def test_inconsistent_seed_refused() -> None:
    seed = _two_brand_seed()
    seed["links"][0]["identifier"] = None
    seed["links"].append(
        {
            "fhir_base_url": FHIR_R5,
            "bundle_id": "good-health",
            "identifier": {"system": "urn:ietf:rfc:3986", "value": "https://nobody.example.org"},
        }
    )
    with pytest.raises(ConfigurationError) as exc:
        brand_settings(seed=seed)
    text = "\n".join(exc.value.problems)
    assert "link-identifier-required" in text
    assert "link-identifier-unmatched" in text


@pytest.mark.smart("SMART-BRANDS-13")
async def test_two_providers_two_bundles() -> None:
    seed = deep(good_health_seed())
    other = {
        "id": "other-health",
        "name": "Other Health",
        "brands": [
            {
                "id": "oh",
                "name": "Other Health",
                "identifiers": [
                    {"system": "urn:ietf:rfc:3986", "value": "https://other.example.org"}
                ],
                "website": "https://other.example.org",
                "portals": [{"name": "Other portal", "endpoints": ["oh-r5"]}],
            }
        ],
        "endpoints": [
            {
                "id": "oh-r5",
                "served_base_url": FHIR_R5,
                "configuration_urls": ["https://dev.other.example.org"],
            }
        ],
    }
    seed["bundles"].append(other)
    seed["links"].append({"fhir_base_url": FHIR_R5, "bundle_id": "other-health"})
    async with running(brand_settings(seed=seed), InMemoryBrandStore()) as (_, http):
        r4 = (await http.get(R4_DISCOVERY)).json()
        r5 = (await http.get(R5_DISCOVERY)).json()
        gh = (await http.get("/brands/good-health.json")).json()
        oh = (await http.get("/brands/other-health.json")).json()
    assert r4["user_access_brand_bundle"] == GH_URL
    assert r5["user_access_brand_bundle"] == f"{EHR}/brands/other-health.json"
    assert "user_access_brand_identifier" not in r5
    assert [e["resource"]["id"] for e in gh["entry"]] == ["gh", "gh-r4"]
    assert [e["resource"]["id"] for e in oh["entry"]] == ["oh", "oh-r5"]
    r5_endpoint = oh["entry"][1]["resource"]
    assert r5_endpoint["extension"][0]["valueCode"] == "5.0.0"


async def test_external_bundle_unchanged() -> None:
    """An endpoint with a static external bundle advertises it unchanged (FR-026)."""
    settings = brand_settings(
        seed={},
        endpoints=[
            FhirEndpointSettings(
                base_url=FHIR_R4,
                user_access_brand_bundle="https://elsewhere.example.org/brands.json",
                user_access_brand_identifier={
                    "system": "urn:ietf:rfc:3986",
                    "value": "https://x.org",
                },
            ),
            FhirEndpointSettings(base_url=FHIR_R5, fhir_version=FhirVersion.R5),
        ],
    )
    async with running(settings, InMemoryBrandStore()) as (_, http):
        doc = (await http.get(R4_DISCOVERY)).json()
        bundle = await http.get("/brands/good-health.json")
    assert doc["user_access_brand_bundle"] == "https://elsewhere.example.org/brands.json"
    assert doc["user_access_brand_identifier"] == {
        "system": "urn:ietf:rfc:3986",
        "value": "https://x.org",
    }
    assert bundle.status_code == 404


@pytest.mark.smart("SMART-BRANDS-06")
async def test_admin_flow(caplog: pytest.LogCaptureFixture) -> None:
    """Quickstart Scenario 5: admin changes are published at once; the seed is applied once."""
    store = InMemoryBrandStore()
    clock = FrozenClock()
    async with running(brand_settings(), store, clock) as (_, http):
        before = await http.get("/brands/good-health.json")
        clock.advance(60)
        clinic = {
            "id": "clinic",
            "name": "Good Health Clinic",
            "website": "https://clinic.example.org",
            "part_of": "gh",
        }
        created = await http.post(
            "/admin/brand-bundles/good-health/brands", json=clinic, headers=ADMIN
        )
        assert created.status_code == 201, created.text
        after = await http.get("/brands/good-health.json")
        stale = await http.put(
            "/admin/brand-bundles/good-health/brands/clinic",
            json={**clinic, "name": "X"},
            headers={**ADMIN, "If-Match": '"7"'},
        )
        unauthenticated = await http.get("/admin/brand-bundles")
    assert after.headers["etag"] != before.headers["etag"]
    assert after.json()["timestamp"] == "2026-12-04T10:01:00Z"
    assert "Good Health Clinic" in after.text
    assert stale.status_code == 412
    assert unauthenticated.status_code == 401
    # A restart with a differing seed logs the warning and keeps the store.
    changed = deep(good_health_seed())
    changed["bundles"][0]["brands"][0]["name"] = "Seeded Again"
    with caplog.at_level(logging.WARNING, "fracm.brands"):
        async with running(brand_settings(seed=changed), store, clock) as (_, http):
            again = await http.get("/brands/good-health.json")
    assert "brand seed ignored: store already holds brand data" in caplog.text
    assert "Good Health Clinic" in again.text
    assert "Seeded Again" not in again.text


@pytest.mark.postgres
@pytest.mark.smart("SMART-BRANDS-05")
async def test_stable_across_restart(
    postgres_server: PostgresServer, engine_pool: EnginePool
) -> None:
    """Two servers on one database serve identical bytes, ETag and timestamp (FR-006, SC-005)."""
    from fracm.db import SqlBrandStore  # noqa: PLC0415

    engine = await engine_pool.get(postgres_server.url())
    await reset_brand_tables(engine)
    seed = deep(good_health_seed())
    other = {
        "id": "other",
        "name": "Other",
        "brands": [
            {
                "id": "o",
                "name": "Other",
                "identifiers": [{"system": "urn:ietf:rfc:3986", "value": "https://o.example.org"}],
                "website": "https://o.example.org",
                "portals": [{"endpoints": ["o-r5"]}],
            }
        ],
        "endpoints": [
            {
                "id": "o-r5",
                "served_base_url": FHIR_R5,
                "configuration_urls": ["https://o.example.org/dev"],
            }
        ],
    }
    seed["bundles"].append(other)
    seed["links"].append({"fhir_base_url": FHIR_R5, "bundle_id": "other"})
    settings = brand_settings(seed=seed)
    clock = FrozenClock()
    try:
        async with running(settings, SqlBrandStore(engine), clock) as (_, http):
            first = await http.get("/brands/good-health.json")
            first_other = await http.get("/brands/other.json")
        async with running(settings, SqlBrandStore(engine), clock) as (server, http):
            second = await http.get("/brands/good-health.json")
            assert server.brands is not None
            brand = await server.brands.get_brand("good-health", "gh")
            clock.advance(30)
            await server.brands.put_brand(replace(brand, name="Renamed"), expected_version=1)
            updated = await http.get("/brands/good-health.json")
            other_after = await http.get("/brands/other.json")
            clock.advance(30)
            await server.brands.put_brand(
                replace(brand, id="extra", identifiers=(), portals=(), part_of="gh"),
                expected_version=None,
            )
            await server.brands.delete_brand("good-health", "extra", expected_version=1)
            deleted = await http.get("/brands/good-health.json")
    finally:
        await reset_brand_tables(engine)
    assert second.content == first.content
    assert second.headers["etag"] == first.headers["etag"]
    assert updated.headers["etag"] != first.headers["etag"]
    assert updated.json()["timestamp"] == "2026-12-04T10:00:30Z"
    assert other_after.headers["etag"] == first_other.headers["etag"]
    assert deleted.json()["timestamp"] == "2026-12-04T10:01:00Z"
