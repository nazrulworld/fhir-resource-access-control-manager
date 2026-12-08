"""SMART user-access brands (SMART App Launch v2.2.0 brands.html, STU; feature 008).

A publisher describes its brands (organizations as the public knows them), their patient
portals and the FHIR endpoints behind them once, and fracm serves a public User Access Brands
Bundle for each health data provider. Each served FHIR endpoint's discovery document links to
its bundle and names its primary brand, always consistent with what is published.

- :class:`BrandStore` keeps the data (:class:`InMemoryBrandStore`,
  :class:`fracm.db.SqlBrandStore`, or an integrator's own store).
- :class:`BrandService` changes it, validating every change as a whole (FR-028).
- :class:`BrandPublisher` renders valid snapshots; :func:`brand_bundle_router` serves them.
- :func:`validate` and :func:`render_bundle` work without HTTP (FR-032).

User-access brands are STU in SMART v2.2.0, not experimental.
"""

from __future__ import annotations

from fracm.brands.codec import (
    BrandSeedData,
    brand_from_json,
    bundle_from_json,
    endpoint_from_json,
    link_from_json,
    seed_from_json,
    to_json,
)
from fracm.brands.errors import (
    BrandAlreadyExists,
    BrandDataError,
    BrandError,
    BrandIfMatchRequired,
    BrandNotFound,
    BrandPublicationError,
    BrandStoreConflict,
    BrandValidationError,
    BrandVersionConflict,
    BundleNotEmpty,
)
from fracm.brands.events import (
    BrandDataChanged,
    BrandEvent,
    BrandEventListener,
    BrandPublicationFailed,
    BrandPublished,
)
from fracm.brands.memory import InMemoryBrandStore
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
    Severity,
)
from fracm.brands.publisher import BrandPublisher, PublishedBundle, PublishedSnapshot
from fracm.brands.render import FHIR_VERSION_CODES, render_bundle, serialise
from fracm.brands.router import brand_bundle_route, brand_bundle_router
from fracm.brands.rules import (
    ServedEndpoint,
    bundle_url,
    published_view,
    served_endpoints,
    validate,
)
from fracm.brands.service import BrandService
from fracm.brands.store import (
    BrandChange,
    BrandStore,
    DeleteBrand,
    DeleteBundle,
    DeleteEndpoint,
    DeleteLink,
    PutBrand,
    PutBundle,
    PutEndpoint,
    PutLink,
    apply_changes,
)

__all__ = [
    "FHIR_VERSION_CODES",
    "Absent",
    "Address",
    "Brand",
    "BrandAlreadyExists",
    "BrandBundle",
    "BrandCategory",
    "BrandChange",
    "BrandData",
    "BrandDataChanged",
    "BrandDataError",
    "BrandEndpoint",
    "BrandError",
    "BrandEvent",
    "BrandEventListener",
    "BrandIfMatchRequired",
    "BrandIssue",
    "BrandNotFound",
    "BrandPublicationError",
    "BrandPublicationFailed",
    "BrandPublished",
    "BrandPublisher",
    "BrandSeedData",
    "BrandService",
    "BrandStatus",
    "BrandStore",
    "BrandStoreConflict",
    "BrandValidationError",
    "BrandVersionConflict",
    "BundleNotEmpty",
    "DataAbsentReason",
    "DeleteBrand",
    "DeleteBundle",
    "DeleteEndpoint",
    "DeleteLink",
    "DiscoveryLink",
    "EndpointStatus",
    "Identifier",
    "InMemoryBrandStore",
    "Logo",
    "Portal",
    "PublishedBundle",
    "PublishedSnapshot",
    "PutBrand",
    "PutBundle",
    "PutEndpoint",
    "PutLink",
    "ServedEndpoint",
    "Severity",
    "apply_changes",
    "brand_bundle_route",
    "brand_bundle_router",
    "brand_from_json",
    "bundle_from_json",
    "bundle_url",
    "endpoint_from_json",
    "link_from_json",
    "published_view",
    "render_bundle",
    "seed_from_json",
    "serialise",
    "served_endpoints",
    "to_json",
    "validate",
]
