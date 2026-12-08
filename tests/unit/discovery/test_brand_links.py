"""Discovery brand fields from the brand publisher (feature 008 T024, T027; FR-022 to FR-026)."""

from __future__ import annotations

from dataclasses import replace

import httpx
import pytest
from fastapi import FastAPI

from fracm.brands import Identifier
from fracm.config import FhirEndpointSettings
from fracm.discovery import build_smart_configuration, discovery_router
from fracm.discovery import document as document_module
from tests.support.brands import FHIR_R4, FHIR_R5, GH_ID, GH_URL, BrandWorld, brand_settings

pytestmark = pytest.mark.anyio
WELL_KNOWN = "/fhir/r4/.well-known/smart-configuration"


def test_brand_link_fills_both_fields() -> None:
    settings = brand_settings()
    doc = build_smart_configuration(settings, settings.endpoints[0], brand_link=(GH_URL, GH_ID))
    assert doc["user_access_brand_bundle"] == GH_URL
    assert doc["user_access_brand_identifier"] == {
        "system": "urn:ietf:rfc:3986",
        "value": "https://goodhealth.example.org",
    }
    no_system = build_smart_configuration(
        settings, settings.endpoints[0], brand_link=(GH_URL, Identifier("v"))
    )
    assert no_system["user_access_brand_identifier"] == {"value": "v"}
    no_identifier = build_smart_configuration(
        settings, settings.endpoints[0], brand_link=(GH_URL, None)
    )
    assert "user_access_brand_identifier" not in no_identifier


def test_static_fields_are_kept_without_a_link() -> None:
    """External bundles keep working unchanged (FR-026)."""
    settings = brand_settings(
        seed={},
        endpoints=[
            FhirEndpointSettings(
                base_url=FHIR_R4,
                user_access_brand_bundle="https://elsewhere.example.org/b.json",
                user_access_brand_identifier={"system": "urn:x", "value": "y"},
            )
        ],
    )
    doc = build_smart_configuration(settings, settings.endpoints[0])
    assert doc["user_access_brand_bundle"] == "https://elsewhere.example.org/b.json"
    assert doc["user_access_brand_identifier"] == {"system": "urn:x", "value": "y"}
    plain = build_smart_configuration(brand_settings(), brand_settings().endpoints[1])
    assert "user_access_brand_bundle" not in plain


@pytest.mark.smart("SMART-BRANDS-12")
@pytest.mark.smart("SMART-BRANDS-13")
async def test_router_follows_the_publisher_generation(monkeypatch: pytest.MonkeyPatch) -> None:
    world = await BrandWorld().seeded()
    builds: list[str] = []
    real = document_module.build_smart_configuration

    def spy(*args: object, **kwargs: object) -> object:
        builds.append("build")
        return real(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr("fracm.discovery.router.build_smart_configuration", spy)
    app = FastAPI()
    app.include_router(discovery_router(world.settings, brands=world.publisher))
    transport = httpx.ASGITransport(app)
    async with httpx.AsyncClient(transport=transport, base_url="https://ehr.example.org") as http:
        first = await http.get(WELL_KNOWN)
        again = await http.get(WELL_KNOWN)
        r5 = await http.get("/fhir/r5/.well-known/smart-configuration")
        builds_before = len(builds)
        brand = await world.service.get_brand("good-health", "gh")
        renamed = replace(
            brand, identifiers=(Identifier("https://better.example.org", "urn:ietf:rfc:3986"),)
        )
        link = await world.service.get_link(FHIR_R4)
        data = await world.store.load()
        from fracm.brands import PutBrand, PutLink  # noqa: PLC0415

        await world.store.commit(
            [
                PutBrand(renamed, brand.version),
                PutLink(replace(link, identifier=renamed.identifiers[0]), link.version),
            ],
            expected_revision=data.revision,
            now=world.clock.now(),
        )
        await world.publisher.refresh()
        changed = await http.get(WELL_KNOWN)
        cached = await http.get(WELL_KNOWN, headers={"If-None-Match": changed.headers["etag"]})
    assert first.json()["user_access_brand_bundle"] == GH_URL
    assert first.json()["user_access_brand_identifier"]["value"] == GH_ID.value
    assert again.headers["etag"] == first.headers["etag"]
    assert "user_access_brand_bundle" not in r5.json()
    assert changed.json()["user_access_brand_identifier"]["value"] == "https://better.example.org"
    assert changed.headers["etag"] != first.headers["etag"]
    assert cached.status_code == 304
    # Built once per endpoint per generation, never per request.
    assert len(builds) == builds_before + 1


async def test_no_publication_omits_linked_fields() -> None:
    world = BrandWorld()
    await world.service.seed_if_empty(world.settings.brands.seed)
    data = await world.store.load()
    from fracm.brands import PutBrand  # noqa: PLC0415

    broken = replace(data.brands[0], name="")
    await world.store.commit(
        [PutBrand(broken, broken.version)], expected_revision=data.revision, now=world.clock.now()
    )
    app = FastAPI()
    app.include_router(discovery_router(world.settings, brands=world.publisher))
    transport = httpx.ASGITransport(app)
    async with httpx.AsyncClient(transport=transport, base_url="https://ehr.example.org") as http:
        doc = (await http.get(WELL_KNOWN)).json()
    assert "user_access_brand_bundle" not in doc
    assert "user_access_brand_identifier" not in doc
    assert FHIR_R5
