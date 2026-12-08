"""Brand rules: one negative test per rule code (feature 008 T012, T017, T023, T033).

Rule codes are those of data-model.md §3. ``category-unknown`` and ``absent-reason-invalid`` are
reported by the codec (the model cannot hold the bad value) and are tested through it here too.
"""

from __future__ import annotations

from dataclasses import replace

import pytest

from fracm.brands import (
    Absent,
    Address,
    BrandData,
    BrandDataError,
    BrandStatus,
    DataAbsentReason,
    EndpointStatus,
    Identifier,
    Logo,
    Portal,
    ServedEndpoint,
    Severity,
    brand_from_json,
    bundle_url,
    published_view,
    validate,
)
from fracm.fhir import FhirVersion
from tests.support.brands import (
    ACTIVE,
    BASE,
    FHIR_R4,
    FHIR_R5,
    GH_ID,
    SERVED,
    a_brand,
    a_bundle,
    a_link,
    an_endpoint,
    brand_data,
)

GH = "/bundles/good-health/brands/gh"
EP = "/bundles/good-health/endpoints/gh-r4"
LINK = "/links/" + FHIR_R4.replace("/", "~1")


def issues(
    data: BrandData,
    *,
    statuses: frozenset[str] = ACTIVE,
    served: tuple[ServedEndpoint, ...] = SERVED,
    loopback: bool = False,
) -> set[tuple[str, str]]:
    return {
        (i.code, i.path)
        for i in validate(
            data,
            served=served,
            published_statuses=statuses,
            base_url=BASE,
            allow_http_loopback=loopback,
        )
    }


def errors(data: BrandData) -> set[tuple[str, str]]:
    found = validate(data, served=SERVED, published_statuses=ACTIVE, base_url=BASE)
    return {(i.code, i.path) for i in found if i.severity is Severity.ERROR}


def test_valid_bundle_has_no_issues() -> None:
    assert issues(brand_data()) == set()


def test_issues_are_sorted_by_path_then_code() -> None:
    found = validate(
        brand_data(a_bundle(), a_brand(name="", website=""), an_endpoint(), a_link()),
        served=SERVED,
        published_statuses=ACTIVE,
        base_url=BASE,
    )
    assert found == sorted(found, key=lambda i: (i.path, i.code))


def test_bundle_url_defaults_to_base() -> None:
    assert bundle_url(a_bundle(), BASE + "/") == f"{BASE}/good-health.json"
    assert bundle_url(a_bundle(url="https://x.org/b.json"), BASE) == "https://x.org/b.json"


# --------------------------------------------------------------------------- structural


def test_id_invalid() -> None:
    data = brand_data(
        a_bundle("Good_Health"),
        a_brand("g/h", "Good_Health", portals=()),
        an_endpoint("e p", "Good_Health"),
    )
    found = issues(data)
    assert ("id-invalid", "/bundles/Good_Health/id") in found
    assert ("id-invalid", "/bundles/Good_Health/brands/g~1h/id") in found
    assert ("id-invalid", "/bundles/Good_Health/endpoints/e p/id") in found
    dupes = brand_data(
        a_bundle(),
        a_bundle(),
        a_brand(),
        a_brand(),
        an_endpoint(),
        an_endpoint(),
        a_link(),
        a_link(),
    )
    found = issues(dupes)
    for path in ("/bundles/good-health", GH, EP, LINK):
        assert ("id-invalid", path) in found


def test_url_invalid() -> None:
    brand = a_brand(
        website="http://www.goodhealth.example.org",
        logo=Logo("ftp://logo", "http://license"),
        related_bundles=("https://ok.example.org", "relative/b.json"),
        portals=(
            Portal(
                ("gh-r4",),
                url="http://portal",
                logo=Logo("data:image/gif;base64,AA"),
            ),
        ),
    )
    endpoint = an_endpoint(configuration_urls=("http://dev",))
    peer = an_endpoint("peer", served_base_url=None, address=None, fhir_versions=("4.0.1",))
    bundle = a_bundle(url="http://bundle", resource_base="https://ok.example.org")
    found = issues(
        brand_data(bundle, replace(brand, extra_endpoints=("peer",)), endpoint, peer, a_link())
    )
    for path in (
        f"{GH}/website",
        f"{GH}/logo/url",
        f"{GH}/logo/license_url",
        f"{GH}/related_bundles/1",
        f"{GH}/portals/0/url",
        f"{GH}/portals/0/logo/url",
        f"{EP}/configuration_urls/0",
        "/bundles/good-health/endpoints/peer/address",
        "/bundles/good-health/url",
    ):
        assert ("url-invalid", path) in found, path


def test_url_rules_allow_data_logos_and_loopback_when_enabled() -> None:
    logos = a_brand(
        logo=Logo("data:image/svg+xml;base64,AA"),
        portals=(Portal(("gh-r4",), logo=Logo("data:image/png;base64,AA")),),
    )
    assert issues(brand_data(a_bundle(), logos, an_endpoint(), a_link())) == set()
    local = a_brand(website="http://localhost:8000/")
    data = brand_data(a_bundle(), local, an_endpoint(), a_link())
    assert ("url-invalid", f"{GH}/website") in issues(data)
    assert ("url-invalid", f"{GH}/website") not in issues(data, loopback=True)


def test_bundle_url_duplicate() -> None:
    data = brand_data(
        a_bundle(),
        a_bundle("other", url=f"{BASE}/good-health.json"),
        a_brand(),
        an_endpoint(),
        a_link(),
    )
    assert ("bundle-url-duplicate", "/bundles/other/url") in issues(data)


def test_reference_unknown() -> None:
    brand = a_brand(
        portals=(Portal(("gh-r4", "ghost")),),
        extra_endpoints=("phantom",),
        part_of="nobody",
    )
    found = issues(brand_data(a_bundle(), brand, an_endpoint(), a_link()))
    assert ("reference-unknown", f"{GH}/portals/0/endpoints/1") in found
    assert ("reference-unknown", f"{GH}/extra_endpoints/0") in found
    assert ("reference-unknown", f"{GH}/part_of") in found


def test_reference_unknown_for_an_unpublished_parent() -> None:
    parent = a_brand("parent", identifiers=(), status=BrandStatus.INACTIVE)
    child = a_brand(part_of="parent")
    found = issues(brand_data(a_bundle(), parent, child, an_endpoint(), a_link()))
    assert ("reference-unknown", f"{GH}/part_of") in found


def test_portal_no_endpoints() -> None:
    brand = a_brand(portals=(Portal(("gh-r4",)), Portal(())))
    found = issues(brand_data(a_bundle(), brand, an_endpoint(), a_link()))
    assert ("portal-no-endpoints", f"{GH}/portals/1/endpoints") in found
    assert ("portal-without-endpoints", f"{GH}/portals/1") not in found


# --------------------------------------------------------------------------- brands


def test_name_missing() -> None:
    found = issues(brand_data(a_bundle(), a_brand(name="  "), an_endpoint(), a_link()))
    assert ("name-missing", f"{GH}/name") in found


def test_website_missing() -> None:
    found = issues(brand_data(a_bundle(), a_brand(website=""), an_endpoint(), a_link()))
    assert ("website-missing", f"{GH}/website") in found
    absent = a_brand(website=Absent(DataAbsentReason.ASKED_DECLINED))
    assert issues(brand_data(a_bundle(), absent, an_endpoint(), a_link())) == set()


@pytest.mark.smart("SMART-BRANDS-20")
def test_category_unknown() -> None:
    """Categories are bound (required) to user-access-category (codec-level rule)."""
    with pytest.raises(BrandDataError) as exc:
        brand_from_json(
            {"id": "gh", "name": "G", "website": "https://g.org", "categories": ["clinical"]},
            "b",
        )
    assert [(i.code, i.path) for i in exc.value.issues] == [("category-unknown", "/categories/0")]


@pytest.mark.smart("SMART-BRANDS-08")
def test_absent_reason_invalid() -> None:
    """Only asked-unknown and asked-declined, and only on website, portal name and URL."""
    with pytest.raises(BrandDataError) as exc:
        brand_from_json({"id": "gh", "name": "G", "website": {"absent": "masked"}}, "b")
    assert [i.code for i in exc.value.issues] == ["absent-reason-invalid"]
    with pytest.raises(BrandDataError) as exc:
        brand_from_json(
            {
                "id": "gh",
                "name": "G",
                "website": "https://g.org",
                "portals": [{"description": {"absent": "asked-unknown"}, "endpoints": ["e"]}],
            },
            "b",
        )
    assert [i.code for i in exc.value.issues] == ["absent-reason-invalid"]


def test_identifier_duplicate() -> None:
    twin = a_brand("twin", portals=(Portal(("gh-r4",)),))
    found = issues(brand_data(a_bundle(), a_brand(), twin, an_endpoint(), a_link()))
    assert ("identifier-duplicate", "/bundles/good-health/brands/twin/identifiers/0") in found
    inactive = replace(twin, status=BrandStatus.INACTIVE)
    found = issues(brand_data(a_bundle(), a_brand(), inactive, an_endpoint(), a_link()))
    assert not any(code == "identifier-duplicate" for code, _ in found)


@pytest.mark.smart("SMART-BRANDS-07")
def test_identifier_not_recommended() -> None:
    """Customer identifiers are accepted as supplied; only a warning without the recommended one."""
    for identifiers in (
        (Identifier("CUST-1", "https://vendor.example.org/customers"),),
        (Identifier("https://www.goodhealth.example.org", "urn:ietf:rfc:3986"),),
        (Identifier("https://goodhealth.example.org/path", "urn:ietf:rfc:3986"),),
        (Identifier("http://goodhealth.example.org", "urn:ietf:rfc:3986"),),
        (Identifier("https://goodhealth.example.org?x", "urn:ietf:rfc:3986"),),
    ):
        brand = a_brand(identifiers=identifiers)
        link = a_link(identifier=identifiers[0])
        found = validate(
            brand_data(a_bundle(), brand, an_endpoint(), link),
            served=SERVED,
            published_statuses=ACTIVE,
            base_url=BASE,
        )
        assert [(i.code, i.severity) for i in found] == [
            ("identifier-not-recommended", Severity.WARNING)
        ]
    ok = a_brand(identifiers=(Identifier("https://goodhealth.example.org/", "urn:ietf:rfc:3986"),))
    link = a_link(identifier=ok.identifiers[0])
    assert issues(brand_data(a_bundle(), ok, an_endpoint(), link)) == set()


def test_address_country() -> None:
    brand = a_brand(addresses=(Address(city="Aarhus", state="Midt", country="Denmark"),))
    found = issues(brand_data(a_bundle(), brand, an_endpoint(), a_link()))
    assert found == {("address-country", f"{GH}/addresses/0/country")}


def test_address_combination() -> None:
    for address, expected in (
        (Address(city="Aarhus", country="DK"), True),
        (Address(lines=("1 Main",), city="X", state="Y"), True),
        (Address(state="IA"), False),
        (Address(city="Madison", state="WI", country="US"), False),
        (Address(postal_code="8000"), False),
        (Address(("1 Main",), "Madison", "WI", "53703", "US"), False),
    ):
        brand = a_brand(addresses=(address,))
        found = issues(brand_data(a_bundle(), brand, an_endpoint(), a_link()))
        assert (("address-combination", f"{GH}/addresses/0") in found) is expected, address


# --------------------------------------------------------------------------- hierarchy


@pytest.mark.smart("SMART-BRANDS-22")
def test_partof_cycle() -> None:
    a = a_brand("a", identifiers=(), part_of="b", portals=(Portal(("gh-r4",)),))
    b = a_brand("b", identifiers=(), part_of="a", portals=())
    c = a_brand("c", identifiers=(), part_of="b", portals=())
    found = issues(brand_data(a_bundle(), a, b, c, an_endpoint(), a_link(identifier=None)))
    assert ("partof-cycle", "/bundles/good-health/brands/a/part_of") in found
    assert ("partof-cycle", "/bundles/good-health/brands/b/part_of") in found
    assert ("access-provider-missing", "/bundles/good-health/brands/c/portals") in found


@pytest.mark.smart("SMART-BRANDS-14")
def test_access_provider_missing_three_level_chain() -> None:
    """A → B → C where only C has portals: A exceeds the depth-two limit."""
    c = a_brand("c")
    b = a_brand("b", identifiers=(), portals=(), part_of="c")
    a = a_brand("a", identifiers=(), portals=(), part_of="b")
    found = errors(brand_data(a_bundle(), a, b, c, an_endpoint(), a_link()))
    assert found == {("access-provider-missing", "/bundles/good-health/brands/a/portals")}


@pytest.mark.smart("SMART-BRANDS-14")
def test_access_provider_missing_chain_with_a_child_still_fails() -> None:
    """The parent-only exemption does not apply to a brand that has a ``part_of``."""
    c = a_brand("c")
    b = a_brand("b", identifiers=(), portals=(), part_of="c")
    a = a_brand("a", identifiers=(), portals=(), part_of="b")
    x = a_brand("x", identifiers=(), part_of="a")
    found = issues(brand_data(a_bundle(), a, b, c, x, an_endpoint(), a_link(identifier=GH_ID)))
    assert ("access-provider-missing", "/bundles/good-health/brands/a/portals") in found


@pytest.mark.smart("SMART-BRANDS-22")
def test_access_provider_missing() -> None:
    lonely = a_brand("lonely", identifiers=(), portals=())
    found = issues(brand_data(a_bundle(), a_brand(), lonely, an_endpoint(), a_link()))
    assert ("access-provider-missing", "/bundles/good-health/brands/lonely/portals") in found
    # A parent-only brand (no part_of of its own) whose children have portals is allowed.
    parent = a_brand("parent", identifiers=(), portals=())
    child = a_brand(part_of="parent")
    assert errors(brand_data(a_bundle(), parent, child, an_endpoint(), a_link())) == set()
    # An affiliate without portals whose parent has them is allowed.
    affiliate = a_brand("aff", identifiers=(), portals=(), part_of="gh")
    assert errors(brand_data(a_bundle(), a_brand(), affiliate, an_endpoint(), a_link())) == set()


# --------------------------------------------------------------------------- endpoints


@pytest.mark.smart("SMART-BRANDS-03")
def test_endpoint_unreferenced() -> None:
    """Every published endpoint is referenced by a (primary) brand; others are left out."""
    stray = an_endpoint("stray", served_base_url=FHIR_R5)
    data = brand_data(a_bundle(), a_brand(), an_endpoint(), stray, a_link())
    found = validate(data, served=SERVED, published_statuses=ACTIVE, base_url=BASE)
    assert [(i.code, i.path, i.severity) for i in found] == [
        ("endpoint-unreferenced", "/bundles/good-health/endpoints/stray", Severity.WARNING)
    ]
    assert [e.id for e in published_view(data, ACTIVE).endpoints] == ["gh-r4"]
    inactive_brand = a_brand(status=BrandStatus.INACTIVE)
    data = brand_data(a_bundle(), inactive_brand, an_endpoint(), a_link())
    assert ("link-endpoint-absent", LINK) in errors(data)


def test_endpoint_served_unknown() -> None:
    endpoint = an_endpoint(served_base_url="https://elsewhere.example.org/fhir")
    found = issues(brand_data(a_bundle(), a_brand(), endpoint))
    assert ("endpoint-served-unknown", f"{EP}/served_base_url") in found


def test_endpoint_served_as_external() -> None:
    endpoint = an_endpoint(served_base_url=None, address=FHIR_R4 + "/", fhir_versions=("4.0.1",))
    found = issues(brand_data(a_bundle(), a_brand(), endpoint))
    assert ("endpoint-served-as-external", f"{EP}/address") in found


def test_endpoint_served_overrides() -> None:
    endpoint = an_endpoint(address="https://x.example.org", fhir_versions=("5.0.0",))
    found = issues(brand_data(a_bundle(), a_brand(), endpoint, a_link()))
    assert ("endpoint-served-overrides", EP) in found
    only_version = an_endpoint(fhir_versions=("4.0.1",))
    assert ("endpoint-served-overrides", EP) in issues(
        brand_data(a_bundle(), a_brand(), only_version, a_link())
    )


def test_endpoint_version_invalid() -> None:
    none = an_endpoint(served_base_url=None, address="https://peer.example.org/fhir")
    found = issues(brand_data(a_bundle(), a_brand(), none))
    assert ("endpoint-version-invalid", f"{EP}/fhir_versions") in found
    bad = replace(none, fhir_versions=("4.0.1", "R4"))
    found = issues(brand_data(a_bundle(), a_brand(), bad))
    assert ("endpoint-version-invalid", f"{EP}/fhir_versions/1") in found


@pytest.mark.smart("SMART-BRANDS-17")
def test_endpoint_config_url_missing() -> None:
    endpoint = an_endpoint(configuration_urls=())
    found = issues(brand_data(a_bundle(), a_brand(), endpoint, a_link()))
    assert ("endpoint-config-url-missing", f"{EP}/configuration_urls") in found


# --------------------------------------------------------------------------- links


def test_link_endpoint_unknown() -> None:
    link = a_link("https://nowhere.example.org/fhir")
    found = issues(brand_data(a_bundle(), a_brand(), an_endpoint(), a_link(), link))
    path = "/links/https:~1~1nowhere.example.org~1fhir"
    assert ("link-endpoint-unknown", path) in found


def test_link_external_conflict() -> None:
    served = (ServedEndpoint(FHIR_R4, FhirVersion.R4, has_static_brand_fields=True),)
    found = issues(brand_data(), served=served)
    assert ("link-external-conflict", LINK) in found


def test_link_bundle_unknown() -> None:
    found = issues(brand_data(a_bundle(), a_brand(), an_endpoint(), a_link(bundle_id="ghost")))
    assert ("link-bundle-unknown", f"{LINK}/bundle_id") in found


@pytest.mark.smart("SMART-BRANDS-09")
def test_link_identifier_required() -> None:
    """The identifier is required when the bundle has more than one brand."""
    other = a_brand(
        "other", identifiers=(Identifier("https://other.example.org", "urn:ietf:rfc:3986"),)
    )
    data = brand_data(a_bundle(), a_brand(), other, an_endpoint(), a_link(identifier=None))
    assert ("link-identifier-required", f"{LINK}/identifier") in issues(data)
    single = brand_data(a_bundle(), a_brand(), an_endpoint(), a_link(identifier=None))
    assert issues(single) == set()


@pytest.mark.smart("SMART-BRANDS-11")
def test_link_identifier_unmatched() -> None:
    """The identifier matches exactly one Organization: zero and two matches are refused."""
    nobody = a_link(identifier=Identifier("https://nobody.example.org", "urn:ietf:rfc:3986"))
    found = issues(brand_data(a_bundle(), a_brand(), an_endpoint(), nobody))
    assert ("link-identifier-unmatched", f"{LINK}/identifier") in found
    shared = Identifier("shared")
    one = a_brand(identifiers=(GH_ID, Identifier("shared", "urn:a")))
    two = a_brand("two", identifiers=(Identifier("shared", "urn:b"),))
    data = brand_data(a_bundle(), one, two, an_endpoint(), a_link(identifier=shared))
    assert ("link-identifier-unmatched", f"{LINK}/identifier") in issues(data)


@pytest.mark.smart("SMART-BRANDS-10")
def test_link_identifier_no_system() -> None:
    """A value is required (SHALL); a system is recommended (SHOULD: warning)."""
    link = a_link(identifier=Identifier(GH_ID.value))
    found = validate(
        brand_data(a_bundle(), a_brand(), an_endpoint(), link),
        served=SERVED,
        published_statuses=ACTIVE,
        base_url=BASE,
    )
    assert [(i.code, i.severity) for i in found] == [
        ("link-identifier-no-system", Severity.WARNING)
    ]


def test_link_endpoint_absent() -> None:
    off = an_endpoint(status=EndpointStatus.OFF)
    found = issues(brand_data(a_bundle(), a_brand(), off, a_link()))
    assert ("link-endpoint-absent", LINK) in found


def test_served_endpoint_unlinked() -> None:
    found = validate(
        brand_data(a_bundle(), a_brand(), an_endpoint()),
        served=SERVED,
        published_statuses=ACTIVE,
        base_url=BASE,
    )
    assert [(i.code, i.severity) for i in found] == [("served-endpoint-unlinked", Severity.WARNING)]


# --------------------------------------------------------------------------- published view


def test_portal_without_endpoints() -> None:
    off = an_endpoint("old", served_base_url=FHIR_R5, status=EndpointStatus.OFF)
    brand = a_brand(
        portals=(Portal(("gh-r4", "old")), Portal(("old",))),
        extra_endpoints=("old",),
    )
    data = brand_data(a_bundle(), brand, an_endpoint(), off, a_link())
    found = validate(data, served=SERVED, published_statuses=ACTIVE, base_url=BASE)
    assert [(i.code, i.path, i.severity) for i in found] == [
        ("portal-without-endpoints", f"{GH}/portals/1", Severity.WARNING)
    ]
    view = published_view(data, ACTIVE)
    assert [e.id for e in view.endpoints] == ["gh-r4"]
    assert view.brands[0].portals == (Portal(("gh-r4",)),)
    assert view.brands[0].extra_endpoints == ()


def test_published_statuses_keep_inactive_brands() -> None:
    inactive = a_brand("old", identifiers=(), status=BrandStatus.INACTIVE, portals=())
    data = brand_data(a_bundle(), a_brand(), inactive, an_endpoint(), a_link())
    assert [b.id for b in published_view(data, ACTIVE).brands] == ["gh"]
    statuses = frozenset({"active", "inactive"})
    assert [b.id for b in published_view(data, statuses).brands] == ["gh", "old"]
    assert ("access-provider-missing", "/bundles/good-health/brands/old/portals") in issues(
        data, statuses=statuses
    )
    assert errors(data) == set()
