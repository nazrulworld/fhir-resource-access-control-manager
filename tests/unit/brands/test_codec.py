"""Admin and seed JSON codec (feature 008 T007; contracts/admin-api.md "Representations")."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from hypothesis import given
from hypothesis import strategies as st

from fracm.brands import (
    Absent,
    Address,
    Brand,
    BrandCategory,
    BrandDataError,
    BrandStatus,
    DataAbsentReason,
    EndpointStatus,
    Identifier,
    Logo,
    Portal,
    brand_from_json,
    bundle_from_json,
    endpoint_from_json,
    link_from_json,
    seed_from_json,
    to_json,
)
from fracm.brands.codec import EPOCH, json_pointer
from tests.support.brands import FHIR_R4, a_bundle, a_link, an_endpoint, good_health_seed

if TYPE_CHECKING:
    from pydantic import JsonValue


def _codes(exc: pytest.ExceptionInfo[BrandDataError]) -> list[tuple[str, str]]:
    return [(i.code, i.path) for i in exc.value.issues]


def test_json_pointer_escapes() -> None:
    assert json_pointer("links", "https://a/b", 0) == "/links/https:~1~1a~1b/0"
    assert json_pointer("a~b") == "/a~0b"


def test_brand_round_trip_with_every_field() -> None:
    brand = Brand(
        bundle_id="b",
        id="gh",
        name="Good Health",
        website=Absent(DataAbsentReason.ASKED_UNKNOWN),
        status=BrandStatus.INACTIVE,
        aliases=("Old",),
        identifiers=(Identifier("v", "urn:x"), Identifier("w")),
        addresses=(Address(("1 Main St",), "Aarhus", "Midt", "8000", "DK"),),
        categories=(BrandCategory.PROVIDER, BrandCategory.PHARMACY),
        logo=Logo("https://l.example.org/a.svg", "https://l.example.org/license"),
        related_bundles=("https://other.example.org/b.json",),
        part_of="parent",
        portals=(
            Portal(
                ("e1",),
                name=Absent(DataAbsentReason.ASKED_DECLINED),
                description="**hi**",
                url="https://p.example.org",
                logo=Logo("data:image/png;base64,AA=="),
            ),
        ),
        extra_endpoints=("e2",),
    )
    assert brand_from_json(to_json(brand), "b") == brand


def test_other_round_trips_and_defaults() -> None:
    assert bundle_from_json(to_json(a_bundle(changed_at=None))) == a_bundle(changed_at=None)
    endpoint = an_endpoint(status=EndpointStatus.OFF)
    assert endpoint_from_json(to_json(endpoint), "good-health") == endpoint
    assert link_from_json(to_json(a_link())) == a_link()
    assert link_from_json(to_json(a_link(identifier=None))) == a_link(identifier=None)
    minimal = brand_from_json({"id": "x", "name": "X", "website": "https://x.org"}, "b")
    assert minimal == Brand("b", "x", "X", "https://x.org")


def test_served_and_link_base_urls_are_normalised() -> None:
    endpoint = endpoint_from_json(
        {
            "id": "e",
            "served_base_url": "HTTPS://EHR.example.org/fhir/r4/",
            "configuration_urls": [],
        },
        "b",
    )
    assert endpoint.served_base_url == FHIR_R4
    link = link_from_json({"fhir_base_url": FHIR_R4 + "/", "bundle_id": "b"})
    assert link.fhir_base_url == FHIR_R4


def test_shape_errors_are_all_reported_with_pointers() -> None:
    with pytest.raises(BrandDataError) as exc:
        brand_from_json(
            {
                "id": 5,
                "name": "x" * 501,
                "website": None,
                "status": "gone",
                "aliases": "x",
                "identifiers": [{"system": "s"}],
                "addresses": [{"use": "home"}],
                "categories": ["clinical", "prov", "prov"],
                "logo": {"license_url": "https://l"},
                "portals": [
                    {"name": {"absent": "masked"}, "url": {"absent": "asked-unknown", "x": 1}}
                ],
                "extra_endpoints": [""],
                "colour": "red",
            },
            "b",
        )
    codes = _codes(exc)
    assert ("json-invalid", "/colour") in codes
    assert ("json-invalid", "/id") in codes
    assert ("json-invalid", "/name") in codes
    assert ("website-missing", "/website") in codes
    assert ("json-invalid", "/status") in codes
    assert ("json-invalid", "/aliases") in codes
    assert ("json-invalid", "/identifiers/0/value") in codes
    assert ("json-invalid", "/addresses/0/use") in codes
    assert ("category-unknown", "/categories/0") in codes
    assert ("json-invalid", "/categories/2") in codes
    assert ("json-invalid", "/logo/url") in codes
    assert ("json-invalid", "/portals/0/endpoints") in codes
    assert ("absent-reason-invalid", "/portals/0/name") in codes
    assert ("absent-reason-invalid", "/portals/0/url") in codes
    assert ("json-invalid", "/extra_endpoints/0") in codes


def test_absent_is_only_allowed_where_the_ig_allows_it() -> None:
    with pytest.raises(BrandDataError) as exc:
        brand_from_json(
            {"id": "x", "name": {"absent": "asked-unknown"}, "website": {"absent": "unknown"}},
            "b",
        )
    assert sorted(_codes(exc)) == [
        ("absent-reason-invalid", "/name"),
        ("absent-reason-invalid", "/website"),
    ]


def test_wrong_types_everywhere() -> None:
    with pytest.raises(BrandDataError) as exc:
        brand_from_json([], "b")
    assert ("json-invalid", "/") in _codes(exc)
    with pytest.raises(BrandDataError) as exc:
        brand_from_json({"id": "x", "name": "X", "website": 3}, "b")
    assert _codes(exc) == [("json-invalid", "/website")]
    with pytest.raises(BrandDataError) as exc:
        endpoint_from_json({"id": "e", "configuration_urls": [1], "fhir_versions": None}, "b")
    assert _codes(exc) == [("json-invalid", "/configuration_urls/0")]
    with pytest.raises(BrandDataError) as exc:
        bundle_from_json({"id": "b", "name": ""})
    assert _codes(exc) == [("json-invalid", "/name")]
    with pytest.raises(BrandDataError) as exc:
        link_from_json({"bundle_id": "b", "identifier": "x"})
    assert ("json-invalid", "/identifier") in _codes(exc)


def test_seed_decodes_every_entity_with_id_paths() -> None:
    seed = seed_from_json(good_health_seed())
    assert [b.id for b in seed.bundles] == ["good-health"]
    assert [b.id for b in seed.brands] == ["gh"]
    assert [e.id for e in seed.endpoints] == ["gh-r4"]
    assert [x.fhir_base_url for x in seed.links] == [FHIR_R4]
    data = seed.as_data()
    assert data.revision == 0
    assert data.bundles[0].changed_at == EPOCH


def test_seed_errors_use_ids_or_indexes() -> None:
    raw: dict[str, JsonValue] = {
        "bundles": [
            {
                "id": "b",
                "name": "B",
                "brands": [{"id": "x", "name": "X", "website": "https://x", "bad": 1}, 7],
                "endpoints": [{"configuration_urls": []}],
            },
            {"name": "no id", "brands": "nope"},
        ],
        "links": [{"fhir_base_url": FHIR_R4}, 3],
        "extra": True,
    }
    with pytest.raises(BrandDataError) as exc:
        seed_from_json(raw)
    codes = _codes(exc)
    assert ("json-invalid", "/extra") in codes
    assert ("json-invalid", "/bundles/b/brands/x/bad") in codes
    assert ("json-invalid", "/bundles/b/brands/1") in codes
    assert ("json-invalid", "/bundles/b/endpoints/0/id") in codes
    assert ("json-invalid", "/bundles/1/id") in codes
    assert ("json-invalid", "/bundles/1/brands") in codes
    assert ("json-invalid", "/links/https:~1~1ehr.example.org~1fhir~1r4/bundle_id") in codes
    assert ("json-invalid", "/links/1") in codes
    with pytest.raises(BrandDataError):
        seed_from_json({"bundles": {}})


_text = st.text(st.characters(min_codepoint=32, max_codepoint=126), min_size=1, max_size=12)
_url = _text.map(lambda s: "https://" + s)
_absent = st.sampled_from(list(DataAbsentReason)).map(Absent)


@given(
    name=_text,
    website=st.one_of(_url, _absent),
    aliases=st.lists(_text, unique=True, max_size=3),
    identifiers=st.lists(
        st.builds(Identifier, _text, st.one_of(st.none(), _text)), unique=True, max_size=3
    ),
    categories=st.lists(st.sampled_from(list(BrandCategory)), unique=True),
    portals=st.lists(
        st.builds(
            Portal,
            st.lists(_text, unique=True, min_size=1, max_size=3).map(tuple),
            st.one_of(st.none(), _text, _absent),
            st.one_of(st.none(), _text),
            st.one_of(st.none(), _url, _absent),
            st.one_of(st.none(), st.builds(Logo, _url, st.one_of(st.none(), _url))),
        ),
        max_size=2,
    ),
    status=st.sampled_from(list(BrandStatus)),
)
def test_brand_round_trip_property(
    name: str,
    website: str | Absent,
    aliases: list[str],
    identifiers: list[Identifier],
    categories: list[BrandCategory],
    portals: list[Portal],
    status: BrandStatus,
) -> None:
    brand = Brand(
        "b",
        "x",
        name,
        website,
        status=status,
        aliases=tuple(aliases),
        identifiers=tuple(identifiers),
        categories=tuple(categories),
        portals=tuple(portals),
    )
    assert brand_from_json(to_json(brand), "b") == brand
