"""Brand Bundle profile conformance and the IG example-2 golden test (feature 008 T014, T034).

Every rendered bundle is parsed with ``fhir.resources.R4B`` and checked against the profile
invariants of User Access Brand, User Access Endpoint and User Access Brands Bundle.
"""

from __future__ import annotations

import importlib.util
import json
from typing import TYPE_CHECKING, cast

import pytest

from fracm.brands import (
    BrandCategory,
    ServedEndpoint,
    published_view,
    render_bundle,
    seed_from_json,
    validate,
)
from fracm.brands.model import Severity
from fracm.fhir import FhirVersion
from tests.support.brands import (
    ACTIVE,
    BASE,
    FIXTURES,
    BrandWorld,
    deep,
    example2_seed,
    good_health_seed,
)

if TYPE_CHECKING:
    from pydantic import JsonValue

pytestmark = pytest.mark.skipif(
    importlib.util.find_spec("fhir.resources") is None,
    reason="fhir.resources is not installed; profile checks skipped",
)

EXAMPLE2_R4 = "https://ehr.example.com/ProdFHIR/api/FHIR/R4"
SD = "http://hl7.org/fhir/StructureDefinition/"
Json = dict[str, "JsonValue"]


def rendered(seed: JsonValue, served: tuple[ServedEndpoint, ...]) -> Json:
    data = seed_from_json(seed).as_data()
    errors = [
        i
        for i in validate(data, served=served, published_statuses=ACTIVE, base_url=BASE)
        if i.severity is Severity.ERROR
    ]
    assert errors == []
    view = published_view(data, ACTIVE)
    return render_bundle(view, view.bundles[0].id, served=served, base_url=BASE)


def example2() -> Json:
    return rendered(example2_seed(), (ServedEndpoint(EXAMPLE2_R4, FhirVersion.R4),))


def absent_variant() -> Json:
    seed = deep(good_health_seed())
    brand: Json = seed["bundles"][0]["brands"][0]
    brand["website"] = {"absent": "asked-declined"}
    portal = cast("list[Json]", brand["portals"])[0]
    portal["name"] = {"absent": "asked-unknown"}
    portal["url"] = {"absent": "asked-declined"}
    return rendered(seed, (ServedEndpoint("https://ehr.example.org/fhir/r4", FhirVersion.R4),))


async def good_health() -> Json:
    world = await BrandWorld().seeded()
    return cast("Json", json.loads(world.publisher.snapshot.bundles["good-health"].body))


def _resources(bundle: Json, kind: str) -> list[Json]:
    entries = cast("list[Json]", bundle["entry"])
    return [
        cast("Json", e["resource"])
        for e in entries
        if cast("Json", e["resource"])["resourceType"] == kind
    ]


def _ext(resource: Json, url: str) -> list[Json]:
    return [e for e in cast("list[Json]", resource.get("extension", [])) if e["url"] == url]


def check_profiles(bundle: Json, *, stored: bool = False) -> None:
    """Parse with fhir.resources.R4B and check the profile invariants by hand.

    ``stored`` bundles come from the store, so every entry's change time is known.
    """
    from fhir.resources.R4B.bundle import Bundle  # noqa: PLC0415

    Bundle.model_validate(bundle)
    # SMART-BRANDS-01, 02
    assert bundle["type"] == "collection"
    assert bundle["timestamp"] == cast("Json", bundle["meta"])["lastUpdated"]
    entries = cast("list[Json]", bundle["entry"])
    full_urls = [cast("str", e["fullUrl"]) for e in entries]
    # SMART-BRANDS-18: bdl-7 and bdl-8
    assert len(full_urls) == len(set(full_urls))
    assert not any("/_history/" in u for u in full_urls)
    # SMART-BRANDS-21
    for entry in entries if stored else ():
        assert "lastUpdated" in cast("Json", cast("Json", entry["resource"])["meta"])
    endpoint_ids = {cast("str", e["id"]) for e in _resources(bundle, "Endpoint")}
    referenced: set[str] = set()
    for org in _resources(bundle, "Organization"):
        # SMART-BRANDS-19 and org-1
        assert isinstance(org["name"], str)
        telecom = cast("list[Json]", org["telecom"])
        assert [t["system"] for t in telecom] == ["url"]
        # SMART-BRANDS-16: org-2 and org-3 (no home use)
        assert all("use" not in t for t in telecom)
        assert all("use" not in a for a in cast("list[Json]", org.get("address", [])))
        # SMART-BRANDS-20
        codes = {c.value for c in BrandCategory}
        for category in cast("list[Json]", org.get("type", [])):
            for coding in cast("list[Json]", category["coding"]):
                assert coding["system"] == "http://terminology.hl7.org/CodeSystem/organization-type"
                assert coding["code"] in codes
        # SMART-BRANDS-15: uab-1
        org_refs = {
            cast("str", r["reference"]) for r in cast("list[Json]", org.get("endpoint", []))
        }
        for portal in _ext(org, SD + "organization-portal"):
            for part in cast("list[Json]", portal["extension"]):
                if part["url"] == "portalEndpoint":
                    assert cast("Json", part["valueReference"])["reference"] in org_refs
        referenced |= {r.removeprefix("Endpoint/") for r in org_refs}
    # SMART-BRANDS-03
    assert endpoint_ids <= referenced
    # SMART-BRANDS-17
    for endpoint in _resources(bundle, "Endpoint"):
        assert endpoint["address"]
        assert endpoint["status"]
        assert cast("Json", endpoint["connectionType"])["code"] == "hl7-fhir-rest"
        payload = cast("list[Json]", endpoint["payloadType"])
        assert cast("list[Json]", payload[0]["coding"])[0]["code"] == "none"
        assert _ext(endpoint, SD + "endpoint-fhir-version")
        contacts = cast("list[Json]", endpoint["contact"])
        assert contacts
        assert all(c["system"] == "url" for c in contacts)


@pytest.mark.smart("SMART-BRANDS-01")
@pytest.mark.smart("SMART-BRANDS-02")
@pytest.mark.smart("SMART-BRANDS-15")
@pytest.mark.smart("SMART-BRANDS-16")
@pytest.mark.smart("SMART-BRANDS-17")
@pytest.mark.smart("SMART-BRANDS-18")
@pytest.mark.smart("SMART-BRANDS-19")
@pytest.mark.smart("SMART-BRANDS-20")
@pytest.mark.smart("SMART-BRANDS-21")
@pytest.mark.anyio
async def test_profile_good_health() -> None:
    check_profiles(await good_health(), stored=True)


@pytest.mark.smart("SMART-BRANDS-15")
@pytest.mark.smart("SMART-BRANDS-17")
@pytest.mark.smart("SMART-BRANDS-18")
def test_profile_example2() -> None:
    check_profiles(example2())


@pytest.mark.smart("SMART-BRANDS-08")
@pytest.mark.smart("SMART-BRANDS-19")
def test_profile_data_absent_variant() -> None:
    check_profiles(absent_variant())


def _normalise(value: JsonValue) -> JsonValue:
    """Drop reference displays and ``meta``; sort every array canonically."""
    if isinstance(value, dict):
        return {
            k: _normalise(v)
            for k, v in value.items()
            if k != "meta" and not (k == "display" and "reference" in value)
        }
    if isinstance(value, list):
        items = [_normalise(v) for v in value]
        return sorted(items, key=lambda v: json.dumps(v, sort_keys=True))
    return value


@pytest.mark.smart("SMART-BRANDS-13")
@pytest.mark.smart("SMART-BRANDS-22")
def test_example2_golden() -> None:
    """IG example 2 entered as fracm data renders to the IG's bundle.

    Normalisations, applied to both sides:

    - ``meta`` is dropped (the IG examples omit it; fracm always sets it, research R3);
    - reference ``display`` texts are dropped (fracm derives them, the IG wrote them by hand);
    - every array is sorted canonically: the IG gives no order for entries, extension parts or
      ``Organization.endpoint``, and fracm's order is fixed but different (brands then
      endpoints by id, portal order first);
    - ``timestamp`` is set to the fixture's value (fracm uses the store's change time).
    """
    fixture = cast("Json", json.loads((FIXTURES / "Bundle-example2.json").read_text()))
    ours = example2()
    ours["timestamp"] = fixture["timestamp"]
    assert _normalise(ours) == _normalise(fixture)
    orgs = {cast("str", o["id"]): o for o in _resources(ours, "Organization")}
    assert orgs["ehchospital"]["partOf"] == {
        "reference": "Organization/examplehealth",
        "display": "ExampleHealth",
    }
    versions = {
        cast("str", e["id"]): _ext(e, SD + "endpoint-fhir-version")[0]["valueCode"]
        for e in _resources(ours, "Endpoint")
    }
    assert versions == {"examplehealth-r2": "1.0.2", "examplehealth-r4": "4.0.1"}
