"""Publication: a pre-rendered, swap-on-success snapshot of every bundle (research R6, R7).

:class:`BrandPublisher` renders every bundle once per store revision into canonical JSON, gzip
bytes and a weak ``ETag``, and swaps the new snapshot in only when the data is valid. Invalid
data therefore never reaches readers (FR-028, SC-007): the previous snapshot stays, or, before
the first success, there is none and bundles answer 503.
"""

from __future__ import annotations

import gzip
import logging
from dataclasses import dataclass
from datetime import timedelta
from typing import TYPE_CHECKING

import anyio

from fracm.brands.codec import EPOCH
from fracm.brands.errors import BrandPublicationError
from fracm.brands.events import BrandPublicationFailed, BrandPublished, dispatch
from fracm.brands.model import Severity
from fracm.brands.render import render_bundle, serialise
from fracm.brands.rules import bundle_url, published_view, served_endpoints, validate
from fracm.storage.ports import SystemClock
from fracm.web.http_cache import weak_etag

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from datetime import datetime

    from fracm.brands.events import BrandEventListener
    from fracm.brands.model import BrandData, BrandIssue, Identifier
    from fracm.brands.store import BrandStore
    from fracm.config import AuthorizationServerSettings
    from fracm.storage.ports import Clock

__all__ = ["BrandPublisher", "PublishedBundle", "PublishedSnapshot"]

_log = logging.getLogger("fracm.brands")


@dataclass(frozen=True, slots=True)
class PublishedBundle:
    """One rendered bundle, ready to serve.

    Attributes:
        bundle_id: The bundle id.
        url: Its absolute address.
        body: The canonical FHIR JSON bytes.
        gzip_body: ``body`` compressed deterministically (``mtime=0``).
        etag: The weak ``ETag`` of ``body``.
        timestamp: ``Bundle.timestamp``.
    """

    bundle_id: str
    url: str
    body: bytes
    gzip_body: bytes
    etag: str
    timestamp: datetime


@dataclass(frozen=True, slots=True)
class PublishedSnapshot:
    """Everything published from one valid store revision.

    Attributes:
        generation: Increases by one with every publication (1 is the first).
        revision: The store revision it was built from.
        bundles: The rendered bundles by id.
        links: Discovery links by FHIR base URL: ``(bundle URL, identifier)``.
        warnings: Rule warnings of the published data.
    """

    generation: int
    revision: int
    bundles: Mapping[str, PublishedBundle]
    links: Mapping[str, tuple[str, Identifier | None]]
    warnings: tuple[BrandIssue, ...] = ()


class BrandPublisher:
    """Builds and holds the published brand snapshot (research R6).

    Args:
        settings: The server settings; ``settings.brands`` must be enabled with a ``base_url``.
        store: Where brand data lives.
        events: Receive :class:`~fracm.brands.events.BrandPublished` and
            :class:`~fracm.brands.events.BrandPublicationFailed`.
        clock: The time source for :meth:`maybe_refresh` (tests use a fixed clock).
    """

    def __init__(
        self,
        *,
        settings: AuthorizationServerSettings,
        store: BrandStore,
        events: Sequence[BrandEventListener] = (),
        clock: Clock | None = None,
    ) -> None:
        if settings.brands.base_url is None:
            msg = "BrandPublisher requires settings.brands.base_url"
            raise ValueError(msg)
        self.settings = settings
        self.base_url = settings.brands.base_url
        self.served = served_endpoints(settings.endpoints)
        self._store = store
        self._events = tuple(events)
        self._clock = clock or SystemClock()
        self._snapshot: PublishedSnapshot | None = None
        self._failure: tuple[BrandIssue, ...] = ()
        self._checked_revision: int | None = None
        self._last_check: datetime | None = None
        self._refresh_lock = anyio.Lock()
        self._check_lock = anyio.Lock()

    @property
    def snapshot(self) -> PublishedSnapshot:
        """Return the current snapshot.

        Raises:
            BrandPublicationError: Before the first valid publication.
        """
        if self._snapshot is None:
            raise BrandPublicationError(self._failure)
        return self._snapshot

    @property
    def max_age(self) -> int:
        """Return the ``Cache-Control`` max-age of bundle responses."""
        brands = self.settings.brands
        return self.settings.discovery_max_age if brands.max_age is None else brands.max_age

    async def refresh(self, *, force: bool = False) -> bool:
        """Publish the store's current data if its revision changed (or when ``force``).

        Returns:
            True when a new snapshot was published. False when nothing changed, or when the
            data is invalid: the previous snapshot then stays (or none, before the first
            success) and :class:`~fracm.brands.events.BrandPublicationFailed` is emitted.
        """
        async with self._refresh_lock:
            revision = await self._store.revision()
            if not force and revision == self._checked_revision:
                return False
            data = await self._store.load()
            self._checked_revision = data.revision
            issues = validate(
                data,
                served=self.served,
                published_statuses=self.settings.brands.published_statuses,
                base_url=self.base_url,
                allow_http_loopback=self.settings.allow_http_loopback,
            )
            errors = tuple(i for i in issues if i.severity is Severity.ERROR)
            if errors:
                await self._failed(errors)
                return False
            warnings = tuple(i for i in issues if i.severity is Severity.WARNING)
            self._snapshot = self._render(data, warnings)
            self._failure = ()
        await dispatch(
            self._events,
            BrandPublished(self._snapshot.generation, tuple(self._snapshot.bundles)),
        )
        return True

    async def _failed(self, errors: tuple[BrandIssue, ...]) -> None:
        self._failure = errors
        codes = sorted({f"{i.code} at {i.path}" for i in errors})
        if self._snapshot is None:
            _log.error("brand data is invalid; no bundle is published: %s", "; ".join(codes))
        else:
            _log.warning("brand data is invalid; the last bundles stay: %s", "; ".join(codes))
        await dispatch(self._events, BrandPublicationFailed(errors))

    def _render(self, data: BrandData, warnings: tuple[BrandIssue, ...]) -> PublishedSnapshot:
        statuses = self.settings.brands.published_statuses
        view = published_view(data, statuses)
        bundles: dict[str, PublishedBundle] = {}
        for bundle in view.bundles:
            body = serialise(
                render_bundle(view, bundle.id, served=self.served, base_url=self.base_url)
            )
            bundles[bundle.id] = PublishedBundle(
                bundle_id=bundle.id,
                url=bundle_url(bundle, self.base_url),
                body=body,
                gzip_body=gzip.compress(body, mtime=0),
                etag=weak_etag(body),
                timestamp=bundle.changed_at or EPOCH,
            )
        links = {
            link.fhir_base_url: (bundles[link.bundle_id].url, link.identifier)
            for link in view.links
        }
        generation = 1 if self._snapshot is None else self._snapshot.generation + 1
        return PublishedSnapshot(generation, data.revision, bundles, links, warnings)

    async def maybe_refresh(self) -> None:
        """Call :meth:`refresh` at most once per ``brands.revision_check_interval``.

        Called before serving a bundle or a discovery document, so every process reflects a
        change within that interval (FR-029). Concurrent callers share one check (single
        flight). A store failure is logged and the current snapshot keeps being served.
        """
        interval = self.settings.brands.revision_check_interval
        if self._fresh(interval):
            return
        async with self._check_lock:
            if self._fresh(interval):
                return
            self._last_check = self._clock.now()
            try:
                await self.refresh()
            except Exception:
                _log.exception("brand store check failed; serving the current bundles")

    def _fresh(self, interval: timedelta) -> bool:
        if self._last_check is None or interval <= timedelta(0):
            return False
        return self._clock.now() - self._last_check < interval

    async def refresh_forever(self) -> None:
        """Run :meth:`refresh` every ``brands.refresh_interval``; failures are logged, not fatal.

        A fallback for processes that serve no requests and for integrator stores changed
        directly (FR-029).
        """
        while True:
            await anyio.sleep(self.settings.brands.refresh_interval.total_seconds())
            try:
                await self.refresh()
            except Exception:
                _log.exception("periodic brand refresh failed")
