"""Admin and seed JSON ⇄ brand model (contracts/admin-api.md "Representations").

The admin API, the settings seed and the SQL ``document`` column all use these shapes. Decoding
collects every problem before raising one :class:`~fracm.brands.errors.BrandDataError`; each
issue has a JSON-pointer ``path`` and a code: ``json-invalid`` for shape errors,
``category-unknown`` for a category outside the value set, ``absent-reason-invalid`` for a
data-absent reason other than ``asked-unknown``/``asked-declined`` or on an element that does
not allow one, and ``website-missing`` for a brand without a website.

Example:
    >>> brand = brand_from_json(
    ...     {"id": "gh", "name": "Good Health", "website": {"absent": "asked-declined"}},
    ...     "good-health",
    ... )
    >>> brand.website
    Absent(reason=<DataAbsentReason.ASKED_DECLINED: 'asked-declined'>)
    >>> to_json(brand)["website"]
    {'absent': 'asked-declined'}
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Final, TypeVar, cast

from fracm.brands.errors import BrandDataError
from fracm.brands.model import (
    Absent,
    Address,
    Brand,
    BrandBundle,
    BrandCategory,
    BrandData,
    BrandEndpoint,
    BrandIssue,
    BrandStatus,
    DataAbsentReason,
    DiscoveryLink,
    EndpointStatus,
    Identifier,
    Logo,
    Portal,
)
from fracm.config.settings import normalize_base_url

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from pydantic import JsonValue

__all__ = [
    "EPOCH",
    "BrandSeedData",
    "brand_from_json",
    "bundle_from_json",
    "endpoint_from_json",
    "json_pointer",
    "link_from_json",
    "seed_from_json",
    "to_json",
]

EPOCH: Final = datetime(1970, 1, 1, tzinfo=UTC)
"""The change time given to seed data that has not been stored yet."""

_T = TypeVar("_T")
_E = TypeVar("_E", BrandStatus, EndpointStatus)

_BUNDLE_FIELDS: Final = frozenset({"id", "name", "url", "resource_base"})
_BRAND_FIELDS: Final = frozenset(
    {
        "id",
        "status",
        "name",
        "aliases",
        "identifiers",
        "website",
        "addresses",
        "categories",
        "logo",
        "related_bundles",
        "part_of",
        "portals",
        "extra_endpoints",
    }
)
_ENDPOINT_FIELDS: Final = frozenset(
    {
        "id",
        "status",
        "served_base_url",
        "address",
        "fhir_versions",
        "name",
        "configuration_urls",
    }
)
_LINK_FIELDS: Final = frozenset({"fhir_base_url", "bundle_id", "identifier"})
_PORTAL_FIELDS: Final = frozenset({"name", "description", "url", "logo", "endpoints"})
_ADDRESS_FIELDS: Final = frozenset({"lines", "city", "state", "postal_code", "country"})
_LOGO_FIELDS: Final = frozenset({"url", "license_url"})
_IDENTIFIER_FIELDS: Final = frozenset({"system", "value"})


def json_pointer(*parts: str | int) -> str:
    """Return an RFC 6901 JSON pointer made of ``parts`` (``~`` and ``/`` escaped)."""
    return "".join("/" + str(p).replace("~", "~0").replace("/", "~1") for p in parts)


class _Reader:
    """Collects issues while decoding; every accessor returns a usable default on error."""

    def __init__(self) -> None:
        self.issues: list[BrandIssue] = []

    def fail(self, path: str, message: str, code: str = "json-invalid") -> None:
        self.issues.append(BrandIssue(code, path or "/", message))

    def check(self) -> None:
        if self.issues:
            raise BrandDataError(self.issues)

    def obj(
        self,
        value: object,
        path: str,
        allowed: frozenset[str],
        required: frozenset[str] = frozenset(),
    ) -> dict[str, object]:
        if not isinstance(value, dict):
            self.fail(path, "expected a JSON object")
            return {}
        data = cast("dict[str, object]", value)
        for key in sorted(k for k in data if k not in allowed):
            self.fail(path + json_pointer(key), "unknown field")
        for key in sorted(required - data.keys()):
            self.fail(path + json_pointer(key), "required field is missing")
        return data

    def text(
        self,
        data: Mapping[str, object],
        key: str,
        path: str,
        *,
        max_len: int | None = None,
        min_len: int = 0,
    ) -> str | None:
        value = data.get(key)
        here = path + json_pointer(key)
        if value is None:
            return None
        if isinstance(value, dict) and "absent" in value:
            self.fail(here, "a data-absent reason is not allowed here", "absent-reason-invalid")
            return None
        if not isinstance(value, str):
            self.fail(here, "expected a string")
            return None
        if len(value) < min_len or (max_len is not None and len(value) > max_len):
            self.fail(here, "the string is empty or too long")
        return value

    def text_or_absent(
        self, data: Mapping[str, object], key: str, path: str, *, max_len: int | None = None
    ) -> str | Absent | None:
        value = data.get(key)
        if isinstance(value, dict):
            return self.absent(cast("dict[str, object]", value), path + json_pointer(key))
        return self.text(data, key, path, max_len=max_len, min_len=1)

    def absent(self, value: dict[str, object], path: str) -> Absent | None:
        reason = value.get("absent")
        if set(value) != {"absent"} or reason not in {r.value for r in DataAbsentReason}:
            self.fail(
                path,
                "only asked-unknown and asked-declined data-absent reasons are allowed",
                "absent-reason-invalid",
            )
            return None
        return Absent(DataAbsentReason(reason))

    def items(
        self,
        data: Mapping[str, object],
        key: str,
        path: str,
        read: Callable[[object, str], _T | None],
        *,
        unique: bool = True,
    ) -> tuple[_T, ...]:
        value = data.get(key)
        here = path + json_pointer(key)
        if value is None:
            return ()
        if not isinstance(value, list):
            self.fail(here, "expected a JSON array")
            return ()
        found: list[_T] = []
        for index, item in enumerate(cast("list[object]", value)):
            parsed = read(item, here + json_pointer(index))
            if parsed is None:
                continue
            if unique and parsed in found:
                self.fail(here + json_pointer(index), "duplicate item")
                continue
            found.append(parsed)
        return tuple(found)

    def string_item(self, value: object, path: str) -> str | None:
        if not isinstance(value, str) or not value:
            self.fail(path, "expected a non-empty string")
            return None
        return value

    def enum(
        self, data: Mapping[str, object], key: str, path: str, kind: type[_E], default: _E
    ) -> _E:
        value = data.get(key)
        if value is None:
            return default
        if value not in {m.value for m in kind}:
            self.fail(path + json_pointer(key), f"expected one of {[m.value for m in kind]}")
            return default
        return kind(value)

    def logo(self, data: Mapping[str, object], key: str, path: str) -> Logo | None:
        value = data.get(key)
        if value is None:
            return None
        here = path + json_pointer(key)
        logo = self.obj(value, here, _LOGO_FIELDS, frozenset({"url"}))
        url = self.text(logo, "url", here, min_len=1)
        license_url = self.text(logo, "license_url", here)
        return None if url is None else Logo(url, license_url)

    def identifier(self, value: object, path: str) -> Identifier | None:
        data = self.obj(value, path, _IDENTIFIER_FIELDS, frozenset({"value"}))
        ident = self.text(data, "value", path, min_len=1)
        system = self.text(data, "system", path, min_len=1)
        return None if ident is None else Identifier(ident, system)

    def address(self, value: object, path: str) -> Address | None:
        data = self.obj(value, path, _ADDRESS_FIELDS)
        return Address(
            lines=self.items(data, "lines", path, self.string_item, unique=False),
            city=self.text(data, "city", path, min_len=1),
            state=self.text(data, "state", path, min_len=1),
            postal_code=self.text(data, "postal_code", path, min_len=1),
            country=self.text(data, "country", path, min_len=1),
        )

    def category(self, value: object, path: str) -> BrandCategory | None:
        if value not in {c.value for c in BrandCategory}:
            self.fail(path, "not a user-access-category code", "category-unknown")
            return None
        return BrandCategory(value)

    def portal(self, value: object, path: str) -> Portal | None:
        data = self.obj(value, path, _PORTAL_FIELDS, frozenset({"endpoints"}))
        return Portal(
            endpoints=self.items(data, "endpoints", path, self.string_item),
            name=self.text_or_absent(data, "name", path, max_len=200),
            description=self.text(data, "description", path, max_len=4000),
            url=self.text_or_absent(data, "url", path),
            logo=self.logo(data, "logo", path),
        )

    def required_id(self, data: Mapping[str, object], key: str, path: str) -> str:
        return self.text(data, key, path) or ""


def bundle_from_json(obj: object, *, path: str = "") -> BrandBundle:
    """Decode a ``BrandBundleIn`` (extra keys rejected).

    Raises:
        BrandDataError: With every shape problem.
    """
    reader = _Reader()
    bundle = _bundle(reader, obj, path, _BUNDLE_FIELDS)
    reader.check()
    return bundle


def _bundle(reader: _Reader, obj: object, path: str, allowed: frozenset[str]) -> BrandBundle:
    data = reader.obj(obj, path, allowed, frozenset({"id", "name"}))
    return BrandBundle(
        id=reader.required_id(data, "id", path),
        name=reader.text(data, "name", path, min_len=1, max_len=200) or "",
        url=reader.text(data, "url", path, min_len=1),
        resource_base=reader.text(data, "resource_base", path, min_len=1),
    )


def brand_from_json(obj: object, bundle_id: str, *, path: str = "") -> Brand:
    """Decode a ``BrandIn`` belonging to ``bundle_id``.

    Raises:
        BrandDataError: With every shape problem.
    """
    reader = _Reader()
    brand = _brand(reader, obj, bundle_id, path)
    reader.check()
    return brand


def _brand(reader: _Reader, obj: object, bundle_id: str, path: str) -> Brand:
    data = reader.obj(obj, path, _BRAND_FIELDS, frozenset({"id", "name"}))
    website = reader.text_or_absent(data, "website", path)
    if website is None and not any(i.path.startswith(path + "/website") for i in reader.issues):
        reader.fail(
            path + "/website", "a brand needs a website or a data-absent reason", "website-missing"
        )
    return Brand(
        bundle_id=bundle_id,
        id=reader.required_id(data, "id", path),
        name=reader.text(data, "name", path, max_len=500) or "",
        website=website if website is not None else "",
        status=reader.enum(data, "status", path, BrandStatus, BrandStatus.ACTIVE),
        aliases=reader.items(data, "aliases", path, reader.string_item),
        identifiers=reader.items(data, "identifiers", path, reader.identifier),
        addresses=reader.items(data, "addresses", path, reader.address, unique=False),
        categories=reader.items(data, "categories", path, reader.category),
        logo=reader.logo(data, "logo", path),
        related_bundles=reader.items(data, "related_bundles", path, reader.string_item),
        part_of=reader.text(data, "part_of", path, min_len=1),
        portals=reader.items(data, "portals", path, reader.portal, unique=False),
        extra_endpoints=reader.items(data, "extra_endpoints", path, reader.string_item),
    )


def endpoint_from_json(obj: object, bundle_id: str, *, path: str = "") -> BrandEndpoint:
    """Decode an ``EndpointIn`` belonging to ``bundle_id``.

    Raises:
        BrandDataError: With every shape problem.
    """
    reader = _Reader()
    endpoint = _endpoint(reader, obj, bundle_id, path)
    reader.check()
    return endpoint


def _endpoint(reader: _Reader, obj: object, bundle_id: str, path: str) -> BrandEndpoint:
    data = reader.obj(obj, path, _ENDPOINT_FIELDS, frozenset({"id"}))
    served = reader.text(data, "served_base_url", path, min_len=1)
    return BrandEndpoint(
        bundle_id=bundle_id,
        id=reader.required_id(data, "id", path),
        configuration_urls=reader.items(data, "configuration_urls", path, reader.string_item),
        status=reader.enum(data, "status", path, EndpointStatus, EndpointStatus.ACTIVE),
        served_base_url=None if served is None else normalize_base_url(served),
        address=reader.text(data, "address", path, min_len=1),
        fhir_versions=reader.items(data, "fhir_versions", path, reader.string_item),
        name=reader.text(data, "name", path, min_len=1, max_len=500),
    )


def link_from_json(obj: object, *, path: str = "") -> DiscoveryLink:
    """Decode a ``LinkIn``.

    Raises:
        BrandDataError: With every shape problem.
    """
    reader = _Reader()
    link = _link(reader, obj, path)
    reader.check()
    return link


def _link(reader: _Reader, obj: object, path: str) -> DiscoveryLink:
    data = reader.obj(obj, path, _LINK_FIELDS, frozenset({"fhir_base_url", "bundle_id"}))
    raw = data.get("identifier")
    identifier = None if raw is None else reader.identifier(raw, path + "/identifier")
    return DiscoveryLink(
        fhir_base_url=normalize_base_url(reader.required_id(data, "fhir_base_url", path)),
        bundle_id=reader.required_id(data, "bundle_id", path),
        identifier=identifier,
    )


@dataclass(frozen=True, slots=True)
class BrandSeedData:
    """A decoded settings seed (``brands.seed``): every entity, not yet stored."""

    bundles: tuple[BrandBundle, ...]
    brands: tuple[Brand, ...]
    endpoints: tuple[BrandEndpoint, ...]
    links: tuple[DiscoveryLink, ...]

    def as_data(self) -> BrandData:
        """Return the seed as an unstored snapshot (revision 0, changed at the epoch)."""
        return BrandData(
            revision=0,
            bundles=tuple(
                sorted(
                    (replace(b, changed_at=EPOCH) for b in self.bundles),
                    key=lambda b: b.id,
                )
            ),
            brands=tuple(sorted(self.brands, key=lambda b: (b.bundle_id, b.id))),
            endpoints=tuple(sorted(self.endpoints, key=lambda e: (e.bundle_id, e.id))),
            links=tuple(sorted(self.links, key=lambda link: link.fhir_base_url)),
        )


def _key(data: Mapping[str, object], key: str, index: int) -> str | int:
    value = data.get(key)
    return value if isinstance(value, str) and value else index


def seed_from_json(obj: object) -> BrandSeedData:
    """Decode a seed ``{"bundles": [...], "links": [...]}`` (contracts/admin-api.md).

    Each bundle is a ``BrandBundleIn`` with ``brands`` (``BrandIn``) and ``endpoints``
    (``EndpointIn``). Paths use ids where they are present, for example
    ``/bundles/good-health/brands/gh/portals/0``.

    Raises:
        BrandDataError: With every shape problem.
    """
    reader = _Reader()
    root = reader.obj(obj, "", frozenset({"bundles", "links"}))
    bundles: list[BrandBundle] = []
    brands: list[Brand] = []
    endpoints: list[BrandEndpoint] = []
    for i, raw in enumerate(_list(reader, root, "bundles")):
        data = _as_dict(raw)
        path = json_pointer("bundles", _key(data, "id", i))
        bundle = _bundle(reader, raw, path, _BUNDLE_FIELDS | {"brands", "endpoints"})
        bundles.append(bundle)
        for j, item in enumerate(_list(reader, data, "brands", path)):
            key = _key(_as_dict(item), "id", j)
            brands.append(_brand(reader, item, bundle.id, path + json_pointer("brands", key)))
        for j, item in enumerate(_list(reader, data, "endpoints", path)):
            key = _key(_as_dict(item), "id", j)
            endpoints.append(
                _endpoint(reader, item, bundle.id, path + json_pointer("endpoints", key))
            )
    links = [
        _link(reader, item, json_pointer("links", _key(_as_dict(item), "fhir_base_url", i)))
        for i, item in enumerate(_list(reader, root, "links"))
    ]
    reader.check()
    return BrandSeedData(tuple(bundles), tuple(brands), tuple(endpoints), tuple(links))


def _as_dict(value: object) -> dict[str, object]:
    return cast("dict[str, object]", value) if isinstance(value, dict) else {}


def _list(reader: _Reader, data: Mapping[str, object], key: str, path: str = "") -> list[object]:
    value = data.get(key)
    if value is None:
        return []
    if not isinstance(value, list):
        reader.fail(path + json_pointer(key), "expected a JSON array")
        return []
    return cast("list[object]", value)


# --------------------------------------------------------------------------- encoding


def _absent_or(value: str | Absent | None) -> JsonValue:
    if isinstance(value, Absent):
        return {"absent": value.reason.value}
    return value


def _logo(logo: Logo | None) -> JsonValue:
    return None if logo is None else {"url": logo.url, "license_url": logo.license_url}


def _identifier(identifier: Identifier) -> dict[str, JsonValue]:
    return {"system": identifier.system, "value": identifier.value}


def to_json(entity: BrandBundle | Brand | BrandEndpoint | DiscoveryLink) -> dict[str, JsonValue]:
    """Encode an entity in its ``*In`` admin shape (without version and timestamps)."""
    if isinstance(entity, BrandBundle):
        return {
            "id": entity.id,
            "name": entity.name,
            "url": entity.url,
            "resource_base": entity.resource_base,
        }
    if isinstance(entity, Brand):
        return _brand_json(entity)
    if isinstance(entity, BrandEndpoint):
        return {
            "id": entity.id,
            "status": entity.status.value,
            "served_base_url": entity.served_base_url,
            "address": entity.address,
            "fhir_versions": list(entity.fhir_versions),
            "name": entity.name,
            "configuration_urls": list(entity.configuration_urls),
        }
    return {
        "fhir_base_url": entity.fhir_base_url,
        "bundle_id": entity.bundle_id,
        "identifier": None if entity.identifier is None else _identifier(entity.identifier),
    }


def _brand_json(brand: Brand) -> dict[str, JsonValue]:
    return {
        "id": brand.id,
        "status": brand.status.value,
        "name": brand.name,
        "aliases": list(brand.aliases),
        "identifiers": [_identifier(i) for i in brand.identifiers],
        "website": _absent_or(brand.website),
        "addresses": [
            {
                "lines": list(a.lines),
                "city": a.city,
                "state": a.state,
                "postal_code": a.postal_code,
                "country": a.country,
            }
            for a in brand.addresses
        ],
        "categories": [c.value for c in brand.categories],
        "logo": _logo(brand.logo),
        "related_bundles": list(brand.related_bundles),
        "part_of": brand.part_of,
        "portals": [
            {
                "name": _absent_or(p.name),
                "description": p.description,
                "url": _absent_or(p.url),
                "logo": _logo(p.logo),
                "endpoints": list(p.endpoints),
            }
            for p in brand.portals
        ],
        "extra_endpoints": list(brand.extra_endpoints),
    }
