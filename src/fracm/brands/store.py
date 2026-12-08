"""Where brand data lives: the replaceable ``BrandStore`` (FR-027; research R5).

A store keeps one revisioned snapshot of bundles, brands, endpoints and discovery links and
applies lists of changes atomically with compare-and-set on the revision. :func:`apply_changes`
is the reference semantics of a commit; the in-memory and SQL stores both use it, and an
integrator store may too.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Protocol, TypeAlias

from fracm.brands.errors import (
    BrandAlreadyExists,
    BrandNotFound,
    BrandVersionConflict,
    BundleNotEmpty,
)
from fracm.brands.model import Brand, BrandBundle, BrandData, BrandEndpoint, DiscoveryLink

if TYPE_CHECKING:
    from collections.abc import Sequence
    from datetime import datetime

__all__ = [
    "BrandChange",
    "BrandStore",
    "DeleteBrand",
    "DeleteBundle",
    "DeleteEndpoint",
    "DeleteLink",
    "PutBrand",
    "PutBundle",
    "PutEndpoint",
    "PutLink",
    "apply_changes",
]


@dataclass(frozen=True, slots=True)
class PutBundle:
    """Create (``expected_version`` None) or replace a bundle record."""

    bundle: BrandBundle
    expected_version: int | None = None


@dataclass(frozen=True, slots=True)
class DeleteBundle:
    """Delete an empty bundle."""

    bundle_id: str
    expected_version: int


@dataclass(frozen=True, slots=True)
class PutBrand:
    """Create (``expected_version`` None) or replace a brand."""

    brand: Brand
    expected_version: int | None = None


@dataclass(frozen=True, slots=True)
class DeleteBrand:
    """Delete a brand."""

    bundle_id: str
    brand_id: str
    expected_version: int


@dataclass(frozen=True, slots=True)
class PutEndpoint:
    """Create (``expected_version`` None) or replace an endpoint."""

    endpoint: BrandEndpoint
    expected_version: int | None = None


@dataclass(frozen=True, slots=True)
class DeleteEndpoint:
    """Delete an endpoint."""

    bundle_id: str
    endpoint_id: str
    expected_version: int


@dataclass(frozen=True, slots=True)
class PutLink:
    """Create (``expected_version`` None) or replace a served endpoint's discovery link."""

    link: DiscoveryLink
    expected_version: int | None = None


@dataclass(frozen=True, slots=True)
class DeleteLink:
    """Delete a discovery link."""

    fhir_base_url: str
    expected_version: int


BrandChange: TypeAlias = (
    PutBundle
    | DeleteBundle
    | PutBrand
    | DeleteBrand
    | PutEndpoint
    | DeleteEndpoint
    | PutLink
    | DeleteLink
)
"""One change of a :meth:`BrandStore.commit`."""


class BrandStore(Protocol):
    """Persistence of brand data; replaceable by integrators (FR-027).

    Obligations of every implementation, including integrator stores (FR-029, FR-003):

    - :meth:`revision` returns a different value after any change to the data :meth:`load`
      returns, whether it came through :meth:`commit` or directly in the backing storage. The
      publisher skips loading while the revision is unchanged, so a change without a new
      revision is never published.
    - Every change sets ``changed_at`` on each bundle it touches (data-model.md §4); it becomes
      ``Bundle.timestamp``.
    """

    async def revision(self) -> int:
        """Return the current revision; cheap, called before every check."""
        ...

    async def load(self) -> BrandData:
        """Return a consistent snapshot with its revision; tuples sorted by key."""
        ...

    async def commit(
        self, changes: Sequence[BrandChange], *, expected_revision: int, now: datetime
    ) -> int:
        """Apply ``changes`` atomically, all or nothing, as :func:`apply_changes` describes.

        Returns:
            The new revision.

        Raises:
            BrandStoreConflict: The revision is no longer ``expected_revision``.
            BrandVersionConflict: An entity is not at its ``expected_version``.
            BrandNotFound: A replaced or deleted entity, or a named bundle, does not exist.
            BrandAlreadyExists: A create named an existing id.
            BundleNotEmpty: A deleted bundle still has brands, endpoints or links.
        """
        ...


def _next_version(
    current: BrandBundle | Brand | BrandEndpoint | DiscoveryLink | None,
    expected: int | None,
    kind: str,
    key: str,
) -> int:
    """Return the version after a put, enforcing create/replace semantics."""
    if expected is None:
        if current is not None:
            raise BrandAlreadyExists(kind, key)
        return 1
    if current is None:
        raise BrandNotFound(kind, key)
    if current.version != expected:
        raise BrandVersionConflict(kind, key)
    return current.version + 1


def _check_delete(
    current: BrandBundle | Brand | BrandEndpoint | DiscoveryLink | None,
    expected: int,
    kind: str,
    key: str,
) -> None:
    if current is None:
        raise BrandNotFound(kind, key)
    if current.version != expected:
        raise BrandVersionConflict(kind, key)


class _Working:
    """Mutable copy of a snapshot while changes are applied."""

    def __init__(self, data: BrandData, now: datetime) -> None:
        self.now = now
        self.bundles = {b.id: b for b in data.bundles}
        self.brands = {(b.bundle_id, b.id): b for b in data.brands}
        self.endpoints = {(e.bundle_id, e.id): e for e in data.endpoints}
        self.links = {link.fhir_base_url: link for link in data.links}
        self.touched: set[str] = set()

    def need_bundle(self, bundle_id: str) -> None:
        if bundle_id not in self.bundles:
            raise BrandNotFound("bundle", bundle_id)

    def apply(self, change: BrandChange) -> None:
        match change:
            case PutBundle():
                self._put_bundle(change)
            case DeleteBundle():
                self._delete_bundle(change)
            case PutBrand():
                self._put_brand(change)
            case DeleteBrand():
                current = self.brands.get((change.bundle_id, change.brand_id))
                _check_delete(current, change.expected_version, "brand", change.brand_id)
                del self.brands[(change.bundle_id, change.brand_id)]
                self.touched.add(change.bundle_id)
            case PutEndpoint():
                self._put_endpoint(change)
            case DeleteEndpoint():
                found = self.endpoints.get((change.bundle_id, change.endpoint_id))
                _check_delete(found, change.expected_version, "endpoint", change.endpoint_id)
                del self.endpoints[(change.bundle_id, change.endpoint_id)]
                self.touched.add(change.bundle_id)
            case PutLink():
                self._put_link(change)
            case _:  # DeleteLink, the last member of the union
                link = self.links.get(change.fhir_base_url)
                _check_delete(link, change.expected_version, "link", change.fhir_base_url)
                assert link is not None  # noqa: S101 - checked above
                del self.links[change.fhir_base_url]
                self.touched.add(link.bundle_id)

    def _put_bundle(self, change: PutBundle) -> None:
        bundle = change.bundle
        current = self.bundles.get(bundle.id)
        version = _next_version(current, change.expected_version, "bundle", bundle.id)
        created = self.now if current is None else current.created_at
        self.bundles[bundle.id] = replace(
            bundle, version=version, created_at=created, updated_at=self.now
        )
        self.touched.add(bundle.id)

    def _delete_bundle(self, change: DeleteBundle) -> None:
        bundle_id = change.bundle_id
        _check_delete(self.bundles.get(bundle_id), change.expected_version, "bundle", bundle_id)
        if (
            any(k[0] == bundle_id for k in self.brands)
            or any(k[0] == bundle_id for k in self.endpoints)
            or any(link.bundle_id == bundle_id for link in self.links.values())
        ):
            raise BundleNotEmpty(bundle_id)
        del self.bundles[bundle_id]

    def _put_brand(self, change: PutBrand) -> None:
        brand = change.brand
        self.need_bundle(brand.bundle_id)
        key = (brand.bundle_id, brand.id)
        current = self.brands.get(key)
        version = _next_version(current, change.expected_version, "brand", brand.id)
        created = self.now if current is None else current.created_at
        self.brands[key] = replace(brand, version=version, created_at=created, updated_at=self.now)
        self.touched.add(brand.bundle_id)

    def _put_endpoint(self, change: PutEndpoint) -> None:
        endpoint = change.endpoint
        self.need_bundle(endpoint.bundle_id)
        key = (endpoint.bundle_id, endpoint.id)
        current = self.endpoints.get(key)
        version = _next_version(current, change.expected_version, "endpoint", endpoint.id)
        created = self.now if current is None else current.created_at
        self.endpoints[key] = replace(
            endpoint, version=version, created_at=created, updated_at=self.now
        )
        self.touched.add(endpoint.bundle_id)

    def _put_link(self, change: PutLink) -> None:
        link = change.link
        self.need_bundle(link.bundle_id)
        current = self.links.get(link.fhir_base_url)
        version = _next_version(current, change.expected_version, "link", link.fhir_base_url)
        self.links[link.fhir_base_url] = replace(link, version=version, updated_at=self.now)
        self.touched.add(link.bundle_id)
        if current is not None:
            self.touched.add(current.bundle_id)

    def result(self, revision: int) -> BrandData:
        for bundle_id in self.touched & self.bundles.keys():
            self.bundles[bundle_id] = replace(self.bundles[bundle_id], changed_at=self.now)
        return BrandData(
            revision=revision,
            bundles=tuple(self.bundles[k] for k in sorted(self.bundles)),
            brands=tuple(self.brands[k] for k in sorted(self.brands)),
            endpoints=tuple(self.endpoints[k] for k in sorted(self.endpoints)),
            links=tuple(self.links[k] for k in sorted(self.links)),
        )


def apply_changes(data: BrandData, changes: Sequence[BrandChange], now: datetime) -> BrandData:
    """Return ``data`` after ``changes``, at revision ``data.revision + 1`` (pure).

    Puts with ``expected_version`` None create (version 1, ``created_at = updated_at = now``);
    other puts replace an entity at exactly that version (version + 1, ``updated_at = now``).
    Every bundle a change touches gets ``changed_at = now``: brand and endpoint changes, the
    bundle record itself, and link changes naming it (data-model.md §4).

    Raises:
        BrandVersionConflict: An entity is not at its ``expected_version``.
        BrandNotFound: A replaced or deleted entity, or a named bundle, does not exist.
        BrandAlreadyExists: A create named an existing id.
        BundleNotEmpty: A deleted bundle still has brands, endpoints or links.
    """
    working = _Working(data, now)
    for change in changes:
        working.apply(change)
    return working.result(data.revision + 1)
