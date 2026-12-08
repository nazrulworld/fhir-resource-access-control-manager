"""FHIR rendering of Brand Bundles (feature 008 T013, T036; research R2, R3)."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, datetime
from typing import TYPE_CHECKING, cast

import pytest

from fracm.brands import (
    Absent,
    Address,
    BrandCategory,
    BrandStatus,
    DataAbsentReason,
    EndpointStatus,
    Identifier,
    Logo,
    Portal,
    render_bundle,
    serialise,
)
from fracm.brands.render import format_instant
from tests.support.brands import (
    BASE,
    FHIR_R5,
    FIXTURES,
    SERVED,
    WHEN,
    BrandWorld,
    a_brand,
    a_bundle,
    a_link,
    an_endpoint,
    brand_data,
)

if TYPE_CHECKING:
    from pydantic import JsonValue

    from fracm.brands import BrandData

pytestmark = pytest.mark.anyio

# contracts/http-behaviour.md §1, verbatim.
EXPECTED = (FIXTURES / "good-health.json").read_text(encoding="utf-8")


def render(data: BrandData, bundle_id: str = "good-health") -> dict[str, JsonValue]:
    return render_bundle(data, bundle_id, served=SERVED, base_url=BASE)


def resources(bundle: dict[str, JsonValue]) -> list[dict[str, JsonValue]]:
    entries = cast("list[dict[str, JsonValue]]", bundle["entry"])
    return [cast("dict[str, JsonValue]", e["resource"]) for e in entries]


@pytest.mark.smart("SMART-BRANDS-01")
@pytest.mark.smart("SMART-BRANDS-02")
async def test_contract_example_byte_for_byte() -> None:
    world = await BrandWorld().seeded()
    body = world.publisher.snapshot.bundles["good-health"].body
    assert body == serialise(json.loads(EXPECTED))
    assert list(json.loads(EXPECTED)) == list(json.loads(body))


def test_instants() -> None:
    assert format_instant(WHEN) == "2026-12-04T10:00:00Z"
    assert format_instant(datetime(2026, 1, 2, 3, 4, 5, 120000, tzinfo=UTC)) == (
        "2026-01-02T03:04:05.12Z"
    )


def test_entries_sorted_and_full_urls_use_resource_base() -> None:
    data = brand_data(
        a_bundle(resource_base="https://ehr.example.com"),
        a_brand("zz", portals=(Portal(("b",)),)),
        a_brand("aa", portals=(Portal(("a",)),), identifiers=()),
        an_endpoint("b"),
        an_endpoint("a", served_base_url=FHIR_R5),
    )
    bundle = render(data)
    entries = cast("list[dict[str, JsonValue]]", bundle["entry"])
    assert [e["fullUrl"] for e in entries] == [
        "https://ehr.example.com/Organization/aa",
        "https://ehr.example.com/Organization/zz",
        "https://ehr.example.com/Endpoint/a",
        "https://ehr.example.com/Endpoint/b",
    ]
    r5 = resources(bundle)[2]
    assert r5["extension"] == [
        {
            "url": "http://hl7.org/fhir/StructureDefinition/endpoint-fhir-version",
            "valueCode": "5.0.0",
        }
    ]
    assert r5["address"] == FHIR_R5


def test_data_absent_shapes() -> None:
    brand = a_brand(
        website=Absent(DataAbsentReason.ASKED_DECLINED),
        portals=(
            Portal(
                ("gh-r4",),
                name=Absent(DataAbsentReason.ASKED_UNKNOWN),
                url=Absent(DataAbsentReason.ASKED_DECLINED),
            ),
        ),
    )
    org = resources(render(brand_data(a_bundle(), brand, an_endpoint())))[0]
    absent = "http://hl7.org/fhir/StructureDefinition/data-absent-reason"
    assert org["telecom"] == [
        {"system": "url", "_value": {"extension": [{"url": absent, "valueCode": "asked-declined"}]}}
    ]
    portal = cast("list[dict[str, JsonValue]]", org["extension"])[0]["extension"]
    assert portal == [
        {
            "url": "portalName",
            "_valueString": {"extension": [{"url": absent, "valueCode": "asked-unknown"}]},
        },
        {
            "url": "portalUrl",
            "_valueUrl": {"extension": [{"url": absent, "valueCode": "asked-declined"}]},
        },
        {
            "url": "portalEndpoint",
            "valueReference": {"reference": "Endpoint/gh-r4", "display": "Good Health FHIR R4"},
        },
    ]


def test_every_brand_element() -> None:
    parent = a_brand("parent", identifiers=(Identifier("no-system"),), portals=())
    brand = a_brand(
        status=BrandStatus.INACTIVE,
        aliases=("Old Good Health",),
        categories=(BrandCategory.PROVIDER, BrandCategory.PHARMACY),
        logo=Logo("https://l.example.org/a.svg", "https://l.example.org/license"),
        related_bundles=("https://other.example.org/b.json",),
        part_of="parent",
        portals=(
            Portal(
                ("gh-r4",),
                name="Portal",
                description="Our *portal*",
                url="https://p.example.org",
                logo=Logo("https://p.example.org/logo.png", "https://p.example.org/license"),
            ),
        ),
        extra_endpoints=("peer", "gh-r4"),
    )
    peer = an_endpoint(
        "peer",
        served_base_url=None,
        address="https://peer.example.org/fhir",
        fhir_versions=("1.0.2", "3.0.2"),
        name=None,
        status=EndpointStatus.TEST,
    )
    data = brand_data(a_bundle(), parent, replace(brand, updated_at=None), an_endpoint(), peer)
    org, parent_org, _, peer_res = resources(render(data))
    assert org["active"] is False
    assert org["alias"] == ["Old Good Health"]
    assert "meta" not in org
    assert org["extension"] == [
        {
            "url": "http://hl7.org/fhir/StructureDefinition/organization-brand",
            "extension": [
                {"url": "brandLogo", "valueUrl": "https://l.example.org/a.svg"},
                {"url": "brandLogoLicense", "valueUrl": "https://l.example.org/license"},
                {"url": "brandBundle", "valueUrl": "https://other.example.org/b.json"},
            ],
        },
        {
            "url": "http://hl7.org/fhir/StructureDefinition/organization-portal",
            "extension": [
                {"url": "portalName", "valueString": "Portal"},
                {"url": "portalDescription", "valueMarkdown": "Our *portal*"},
                {"url": "portalUrl", "valueUrl": "https://p.example.org"},
                {"url": "portalLogo", "valueUrl": "https://p.example.org/logo.png"},
                {"url": "portalLogoLicense", "valueUrl": "https://p.example.org/license"},
                {
                    "url": "portalEndpoint",
                    "valueReference": {"reference": "Endpoint/gh-r4", "display": "Portal"},
                },
            ],
        },
    ]
    assert [c["coding"] for c in cast("list[dict[str, JsonValue]]", org["type"])] == [
        [
            {
                "system": "http://terminology.hl7.org/CodeSystem/organization-type",
                "code": "prov",
                "display": "Healthcare Provider",
            }
        ],
        [
            {
                "system": "http://terminology.hl7.org/CodeSystem/organization-type",
                "code": "pharmacy",
                "display": "Pharmacy",
            }
        ],
    ]
    assert org["partOf"] == {"reference": "Organization/parent", "display": "Good Health"}
    assert org["endpoint"] == [
        {"reference": "Endpoint/gh-r4", "display": "Portal"},
        {"reference": "Endpoint/peer", "display": "Good Health"},
    ]
    assert parent_org["identifier"] == [{"value": "no-system"}]
    assert "extension" not in parent_org
    assert "endpoint" not in parent_org
    assert peer_res["status"] == "test"
    assert "name" not in peer_res
    assert peer_res["address"] == "https://peer.example.org/fhir"
    assert [e["valueCode"] for e in cast("list[dict[str, JsonValue]]", peer_res["extension"])] == [
        "1.0.2",
        "3.0.2",
    ]


def test_minimal_brand_and_unknown_references_render() -> None:
    brand = a_brand(identifiers=(), portals=(), part_of="gone", extra_endpoints=("gone",))
    org = resources(render(brand_data(a_bundle(changed_at=None), brand)))[0]
    assert list(org) == ["resourceType", "id", "active", "name", "telecom", "endpoint"]
    assert org["endpoint"] == [{"reference": "Endpoint/gone", "display": "Good Health"}]
    bundle = render(brand_data(a_bundle(changed_at=None)))
    assert bundle["timestamp"] == "1970-01-01T00:00:00Z"
    assert bundle["entry"] == []


def test_served_endpoint_missing_from_settings_renders_without_version() -> None:
    endpoint = an_endpoint(served_base_url="https://unknown.example.org/fhir")
    res = resources(render(brand_data(a_bundle(), a_brand(), endpoint, a_link())))[1]
    assert "extension" not in res
    assert res["address"] == "https://unknown.example.org/fhir"


def test_address_lines_and_display_free_references() -> None:
    brand = a_brand(
        name="",
        portals=(Portal(("gh-r4",)),),
        addresses=(Address(("1 Main St", "Floor 2"), "Aarhus", "Midt", "8000", "DK"),),
    )
    org = resources(render(brand_data(a_bundle(), brand, an_endpoint(name=None))))[0]
    assert org["address"] == [
        {
            "line": ["1 Main St", "Floor 2"],
            "city": "Aarhus",
            "state": "Midt",
            "postalCode": "8000",
            "country": "DK",
        }
    ]
    assert org["endpoint"] == [{"reference": "Endpoint/gh-r4"}]
