"""Render a Brand Bundle as FHIR R4 JSON with canonical bytes (research R2, R3; FR-002 to FR-004).

Output is built from plain dicts in FHIR element order and serialised compactly, so the bytes,
and therefore the weak ``ETag``, depend only on the data (FR-006). The User Access Brands
profiles are based on R4, so the bundle is R4 whatever FHIR version each endpoint serves.

Example:
    >>> from datetime import UTC, datetime
    >>> from fracm.brands.model import Brand, BrandBundle, BrandData, BrandEndpoint, Portal
    >>> when = datetime(2026, 12, 4, 10, tzinfo=UTC)
    >>> data = BrandData(
    ...     revision=1,
    ...     bundles=(BrandBundle("good-health", "Good Health", changed_at=when),),
    ...     brands=(Brand("good-health", "gh", "Good Health", "https://goodhealth.example.org",
    ...                   portals=(Portal(("peer",), name="MyChart"),)),),
    ...     endpoints=(BrandEndpoint("good-health", "peer", ("https://dev.example.org",),
    ...                              address="https://peer.example.org/fhir",
    ...                              fhir_versions=("4.0.1",)),),
    ... )
    >>> bundle = render_bundle(
    ...     data, "good-health", served=(), base_url="https://ehr.example.org/brands"
    ... )
    >>> for entry in bundle["entry"]:
    ...     print(entry["fullUrl"])
    https://ehr.example.org/brands/good-health/Organization/gh
    https://ehr.example.org/brands/good-health/Endpoint/peer
    >>> serialise({"resourceType": "Bundle", "type": "collection"})
    b'{"resourceType":"Bundle","type":"collection"}'
"""

from __future__ import annotations

import json
from datetime import UTC
from typing import TYPE_CHECKING, Final, cast

from fracm.brands.codec import EPOCH
from fracm.brands.model import Absent, BrandStatus
from fracm.brands.rules import bundle_url
from fracm.fhir import FhirVersion

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from datetime import datetime

    from pydantic import JsonValue

    from fracm.brands.model import Address, Brand, BrandData, BrandEndpoint, Logo, Portal
    from fracm.brands.rules import ServedEndpoint

__all__ = ["FHIR_VERSION_CODES", "format_instant", "render_bundle", "serialise"]

FHIR_VERSION_CODES: Final[Mapping[FhirVersion, str]] = {
    FhirVersion.R4: "4.0.1",
    FhirVersion.R5: "5.0.0",
}
"""The ``endpoint-fhir-version`` code published for each served FHIR release (research R4)."""

_SD: Final = "http://hl7.org/fhir/StructureDefinition/"
_BRAND_EXT: Final = _SD + "organization-brand"
_PORTAL_EXT: Final = _SD + "organization-portal"
_VERSION_EXT: Final = _SD + "endpoint-fhir-version"
_ABSENT_EXT: Final = _SD + "data-absent-reason"
_ORG_TYPE: Final = "http://terminology.hl7.org/CodeSystem/organization-type"
_CONNECTION: Final = {
    "system": "http://terminology.hl7.org/CodeSystem/endpoint-connection-type",
    "code": "hl7-fhir-rest",
}
_PAYLOAD: Final = {
    "system": "http://terminology.hl7.org/CodeSystem/endpoint-payload-type",
    "code": "none",
}


def format_instant(moment: datetime) -> str:
    """Return a FHIR instant in UTC with ``Z``; sub-second digits only when non-zero."""
    text = moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S")
    if moment.microsecond:
        text += f".{moment.microsecond:06d}".rstrip("0")
    return text + "Z"


def serialise(resource: Mapping[str, JsonValue]) -> bytes:
    """Return compact UTF-8 JSON bytes, keeping key order (canonical for an ETag)."""
    return json.dumps(resource, separators=(",", ":"), ensure_ascii=False).encode()


def _absent(reason: Absent) -> dict[str, JsonValue]:
    return {"extension": [{"url": _ABSENT_EXT, "valueCode": reason.reason.value}]}


def _sub(url: str, kind: str, value: str | Absent | None) -> list[JsonValue]:
    """Return a complex-extension part, with a data-absent ``_value`` where needed."""
    if value is None:
        return []
    if isinstance(value, Absent):
        return [{"url": url, f"_{kind}": _absent(value)}]
    return [{"url": url, kind: value}]


def _logo(prefix: str, logo: Logo | None) -> list[JsonValue]:
    if logo is None:
        return []
    return [
        *_sub(f"{prefix}Logo", "valueUrl", logo.url),
        *_sub(f"{prefix}LogoLicense", "valueUrl", logo.license_url),
    ]


def _meta(moment: datetime | None) -> dict[str, JsonValue]:
    return {} if moment is None else {"meta": {"lastUpdated": format_instant(moment)}}


class _Renderer:
    def __init__(self, data: BrandData, bundle_id: str, served: Sequence[ServedEndpoint]) -> None:
        self.brands = {b.id: b for b in data.brands if b.bundle_id == bundle_id}
        self.endpoints = {e.id: e for e in data.endpoints if e.bundle_id == bundle_id}
        self.served = {s.base_url: s for s in served}

    def reference(self, kind: str, target: str, *fallbacks: str | Absent | None) -> JsonValue:
        display = next((f for f in fallbacks if isinstance(f, str) and f), None)
        ref: dict[str, JsonValue] = {"reference": f"{kind}/{target}"}
        if display is not None:
            ref["display"] = display
        return ref

    def endpoint_name(self, endpoint_id: str) -> str | None:
        endpoint = self.endpoints.get(endpoint_id)
        return None if endpoint is None else endpoint.name

    def portal(self, brand: Brand, portal: Portal) -> JsonValue:
        parts: list[JsonValue] = [
            *_sub("portalName", "valueString", portal.name),
            *_sub("portalDescription", "valueMarkdown", portal.description),
            *_sub("portalUrl", "valueUrl", portal.url),
            *_logo("portal", portal.logo),
        ]
        parts.extend(
            {
                "url": "portalEndpoint",
                "valueReference": self.reference(
                    "Endpoint", e, portal.name, self.endpoint_name(e), brand.name
                ),
            }
            for e in portal.endpoints
        )
        return {"url": _PORTAL_EXT, "extension": parts}

    def organization(self, brand: Brand) -> dict[str, JsonValue]:
        org: dict[str, JsonValue] = {"resourceType": "Organization", "id": brand.id}
        org.update(_meta(brand.updated_at))
        extensions: list[JsonValue] = []
        brand_parts = [*_logo("brand", brand.logo)]
        brand_parts.extend({"url": "brandBundle", "valueUrl": u} for u in brand.related_bundles)
        if brand_parts:
            extensions.append({"url": _BRAND_EXT, "extension": brand_parts})
        extensions.extend(self.portal(brand, p) for p in brand.portals)
        if extensions:
            org["extension"] = extensions
        if brand.identifiers:
            org["identifier"] = [
                {"system": i.system, "value": i.value} if i.system else {"value": i.value}
                for i in brand.identifiers
            ]
        org["active"] = brand.status is BrandStatus.ACTIVE
        if brand.categories:
            org["type"] = [
                {"coding": [{"system": _ORG_TYPE, "code": c.value, "display": c.display}]}
                for c in brand.categories
            ]
        org["name"] = brand.name
        if brand.aliases:
            org["alias"] = list(brand.aliases)
        website: dict[str, JsonValue] = {"system": "url"}
        if isinstance(brand.website, Absent):
            website["_value"] = _absent(brand.website)
        else:
            website["value"] = brand.website
        org["telecom"] = [website]
        if brand.addresses:
            org["address"] = [_address(a) for a in brand.addresses]
        parent = self.brands.get(brand.part_of) if brand.part_of is not None else None
        if parent is not None:
            org["partOf"] = self.reference("Organization", parent.id, parent.name)
        refs = [
            self.reference("Endpoint", e, *self.endpoint_display(brand, e))
            for e in brand.endpoint_ids
        ]
        if refs:
            org["endpoint"] = refs
        return org

    def endpoint_display(self, brand: Brand, endpoint_id: str) -> tuple[str | Absent | None, ...]:
        names = (p.name for p in brand.portals if endpoint_id in p.endpoints)
        portal_name = next((n for n in names if isinstance(n, str)), None)
        return (portal_name, self.endpoint_name(endpoint_id), brand.name)

    def endpoint(self, endpoint: BrandEndpoint) -> dict[str, JsonValue]:
        served = (
            self.served.get(endpoint.served_base_url)
            if endpoint.served_base_url is not None
            else None
        )
        if served is not None:
            versions: Sequence[str] = (FHIR_VERSION_CODES[served.fhir_version],)
            address = served.base_url
        else:
            versions = endpoint.fhir_versions
            address = endpoint.address or endpoint.served_base_url or ""
        resource: dict[str, JsonValue] = {"resourceType": "Endpoint", "id": endpoint.id}
        resource.update(_meta(endpoint.updated_at))
        if versions:
            resource["extension"] = [{"url": _VERSION_EXT, "valueCode": v} for v in versions]
        resource["status"] = endpoint.status.value
        resource["connectionType"] = dict(_CONNECTION)
        if endpoint.name is not None:
            resource["name"] = endpoint.name
        resource["contact"] = [{"system": "url", "value": u} for u in endpoint.configuration_urls]
        resource["payloadType"] = [{"coding": [dict(_PAYLOAD)]}]
        resource["address"] = address
        return resource


def _address(address: Address) -> dict[str, JsonValue]:
    out: dict[str, JsonValue] = {}
    if address.lines:
        out["line"] = list(address.lines)
    for key, value in (
        ("city", address.city),
        ("state", address.state),
        ("postalCode", address.postal_code),
        ("country", address.country),
    ):
        if value is not None:
            out[key] = value
    return out


def render_bundle(
    data: BrandData, bundle_id: str, *, served: Sequence[ServedEndpoint], base_url: str
) -> dict[str, JsonValue]:
    """Return the FHIR ``Bundle`` (type ``collection``) for ``bundle_id``.

    Args:
        data: The published view (see :func:`fracm.brands.rules.published_view`).
        bundle_id: The bundle to render; it must exist in ``data``.
        served: This deployment's FHIR endpoints; a served endpoint's address and FHIR version
            come from here (FR-018).
        base_url: ``brands.base_url``, for bundles without their own ``url``.

    Entries are brands then endpoints, each sorted by id; ``fullUrl`` is
    ``{resource_base}/{Type}/{id}`` and references are relative (research R3).
    """
    bundle = next(b for b in data.bundles if b.id == bundle_id)
    base = bundle.resource_base or bundle_url(bundle, base_url).removesuffix(".json")
    renderer = _Renderer(data, bundle_id, served)
    changed = format_instant(bundle.changed_at or EPOCH)
    entries: list[JsonValue] = [
        {"fullUrl": f"{base}/Organization/{b.id}", "resource": renderer.organization(b)}
        for _, b in sorted(renderer.brands.items())
    ]
    entries.extend(
        {"fullUrl": f"{base}/Endpoint/{e.id}", "resource": renderer.endpoint(e)}
        for _, e in sorted(renderer.endpoints.items())
    )
    return cast(
        "dict[str, JsonValue]",
        {
            "resourceType": "Bundle",
            "id": bundle.id,
            "meta": {"lastUpdated": changed},
            "type": "collection",
            "timestamp": changed,
            "entry": entries,
        },
    )
