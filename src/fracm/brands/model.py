"""Entities and value objects of user-access brands (brands.html; data-model.md §1).

Everything here is a frozen dataclass or a ``StrEnum`` without behaviour beyond derived values.
Constraints are documented on each field and reported by :mod:`fracm.brands.rules` (and the
codec); constructors do not enforce them, so that invalid data can be described and reported.

Example:
    >>> brand = Brand(
    ...     bundle_id="good-health",
    ...     id="gh",
    ...     name="Good Health",
    ...     website="https://www.goodhealth.example.org",
    ...     portals=(Portal(endpoints=("gh-r4",)),),
    ...     extra_endpoints=("gh-r5", "gh-r4"),
    ... )
    >>> brand.endpoint_ids
    ('gh-r4', 'gh-r5')
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from datetime import datetime

__all__ = [
    "Absent",
    "Address",
    "Brand",
    "BrandBundle",
    "BrandCategory",
    "BrandData",
    "BrandEndpoint",
    "BrandIssue",
    "BrandStatus",
    "DataAbsentReason",
    "DiscoveryLink",
    "EndpointStatus",
    "Identifier",
    "Logo",
    "Portal",
    "Severity",
]


class BrandStatus(StrEnum):
    """Status of a brand; published as ``Organization.active``."""

    ACTIVE = "active"
    INACTIVE = "inactive"


class EndpointStatus(StrEnum):
    """``Endpoint.status`` (the six FHIR R4 codes)."""

    ACTIVE = "active"
    SUSPENDED = "suspended"
    ERROR = "error"
    OFF = "off"
    ENTERED_IN_ERROR = "entered-in-error"
    TEST = "test"


_CATEGORY_DISPLAY: Final = {
    "prov": "Healthcare Provider",
    "ins": "Insurance Company",
    "laboratory": "Laboratory",
    "imaging": "Imaging Center",
    "pharmacy": "Pharmacy",
    "health-information-network": "Health Information Network",
    "health-data-aggregator": "Health Data Aggregator",
}


class BrandCategory(StrEnum):
    """A code of the ``user-access-category`` value set (required binding, brands.html)."""

    PROVIDER = "prov"
    INSURANCE = "ins"
    LABORATORY = "laboratory"
    IMAGING = "imaging"
    PHARMACY = "pharmacy"
    NETWORK = "health-information-network"
    AGGREGATOR = "health-data-aggregator"

    @property
    def display(self) -> str:
        """Return the value set's display text for the code."""
        return _CATEGORY_DISPLAY[self.value]


class DataAbsentReason(StrEnum):
    """The only data-absent reasons brands.html allows (FR-030)."""

    ASKED_UNKNOWN = "asked-unknown"
    ASKED_DECLINED = "asked-declined"


class Severity(StrEnum):
    """Severity of a :class:`BrandIssue`: errors block, warnings are reported."""

    ERROR = "error"
    WARNING = "warning"


@dataclass(frozen=True, slots=True)
class BrandIssue:
    """One rule result (data-model.md §3).

    Attributes:
        code: The stable rule code, for example ``identifier-duplicate``.
        path: A JSON pointer into the admin and seed representation.
        message: A fixed explanation that never contains brand values.
        severity: Error or warning.
    """

    code: str
    path: str
    message: str
    severity: Severity = Severity.ERROR


@dataclass(frozen=True, slots=True)
class Absent:
    """A value recorded as unknown or declined (rendered as a data-absent reason)."""

    reason: DataAbsentReason


@dataclass(frozen=True, slots=True)
class Identifier:
    """A brand identifier: ``value`` required, ``system`` optional (absolute URI)."""

    value: str
    system: str | None = None


@dataclass(frozen=True, slots=True)
class Address:
    """A brand address. There is no ``use`` field, so ``home`` can never be published.

    Attributes:
        lines: Street lines.
        city: City.
        state: State or region.
        postal_code: Postal code.
        country: ISO 3166-1 alpha-2 code (SHOULD; other values give a warning).
    """

    lines: tuple[str, ...] = ()
    city: str | None = None
    state: str | None = None
    postal_code: str | None = None
    country: str | None = None


@dataclass(frozen=True, slots=True)
class Logo:
    """A logo URL (https, or ``data:image/svg+xml`` / ``data:image/png``) and its license."""

    url: str
    license_url: str | None = None


@dataclass(frozen=True, slots=True)
class Portal:
    """A patient portal of a brand (the ``organization-portal`` extension).

    Attributes:
        endpoints: Endpoint ids in the same bundle; at least one, no duplicates.
        name: 1-200 chars, or a data-absent reason.
        description: Markdown, at most 4000 chars.
        url: An https URL, or a data-absent reason.
        logo: The portal logo.
    """

    endpoints: tuple[str, ...]
    name: str | Absent | None = None
    description: str | None = None
    url: str | Absent | None = None
    logo: Logo | None = None


@dataclass(frozen=True, slots=True)
class Brand:
    """A User Access Brand (an Organization as the public knows it).

    Attributes:
        bundle_id: The bundle the brand belongs to.
        id: FHIR id (letters, digits, ``-`` and ``.``, 1-64 chars), unique per bundle.
        name: 1-500 chars.
        website: An https URL, or a data-absent reason.
        status: Published as ``Organization.active``.
        aliases: Former or other names; each non-empty, no duplicates.
        identifiers: ``value`` required, ``system`` optional; no duplicate pairs.
        addresses: Addresses (no ``home`` use exists).
        categories: Codes of the user-access category value set, no duplicates.
        logo: The brand logo and its license.
        related_bundles: Other Brand Bundles (https URLs).
        part_of: A parent brand id in the same bundle.
        portals: The brand's patient portals.
        extra_endpoints: Endpoint ids listed in ``Organization.endpoint`` beyond the portals'.
        version: Incremented by the store on every change.
        created_at: Set by the store.
        updated_at: Set by the store; published as ``meta.lastUpdated``.
    """

    bundle_id: str
    id: str
    name: str
    website: str | Absent
    status: BrandStatus = BrandStatus.ACTIVE
    aliases: tuple[str, ...] = ()
    identifiers: tuple[Identifier, ...] = ()
    addresses: tuple[Address, ...] = ()
    categories: tuple[BrandCategory, ...] = ()
    logo: Logo | None = None
    related_bundles: tuple[str, ...] = ()
    part_of: str | None = None
    portals: tuple[Portal, ...] = ()
    extra_endpoints: tuple[str, ...] = ()
    version: int = 0
    created_at: datetime | None = None
    updated_at: datetime | None = None

    @property
    def endpoint_ids(self) -> tuple[str, ...]:
        """Return the derived ``Organization.endpoint`` ids.

        They are the ordered union of every portal's endpoints and ``extra_endpoints``,
        de-duplicated, so uab-1 holds by construction (research R8).
        """
        ordered = [e for p in self.portals for e in p.endpoints] + list(self.extra_endpoints)
        return tuple(dict.fromkeys(ordered))


@dataclass(frozen=True, slots=True)
class BrandEndpoint:
    """A User Access Endpoint: a FHIR base URL offering user access.

    Attributes:
        bundle_id: The bundle the endpoint belongs to.
        id: FHIR id, unique per bundle.
        configuration_urls: At least one https URL where developers configure access.
        status: ``Endpoint.status``.
        served_base_url: A FHIR base URL of this deployment; its address and FHIR version are
            taken from settings (FR-018).
        address: Required iff ``served_base_url`` is None; https; must not equal a served base.
        fhir_versions: Required (at least one) iff external; each ``major.minor.patch``.
        name: A fallback name, at most 500 chars.
        version: Incremented by the store on every change.
        created_at: Set by the store.
        updated_at: Set by the store; published as ``meta.lastUpdated``.
    """

    bundle_id: str
    id: str
    configuration_urls: tuple[str, ...]
    status: EndpointStatus = EndpointStatus.ACTIVE
    served_base_url: str | None = None
    address: str | None = None
    fhir_versions: tuple[str, ...] = ()
    name: str | None = None
    version: int = 0
    created_at: datetime | None = None
    updated_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class BrandBundle:
    """A Brand Bundle: one health data provider's published collection.

    Attributes:
        id: ``^[a-z0-9][a-z0-9-]{0,63}$``, unique; also the default URL slug.
        name: 1-200 chars; an admin label, not rendered.
        url: The absolute address; None means ``{brands.base_url}/{id}.json``.
        resource_base: The ``fullUrl`` prefix; None means the bundle URL without ``.json``.
        changed_at: Set by the store on every commit touching the bundle (``Bundle.timestamp``).
        version: Incremented by the store on every change to this record.
        created_at: Set by the store.
        updated_at: Set by the store.
    """

    id: str
    name: str
    url: str | None = None
    resource_base: str | None = None
    changed_at: datetime | None = None
    version: int = 0
    created_at: datetime | None = None
    updated_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class DiscoveryLink:
    """The primary brand of a served FHIR endpoint (its discovery ``user_access_brand_*``).

    Attributes:
        fhir_base_url: A configured FHIR base URL (normalised); the key.
        bundle_id: The bundle discovery points to.
        identifier: The primary brand identifier; required when the bundle has more than one
            published brand.
        version: Incremented by the store on every change.
        updated_at: Set by the store.
    """

    fhir_base_url: str
    bundle_id: str
    identifier: Identifier | None = None
    version: int = 0
    updated_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class BrandData:
    """A store snapshot: tuples sorted by key. The publisher and validator read only this.

    Attributes:
        revision: The store revision the snapshot was read at.
        bundles: Sorted by id.
        brands: Sorted by (bundle id, id).
        endpoints: Sorted by (bundle id, id).
        links: Sorted by FHIR base URL.
    """

    revision: int
    bundles: tuple[BrandBundle, ...] = ()
    brands: tuple[Brand, ...] = ()
    endpoints: tuple[BrandEndpoint, ...] = ()
    links: tuple[DiscoveryLink, ...] = ()
