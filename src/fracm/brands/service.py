"""Administrative brand operations and seeding (FR-027, FR-027a, FR-028; research R11, R12).

Every write loads the snapshot, applies the change in memory, validates the result as a whole
(FR-028), commits with compare-and-set on the store revision (retrying up to three times when
another write got there first), publishes, and emits
:class:`~fracm.brands.events.BrandDataChanged`. Nothing invalid is ever stored.
"""

from __future__ import annotations

import json
import logging
from typing import TYPE_CHECKING, Final, Literal

from fracm.brands.codec import seed_from_json, to_json
from fracm.brands.errors import (
    BrandAlreadyExists,
    BrandIfMatchRequired,
    BrandNotFound,
    BrandStoreConflict,
    BrandValidationError,
)
from fracm.brands.events import BrandDataChanged, dispatch
from fracm.brands.model import Severity
from fracm.brands.render import render_bundle
from fracm.brands.rules import published_view, validate
from fracm.brands.store import (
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
from fracm.storage.ports import SystemClock

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from pydantic import JsonValue

    from fracm.brands.codec import BrandSeedData
    from fracm.brands.events import BrandEventListener
    from fracm.brands.model import (
        Brand,
        BrandBundle,
        BrandData,
        BrandEndpoint,
        BrandIssue,
        DiscoveryLink,
    )
    from fracm.brands.publisher import BrandPublisher
    from fracm.brands.store import BrandChange, BrandStore
    from fracm.config import BrandSeed
    from fracm.storage.ports import Clock

__all__ = ["BrandService"]

_log = logging.getLogger("fracm.brands")
_ATTEMPTS: Final = 4  # the first try plus three retries on a concurrent change

_Kind = Literal["bundle", "brand", "endpoint", "link"]


def _canonical(entity: BrandBundle | Brand | BrandEndpoint | DiscoveryLink) -> str:
    return json.dumps(to_json(entity), sort_keys=True, separators=(",", ":"))


class BrandService:
    """Manages bundles, brands, endpoints and discovery links (framework-free).

    Args:
        publisher: Publishes after every write, so the next request sees it (FR-029).
        store: Where brand data lives.
        events: Receive :class:`~fracm.brands.events.BrandDataChanged`.
        clock: The time source for ``created_at``, ``updated_at`` and ``changed_at``.
    """

    def __init__(
        self,
        *,
        publisher: BrandPublisher,
        store: BrandStore,
        events: Sequence[BrandEventListener] = (),
        clock: Clock | None = None,
    ) -> None:
        self.publisher = publisher
        self._store = store
        self._events = tuple(events)
        self._clock = clock or SystemClock()

    # ------------------------------------------------------------------ seeding
    async def seed_if_empty(self, seed: BrandSeed | None) -> bool:
        """Load ``seed`` into the store if it holds no bundles (clarification Q2).

        Once the store holds data it is the single source of truth: the seed is ignored, and
        one WARNING is logged when it differs from the stored data (no values are logged).

        Returns:
            True when the seed was committed.
        """
        if seed is None:
            return False
        decoded = seed_from_json(seed.model_dump(mode="json"))
        data = await self._store.load()
        if not data.bundles:
            changes: list[BrandChange] = [
                *(PutBundle(b) for b in decoded.bundles),
                *(PutBrand(b) for b in decoded.brands),
                *(PutEndpoint(e) for e in decoded.endpoints),
                *(PutLink(link) for link in decoded.links),
            ]
            try:
                await self._store.commit(
                    changes, expected_revision=data.revision, now=self._clock.now()
                )
            except BrandStoreConflict:
                # Another process seeded first; its data is the source of truth now.
                return False
            return True
        if _differs(decoded, data):
            _log.warning("brand seed ignored: store already holds brand data")
        return False

    # ------------------------------------------------------------------ reads
    async def data(self) -> BrandData:
        """Return the stored snapshot."""
        return await self._store.load()

    async def list_bundles(self) -> list[BrandBundle]:
        """Return every bundle, sorted by id."""
        return list((await self._store.load()).bundles)

    async def get_bundle(self, bundle_id: str) -> BrandBundle:
        """Return one bundle.

        Raises:
            BrandNotFound: There is no such bundle.
        """
        return _bundle(await self._store.load(), bundle_id)

    async def list_brands(self, bundle_id: str) -> list[Brand]:
        """Return the bundle's brands, sorted by id.

        Raises:
            BrandNotFound: There is no such bundle.
        """
        data = await self._store.load()
        _bundle(data, bundle_id)
        return [b for b in data.brands if b.bundle_id == bundle_id]

    async def get_brand(self, bundle_id: str, brand_id: str) -> Brand:
        """Return one brand.

        Raises:
            BrandNotFound: There is no such bundle or brand.
        """
        return _brand(await self._store.load(), bundle_id, brand_id)

    async def list_endpoints(self, bundle_id: str) -> list[BrandEndpoint]:
        """Return the bundle's endpoints, sorted by id.

        Raises:
            BrandNotFound: There is no such bundle.
        """
        data = await self._store.load()
        _bundle(data, bundle_id)
        return [e for e in data.endpoints if e.bundle_id == bundle_id]

    async def get_endpoint(self, bundle_id: str, endpoint_id: str) -> BrandEndpoint:
        """Return one endpoint.

        Raises:
            BrandNotFound: There is no such bundle or endpoint.
        """
        return _endpoint(await self._store.load(), bundle_id, endpoint_id)

    async def list_links(self) -> list[DiscoveryLink]:
        """Return every discovery link, sorted by FHIR base URL."""
        return list((await self._store.load()).links)

    async def get_link(self, fhir_base_url: str) -> DiscoveryLink:
        """Return one discovery link.

        Raises:
            BrandNotFound: There is no link for that FHIR base URL.
        """
        return _link(await self._store.load(), fhir_base_url)

    async def preview(self, bundle_id: str) -> tuple[dict[str, JsonValue], list[BrandIssue]]:
        """Return the bundle as it is rendered from the stored data, and the warnings.

        Raises:
            BrandNotFound: There is no such bundle.
        """
        data = await self._store.load()
        _bundle(data, bundle_id)
        publisher = self.publisher
        view = published_view(data, publisher.settings.brands.published_statuses)
        rendered = render_bundle(
            view, bundle_id, served=publisher.served, base_url=publisher.base_url
        )
        warnings = [i for i in self._validate(data) if i.severity is Severity.WARNING]
        return rendered, warnings

    # ------------------------------------------------------------------ writes
    async def put_bundle(
        self,
        bundle: BrandBundle,
        *,
        expected_version: int | None,
        admin: str | None = None,
        create_only: bool = False,
    ) -> BrandBundle:
        """Create (``expected_version`` None) or replace a bundle record.

        Raises:
            BrandIfMatchRequired: The bundle exists and no version was given.
            BrandAlreadyExists: ``create_only`` and the bundle exists.
            BrandVersionConflict: The bundle is not at ``expected_version``.
            BrandValidationError: The result breaks a rule; nothing is stored.
        """

        def change(data: BrandData) -> BrandChange:
            exists = any(b.id == bundle.id for b in data.bundles)
            _check_create("bundle", bundle.id, exists, expected_version, create_only=create_only)
            return PutBundle(bundle, expected_version)

        after = await self._write(change)
        await self._changed("bundle", bundle.id, bundle.id, expected_version, admin)
        return _bundle(after, bundle.id)

    async def delete_bundle(
        self, bundle_id: str, *, expected_version: int, admin: str | None = None
    ) -> None:
        """Delete an empty bundle.

        Raises:
            BrandNotFound: There is no such bundle.
            BrandVersionConflict: The bundle is not at ``expected_version``.
            BundleNotEmpty: The bundle still has brands, endpoints or links.
        """
        await self._write(lambda _: DeleteBundle(bundle_id, expected_version))
        await self._changed("bundle", bundle_id, bundle_id, "deleted", admin)

    async def put_brand(
        self,
        brand: Brand,
        *,
        expected_version: int | None,
        admin: str | None = None,
        create_only: bool = False,
    ) -> Brand:
        """Create (``expected_version`` None) or replace a brand (portals included).

        Raises:
            BrandNotFound: The bundle does not exist.
            BrandIfMatchRequired: The brand exists and no version was given.
            BrandAlreadyExists: ``create_only`` and the brand exists.
            BrandVersionConflict: The brand is not at ``expected_version``.
            BrandValidationError: The result breaks a rule; nothing is stored.
        """

        def change(data: BrandData) -> BrandChange:
            _bundle(data, brand.bundle_id)
            exists = any((b.bundle_id, b.id) == (brand.bundle_id, brand.id) for b in data.brands)
            _check_create("brand", brand.id, exists, expected_version, create_only=create_only)
            return PutBrand(brand, expected_version)

        after = await self._write(change)
        await self._changed("brand", brand.bundle_id, brand.id, expected_version, admin)
        return _brand(after, brand.bundle_id, brand.id)

    async def delete_brand(
        self, bundle_id: str, brand_id: str, *, expected_version: int, admin: str | None = None
    ) -> None:
        """Delete a brand.

        Raises:
            BrandNotFound: There is no such brand.
            BrandVersionConflict: The brand is not at ``expected_version``.
            BrandValidationError: Others still reference it (for example as ``part_of``).
        """
        await self._write(lambda _: DeleteBrand(bundle_id, brand_id, expected_version))
        await self._changed("brand", bundle_id, brand_id, "deleted", admin)

    async def put_endpoint(
        self,
        endpoint: BrandEndpoint,
        *,
        expected_version: int | None,
        admin: str | None = None,
        create_only: bool = False,
    ) -> BrandEndpoint:
        """Create (``expected_version`` None) or replace an endpoint.

        Raises:
            BrandNotFound: The bundle does not exist.
            BrandIfMatchRequired: The endpoint exists and no version was given.
            BrandAlreadyExists: ``create_only`` and the endpoint exists.
            BrandVersionConflict: The endpoint is not at ``expected_version``.
            BrandValidationError: The result breaks a rule; nothing is stored.
        """

        def change(data: BrandData) -> BrandChange:
            _bundle(data, endpoint.bundle_id)
            key = (endpoint.bundle_id, endpoint.id)
            exists = any((e.bundle_id, e.id) == key for e in data.endpoints)
            _check_create(
                "endpoint", endpoint.id, exists, expected_version, create_only=create_only
            )
            return PutEndpoint(endpoint, expected_version)

        after = await self._write(change)
        await self._changed("endpoint", endpoint.bundle_id, endpoint.id, expected_version, admin)
        return _endpoint(after, endpoint.bundle_id, endpoint.id)

    async def delete_endpoint(
        self, bundle_id: str, endpoint_id: str, *, expected_version: int, admin: str | None = None
    ) -> None:
        """Delete an endpoint.

        Raises:
            BrandNotFound: There is no such endpoint.
            BrandVersionConflict: The endpoint is not at ``expected_version``.
            BrandValidationError: A portal or a discovery link still uses it.
        """
        await self._write(lambda _: DeleteEndpoint(bundle_id, endpoint_id, expected_version))
        await self._changed("endpoint", bundle_id, endpoint_id, "deleted", admin)

    async def put_link(
        self, link: DiscoveryLink, *, expected_version: int | None, admin: str | None = None
    ) -> DiscoveryLink:
        """Create (``expected_version`` None) or replace a served endpoint's discovery link.

        Raises:
            BrandNotFound: The bundle does not exist.
            BrandIfMatchRequired: The link exists and no version was given.
            BrandVersionConflict: The link is not at ``expected_version``.
            BrandValidationError: The result breaks a rule; nothing is stored.
        """

        def change(data: BrandData) -> BrandChange:
            _bundle(data, link.bundle_id)
            exists = any(x.fhir_base_url == link.fhir_base_url for x in data.links)
            _check_create("link", link.fhir_base_url, exists, expected_version, create_only=False)
            return PutLink(link, expected_version)

        after = await self._write(change)
        await self._changed("link", link.bundle_id, link.fhir_base_url, expected_version, admin)
        return _link(after, link.fhir_base_url)

    async def delete_link(
        self, fhir_base_url: str, *, expected_version: int, admin: str | None = None
    ) -> None:
        """Delete a discovery link.

        Raises:
            BrandNotFound: There is no such link.
            BrandVersionConflict: The link is not at ``expected_version``.
        """
        link = _link(await self._store.load(), fhir_base_url)
        await self._write(lambda _: DeleteLink(fhir_base_url, expected_version))
        await self._changed("link", link.bundle_id, fhir_base_url, "deleted", admin)

    # ------------------------------------------------------------------ internals
    def _validate(self, data: BrandData) -> list[BrandIssue]:
        publisher = self.publisher
        return validate(
            data,
            served=publisher.served,
            published_statuses=publisher.settings.brands.published_statuses,
            base_url=publisher.base_url,
            allow_http_loopback=publisher.settings.allow_http_loopback,
        )

    async def _write(self, change_for: Callable[[BrandData], BrandChange]) -> BrandData:
        for _ in range(_ATTEMPTS):
            data = await self._store.load()
            change = change_for(data)
            now = self._clock.now()
            after = apply_changes(data, [change], now)
            errors = [i for i in self._validate(after) if i.severity is Severity.ERROR]
            if errors:
                raise BrandValidationError(errors)
            try:
                await self._store.commit([change], expected_revision=data.revision, now=now)
            except BrandStoreConflict:
                continue
            await self.publisher.refresh(force=True)
            return after
        raise BrandStoreConflict

    async def _changed(
        self,
        kind: _Kind,
        bundle_id: str,
        entity_id: str,
        expected: int | Literal["deleted"] | None,
        admin: str | None,
    ) -> None:
        if expected == "deleted":
            action: Literal["created", "updated", "deleted"] = "deleted"
        else:
            action = "created" if expected is None else "updated"
        await dispatch(self._events, BrandDataChanged(kind, bundle_id, entity_id, action, admin))


def _check_create(
    kind: str, entity_id: str, exists: bool, expected: int | None, *, create_only: bool
) -> None:
    if expected is not None or not exists:
        return
    if create_only:
        raise BrandAlreadyExists(kind, entity_id)
    raise BrandIfMatchRequired(kind, entity_id)


def _bundle(data: BrandData, bundle_id: str) -> BrandBundle:
    found = next((b for b in data.bundles if b.id == bundle_id), None)
    if found is None:
        raise BrandNotFound("bundle", bundle_id)
    return found


def _brand(data: BrandData, bundle_id: str, brand_id: str) -> Brand:
    _bundle(data, bundle_id)
    found = next((b for b in data.brands if (b.bundle_id, b.id) == (bundle_id, brand_id)), None)
    if found is None:
        raise BrandNotFound("brand", brand_id)
    return found


def _endpoint(data: BrandData, bundle_id: str, endpoint_id: str) -> BrandEndpoint:
    _bundle(data, bundle_id)
    key = (bundle_id, endpoint_id)
    found = next((e for e in data.endpoints if (e.bundle_id, e.id) == key), None)
    if found is None:
        raise BrandNotFound("endpoint", endpoint_id)
    return found


def _link(data: BrandData, fhir_base_url: str) -> DiscoveryLink:
    found = next((x for x in data.links if x.fhir_base_url == fhir_base_url), None)
    if found is None:
        raise BrandNotFound("link", fhir_base_url)
    return found


def _differs(seed: BrandSeedData, data: BrandData) -> bool:
    stored = {
        **{("bundle", b.id): _canonical(b) for b in data.bundles},
        **{("brand", f"{b.bundle_id}/{b.id}"): _canonical(b) for b in data.brands},
        **{("endpoint", f"{e.bundle_id}/{e.id}"): _canonical(e) for e in data.endpoints},
        **{("link", x.fhir_base_url): _canonical(x) for x in data.links},
    }
    wanted = {
        **{("bundle", b.id): _canonical(b) for b in seed.bundles},
        **{("brand", f"{b.bundle_id}/{b.id}"): _canonical(b) for b in seed.brands},
        **{("endpoint", f"{e.bundle_id}/{e.id}"): _canonical(e) for e in seed.endpoints},
        **{("link", x.fhir_base_url): _canonical(x) for x in seed.links},
    }
    return any(stored.get(key) != value for key, value in wanted.items())
