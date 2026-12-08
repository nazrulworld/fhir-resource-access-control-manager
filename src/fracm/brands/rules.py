"""Brand validation rules and the published view (brands.html; data-model.md §3; research R8).

:func:`validate` is pure: it returns every issue, errors and warnings, sorted by ``(path,
code)``. Field rules (ids, URLs, names, endpoint fields, references) apply to every stored entity,
whatever its status. Rules that depend on what apps will see (identifier uniqueness, the
``partOf`` hierarchy, endpoint references, discovery links) apply to the published view: the
entities whose status is in ``published_statuses``.

Two codes of data-model §3 are reported by :mod:`fracm.brands.codec` while decoding, because the
model cannot represent the bad value: ``category-unknown`` and ``absent-reason-invalid``.

Example:
    >>> from fracm.brands.model import Brand, BrandBundle, BrandData
    >>> data = BrandData(
    ...     revision=1,
    ...     bundles=(BrandBundle("good-health", "Good Health"),),
    ...     brands=(Brand("good-health", "gh", "", "https://www.goodhealth.example.org"),),
    ... )
    >>> issues = validate(data, served=(), published_statuses=frozenset({"active"}),
    ...                   base_url="https://ehr.example.org/brands")
    >>> [i.code for i in issues if i.severity == "error"]
    ['name-missing', 'access-provider-missing']
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Final
from urllib.parse import urlsplit

from fracm.brands.codec import json_pointer
from fracm.brands.model import (
    Absent,
    Address,
    Brand,
    BrandBundle,
    BrandData,
    BrandEndpoint,
    BrandIssue,
    DiscoveryLink,
    Identifier,
    Logo,
    Portal,
    Severity,
)
from fracm.config.settings import normalize_base_url

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator, Sequence

    from fracm.config import FhirEndpointSettings
    from fracm.fhir import FhirVersion

__all__ = [
    "RECOMMENDED_IDENTIFIER_SYSTEM",
    "ServedEndpoint",
    "bundle_url",
    "published_view",
    "served_endpoints",
    "validate",
]

RECOMMENDED_IDENTIFIER_SYSTEM: Final = "urn:ietf:rfc:3986"
"""The identifier system brands.html recommends (without the page's stray space)."""

_BUNDLE_ID: Final = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
_FHIR_ID: Final = re.compile(r"^[A-Za-z0-9\-.]{1,64}$")
_FHIR_VERSION: Final = re.compile(r"^\d+\.\d+\.\d+$")
_COUNTRY: Final = re.compile(r"^[A-Z]{2}$")
_LOGO_DATA: Final = ("data:image/svg+xml;", "data:image/svg+xml,", "data:image/png;")
_LOOPBACK: Final = frozenset({"localhost", "127.0.0.1", "::1"})
# Address element combinations brands.html lists (country may accompany any of them).
_ADDRESS_SHAPES: Final = frozenset(
    {
        frozenset({"state"}),
        frozenset({"city", "state"}),
        frozenset({"postal_code"}),
        frozenset({"city", "state", "postal_code"}),
        frozenset({"lines", "city", "state", "postal_code"}),
    }
)

_E, _W = Severity.ERROR, Severity.WARNING


@dataclass(frozen=True, slots=True)
class ServedEndpoint:
    """What the rules and rendering need from one configured FHIR endpoint.

    Attributes:
        base_url: The normalised FHIR base URL.
        fhir_version: The FHIR release served there (FR-018).
        has_static_brand_fields: The endpoint's settings carry ``user_access_brand_bundle`` or
            ``user_access_brand_identifier`` (an externally published bundle, FR-026).
    """

    base_url: str
    fhir_version: FhirVersion
    has_static_brand_fields: bool = False


def served_endpoints(endpoints: Iterable[FhirEndpointSettings]) -> tuple[ServedEndpoint, ...]:
    """Return the :class:`ServedEndpoint` of each configured FHIR endpoint."""
    return tuple(
        ServedEndpoint(
            e.base_url,
            e.fhir_version,
            e.user_access_brand_bundle is not None or e.user_access_brand_identifier is not None,
        )
        for e in endpoints
    )


def bundle_url(bundle: BrandBundle, base_url: str) -> str:
    """Return the bundle's address: its ``url``, or ``{base_url}/{id}.json`` (FR-001)."""
    return bundle.url or f"{base_url.rstrip('/')}/{bundle.id}.json"


def _brand_path(brand: Brand, *rest: str | int) -> str:
    return json_pointer("bundles", brand.bundle_id, "brands", brand.id, *rest)


def _endpoint_path(endpoint: BrandEndpoint, *rest: str | int) -> str:
    return json_pointer("bundles", endpoint.bundle_id, "endpoints", endpoint.id, *rest)


def _link_path(link: DiscoveryLink, *rest: str | int) -> str:
    return json_pointer("links", link.fhir_base_url, *rest)


def published_view(data: BrandData, published_statuses: frozenset[str]) -> BrandData:
    """Return what is published: entities whose status is in ``published_statuses`` (FR-021).

    Leaving an endpoint out also removes it from every portal and ``extra_endpoints``; a portal
    left without endpoints is dropped (``portal-without-endpoints`` warning). An endpoint that no
    published brand references is left out too (``endpoint-unreferenced`` warning), so every
    published endpoint has a primary brand (FR-020).
    """
    return _published(data, published_statuses)[0]


def _published(data: BrandData, statuses: frozenset[str]) -> tuple[BrandData, list[BrandIssue]]:
    warnings: list[BrandIssue] = []
    endpoints = tuple(e for e in data.endpoints if e.status.value in statuses)
    kept = {(e.bundle_id, e.id) for e in endpoints}
    brands: list[Brand] = []
    for brand in data.brands:
        if brand.status.value not in statuses:
            continue
        portals: list[Portal] = []
        for index, portal in enumerate(brand.portals):
            ids = tuple(e for e in portal.endpoints if (brand.bundle_id, e) in kept)
            if ids:
                portals.append(replace(portal, endpoints=ids))
            elif portal.endpoints:
                warnings.append(
                    BrandIssue(
                        "portal-without-endpoints",
                        _brand_path(brand, "portals", index),
                        "every endpoint of the portal is unpublished; the portal is left out",
                        _W,
                    )
                )
        extra = tuple(e for e in brand.extra_endpoints if (brand.bundle_id, e) in kept)
        brands.append(replace(brand, portals=tuple(portals), extra_endpoints=extra))
    referenced = {(b.bundle_id, e) for b in brands for e in b.endpoint_ids}
    for endpoint in endpoints:
        if (endpoint.bundle_id, endpoint.id) not in referenced:
            warnings.append(
                BrandIssue(
                    "endpoint-unreferenced",
                    _endpoint_path(endpoint),
                    "no published brand references the endpoint; it is left out",
                    _W,
                )
            )
    endpoints = tuple(e for e in endpoints if (e.bundle_id, e.id) in referenced)
    view = replace(data, brands=tuple(brands), endpoints=endpoints)
    return view, warnings


def validate(
    data: BrandData,
    *,
    served: Sequence[ServedEndpoint],
    published_statuses: frozenset[str],
    base_url: str,
    allow_http_loopback: bool = False,
) -> list[BrandIssue]:
    """Return every issue of ``data``, sorted by ``(path, code)`` (data-model.md §3).

    Args:
        data: The snapshot to check (stored data, or data as it would be after a change).
        served: This deployment's FHIR endpoints.
        published_statuses: Brand and endpoint statuses that are published.
        base_url: ``brands.base_url``, which resolves bundles without their own ``url``.
        allow_http_loopback: Accept ``http://localhost`` URLs (development only).
    """
    checker = _Checker(served, base_url, allow_http_loopback)
    checker.structural(data)
    view, warnings = _published(data, published_statuses)
    checker.issues.extend(warnings)
    checker.published(data, view)
    checker.links(data, view)
    return sorted(checker.issues, key=lambda i: (i.path, i.code))


class _Checker:
    def __init__(
        self, served: Sequence[ServedEndpoint], base_url: str, allow_http_loopback: bool
    ) -> None:
        self.served = {s.base_url: s for s in served}
        self.base_url = base_url
        self.loopback = allow_http_loopback
        self.issues: list[BrandIssue] = []

    def add(self, code: str, path: str, message: str, severity: Severity = _E) -> None:
        self.issues.append(BrandIssue(code, path, message, severity))

    # ------------------------------------------------------------------ URLs
    def url_ok(self, url: str, *, logo: bool = False) -> bool:
        if logo and url.startswith(_LOGO_DATA):
            return True
        parts = urlsplit(url)
        if parts.scheme == "https" and parts.netloc:
            return True
        return self.loopback and parts.scheme == "http" and (parts.hostname or "") in _LOOPBACK

    def url(self, url: str | Absent | None, path: str, *, logo: bool = False) -> None:
        if isinstance(url, str) and not self.url_ok(url, logo=logo):
            message = "expected an absolute https URL"
            if logo:
                message += " or a data:image/svg+xml or data:image/png URL"
            self.add("url-invalid", path, message)

    def logo(self, logo: Logo | None, path: str) -> None:
        if logo is not None:
            self.url(logo.url, path + "/url", logo=True)
            self.url(logo.license_url, path + "/license_url")

    # ------------------------------------------------------------------ structural (stored)
    def structural(self, data: BrandData) -> None:
        self.bundles(data.bundles)
        self.duplicates(data)
        endpoint_ids = {(e.bundle_id, e.id) for e in data.endpoints}
        brand_ids = {(b.bundle_id, b.id) for b in data.brands}
        for brand in data.brands:
            self.brand(brand, endpoint_ids, brand_ids)
        for endpoint in data.endpoints:
            self.endpoint(endpoint)

    def bundles(self, bundles: Iterable[BrandBundle]) -> None:
        urls: dict[str, str] = {}
        for bundle in bundles:
            path = json_pointer("bundles", bundle.id)
            if not _BUNDLE_ID.match(bundle.id):
                self.add("id-invalid", path + "/id", "expected lowercase letters, digits and -")
            self.url(bundle.url, path + "/url")
            self.url(bundle.resource_base, path + "/resource_base")
            resolved = normalize_base_url(bundle_url(bundle, self.base_url))
            if resolved in urls:
                self.add("bundle-url-duplicate", path + "/url", "two bundles share an address")
            urls.setdefault(resolved, bundle.id)

    def duplicates(self, data: BrandData) -> None:
        keyed: list[tuple[str, Iterable[str]]] = [
            ("bundles", (json_pointer("bundles", b.id) for b in data.bundles)),
            ("brands", (_brand_path(b) for b in data.brands)),
            ("endpoints", (_endpoint_path(e) for e in data.endpoints)),
            ("links", (_link_path(link) for link in data.links)),
        ]
        for _, paths in keyed:
            for path, count in Counter(paths).items():
                if count > 1:
                    self.add("id-invalid", path, "the id is used more than once")

    def brand(
        self, brand: Brand, endpoint_ids: set[tuple[str, str]], brand_ids: set[tuple[str, str]]
    ) -> None:
        path = _brand_path(brand)
        if not _FHIR_ID.match(brand.id):
            self.add("id-invalid", path + "/id", "expected a FHIR id")
        if not brand.name.strip():
            self.add("name-missing", path + "/name", "a brand needs a name")
        if isinstance(brand.website, str) and not brand.website.strip():
            self.add("website-missing", path + "/website", "a brand needs a website")
        else:
            self.url(brand.website, path + "/website")
        self.logo(brand.logo, path + "/logo")
        for index, related in enumerate(brand.related_bundles):
            self.url(related, f"{path}/related_bundles/{index}")
        for index, portal in enumerate(brand.portals):
            here = f"{path}/portals/{index}"
            if not portal.endpoints:
                self.add("portal-no-endpoints", here + "/endpoints", "a portal needs an endpoint")
            for j, endpoint_id in enumerate(portal.endpoints):
                if (brand.bundle_id, endpoint_id) not in endpoint_ids:
                    self.add("reference-unknown", f"{here}/endpoints/{j}", "no such endpoint")
            self.url(portal.url, here + "/url")
            self.logo(portal.logo, here + "/logo")
        for index, endpoint_id in enumerate(brand.extra_endpoints):
            if (brand.bundle_id, endpoint_id) not in endpoint_ids:
                self.add("reference-unknown", f"{path}/extra_endpoints/{index}", "no such endpoint")
        if brand.part_of is not None and (brand.bundle_id, brand.part_of) not in brand_ids:
            self.add("reference-unknown", path + "/part_of", "no such brand")

    def endpoint(self, endpoint: BrandEndpoint) -> None:
        path = _endpoint_path(endpoint)
        if not _FHIR_ID.match(endpoint.id):
            self.add("id-invalid", path + "/id", "expected a FHIR id")
        if endpoint.served_base_url is not None:
            if endpoint.served_base_url not in self.served:
                self.add(
                    "endpoint-served-unknown",
                    path + "/served_base_url",
                    "not a FHIR endpoint configured in settings",
                )
            if endpoint.address is not None or endpoint.fhir_versions:
                self.add(
                    "endpoint-served-overrides",
                    path,
                    "a served endpoint takes its address and FHIR version from settings",
                )
        else:
            self.external(endpoint, path)
        if not endpoint.configuration_urls:
            self.add(
                "endpoint-config-url-missing",
                path + "/configuration_urls",
                "an endpoint needs a developer configuration URL",
            )
        for index, url in enumerate(endpoint.configuration_urls):
            self.url(url, f"{path}/configuration_urls/{index}")

    def external(self, endpoint: BrandEndpoint, path: str) -> None:
        if endpoint.address is None:
            self.add("url-invalid", path + "/address", "an external endpoint needs an address")
        else:
            self.url(endpoint.address, path + "/address")
            if normalize_base_url(endpoint.address) in self.served:
                self.add(
                    "endpoint-served-as-external",
                    path + "/address",
                    "the address is served here; use served_base_url instead",
                )
        if not endpoint.fhir_versions:
            self.add(
                "endpoint-version-invalid",
                path + "/fhir_versions",
                "an external endpoint needs a FHIR version",
            )
        for index, version in enumerate(endpoint.fhir_versions):
            if not _FHIR_VERSION.match(version):
                self.add(
                    "endpoint-version-invalid",
                    f"{path}/fhir_versions/{index}",
                    "expected a FHIR version such as 4.0.1",
                )

    # ------------------------------------------------------------------ published view
    def published(self, data: BrandData, view: BrandData) -> None:
        """Rules on what apps will see: identifiers, addresses and the hierarchy."""
        stored = {(b.bundle_id, b.id) for b in data.brands}
        by_bundle: dict[str, list[Brand]] = defaultdict(list)
        for brand in view.brands:
            by_bundle[brand.bundle_id].append(brand)
        for brands in by_bundle.values():
            self.identifiers(brands)
            self.hierarchy(brands, stored)

    def identifiers(self, brands: Sequence[Brand]) -> None:
        seen: set[Identifier] = set()
        for brand in brands:
            path = _brand_path(brand)
            for index, identifier in enumerate(brand.identifiers):
                if identifier in seen:
                    self.add(
                        "identifier-duplicate",
                        f"{path}/identifiers/{index}",
                        "another brand in the bundle has this identifier",
                    )
                seen.add(identifier)
            if not any(_recommended(i) for i in brand.identifiers):
                self.add(
                    "identifier-not-recommended",
                    path + "/identifiers",
                    "add an urn:ietf:rfc:3986 identifier holding the brand's https origin",
                    _W,
                )
            for index, address in enumerate(brand.addresses):
                self.address(address, f"{path}/addresses/{index}")

    def address(self, address: Address, path: str) -> None:
        if address.country is not None and not _COUNTRY.match(address.country):
            self.add(
                "address-country",
                path + "/country",
                "use an ISO 3166-1 alpha-2 country code",
                _W,
            )
        present = {
            name
            for name, value in (
                ("lines", address.lines),
                ("city", address.city),
                ("state", address.state),
                ("postal_code", address.postal_code),
            )
            if value
        }
        if frozenset(present) not in _ADDRESS_SHAPES:
            self.add(
                "address-combination",
                path,
                "not one of the address combinations brands.html lists",
                _W,
            )

    def hierarchy(self, brands: Sequence[Brand], stored: set[tuple[str, str]]) -> None:
        by_id = {b.id: b for b in brands}
        children = {b.part_of for b in brands if b.part_of is not None}
        for brand in brands:
            path = _brand_path(brand)
            parent = by_id.get(brand.part_of) if brand.part_of is not None else None
            if brand.part_of is not None and parent is None:
                if (brand.bundle_id, brand.part_of) in stored:
                    self.add("reference-unknown", path + "/part_of", "the parent is unpublished")
                continue
            if _in_cycle(brand, by_id):
                self.add("partof-cycle", path + "/part_of", "the part_of chain loops")
                continue
            if brand.portals:
                continue
            if parent is not None and parent.portals:
                continue
            if parent is None and brand.id in children:
                continue
            self.add(
                "access-provider-missing",
                path + "/portals",
                "a brand without portals needs a parent with portals",
            )

    # ------------------------------------------------------------------ discovery links
    def links(self, data: BrandData, view: BrandData) -> None:
        bundles = {b.id for b in data.bundles}
        brands: dict[str, list[Brand]] = defaultdict(list)
        for brand in view.brands:
            brands[brand.bundle_id].append(brand)
        published = {(e.bundle_id, e.served_base_url) for e in view.endpoints}
        linked = {(link.bundle_id, link.fhir_base_url) for link in data.links}
        for link in data.links:
            self.link(link, bundles, brands.get(link.bundle_id, []), published)
        for endpoint in view.endpoints:
            base = endpoint.served_base_url
            if base is not None and (endpoint.bundle_id, base) not in linked:
                self.add(
                    "served-endpoint-unlinked",
                    _endpoint_path(endpoint),
                    "discovery of this served endpoint does not link to the bundle",
                    _W,
                )

    def link(
        self,
        link: DiscoveryLink,
        bundles: set[str],
        brands: Sequence[Brand],
        published: set[tuple[str, str | None]],
    ) -> None:
        path = _link_path(link)
        served = self.served.get(link.fhir_base_url)
        if served is None:
            self.add("link-endpoint-unknown", path, "not a FHIR endpoint configured in settings")
        elif served.has_static_brand_fields:
            self.add(
                "link-external-conflict",
                path,
                "the endpoint's settings already name an external brand bundle",
            )
        if link.bundle_id not in bundles:
            self.add("link-bundle-unknown", path + "/bundle_id", "no such bundle")
            return
        identifier = link.identifier
        if identifier is None:
            if len(brands) > 1:
                self.add(
                    "link-identifier-required",
                    path + "/identifier",
                    "the bundle has more than one brand; name the primary brand",
                )
        else:
            matches = sum(1 for b in brands if any(_same(identifier, i) for i in b.identifiers))
            if matches != 1:
                self.add(
                    "link-identifier-unmatched",
                    path + "/identifier",
                    "the identifier must match exactly one published brand",
                )
            if identifier.system is None:
                self.add(
                    "link-identifier-no-system",
                    path + "/identifier/system",
                    "an identifier system is recommended",
                    _W,
                )
        if (link.bundle_id, link.fhir_base_url) not in published:
            self.add(
                "link-endpoint-absent",
                path,
                "the linked endpoint is not published in the bundle",
            )


def _same(wanted: Identifier, candidate: Identifier) -> bool:
    if wanted.system is None:
        return wanted.value == candidate.value
    return wanted == candidate


def _recommended(identifier: Identifier) -> bool:
    if identifier.system != RECOMMENDED_IDENTIFIER_SYSTEM:
        return False
    parts = urlsplit(identifier.value)
    return (
        parts.scheme == "https"
        and bool(parts.netloc)
        and not parts.netloc.startswith("www.")
        and parts.path in {"", "/"}
        and not parts.query
        and not parts.fragment
    )


def _ancestors(brand: Brand, by_id: dict[str, Brand]) -> Iterator[str]:
    current = brand.part_of
    seen: set[str] = set()
    while current is not None and current not in seen:
        seen.add(current)
        yield current
        parent = by_id.get(current)
        current = None if parent is None else parent.part_of


def _in_cycle(brand: Brand, by_id: dict[str, Brand]) -> bool:
    return brand.id in set(_ancestors(brand, by_id))
