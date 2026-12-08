"""Shared fixtures for user-access brand tests (feature 008, T005)."""

from __future__ import annotations

import copy
import json
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, TypeVar

from fracm.brands import (
    Brand,
    BrandBundle,
    BrandData,
    BrandEndpoint,
    BrandPublisher,
    BrandService,
    DiscoveryLink,
    Identifier,
    InMemoryBrandStore,
    Portal,
    ServedEndpoint,
)
from fracm.config import AuthorizationServerSettings, FhirEndpointSettings
from fracm.fhir import FhirVersion

if TYPE_CHECKING:
    from collections.abc import Sequence

    from fracm.brands import BrandEvent, BrandStore

_T = TypeVar("_T")
AUTH: Final = "https://ehr.example.org"
FHIR_R4: Final = "https://ehr.example.org/fhir/r4"
FHIR_R5: Final = "https://ehr.example.org/fhir/r5"
BASE: Final = "https://ehr.example.org/brands"
GH_URL: Final = f"{BASE}/good-health.json"
GH_ID: Final = Identifier("https://goodhealth.example.org", "urn:ietf:rfc:3986")
WHEN: Final = datetime(2026, 12, 4, 10, 0, tzinfo=UTC)
ACTIVE: Final = frozenset({"active"})
SERVED: Final = (
    ServedEndpoint(FHIR_R4, FhirVersion.R4),
    ServedEndpoint(FHIR_R5, FhirVersion.R5),
)
FIXTURES: Final = Path(__file__).resolve().parents[1] / "conformance" / "fixtures" / "brands"


class FrozenClock:
    """A clock that only moves when told to."""

    def __init__(self, now: datetime = WHEN) -> None:
        self.current = now

    def now(self) -> datetime:
        return self.current

    def advance(self, seconds: float) -> None:
        self.current += timedelta(seconds=seconds)


def good_health_seed() -> dict[str, Any]:
    """Return the seed of contracts/http-behaviour.md §1 (one brand, portal and R4 endpoint)."""
    return {
        "bundles": [
            {
                "id": "good-health",
                "name": "Good Health system",
                "brands": [
                    {
                        "id": "gh",
                        "name": "Good Health",
                        "identifiers": [
                            {
                                "system": "urn:ietf:rfc:3986",
                                "value": "https://goodhealth.example.org",
                            }
                        ],
                        "website": "https://www.goodhealth.example.org",
                        "addresses": [{"city": "Aarhus", "country": "DK"}],
                        "categories": ["prov"],
                        "logo": {"url": "https://goodhealth.example.org/logo.svg"},
                        "portals": [
                            {
                                "name": "Good Health MyChart",
                                "url": "https://my.goodhealth.example.org",
                                "endpoints": ["gh-r4"],
                            }
                        ],
                    }
                ],
                "endpoints": [
                    {
                        "id": "gh-r4",
                        "served_base_url": FHIR_R4,
                        "name": "Good Health FHIR R4",
                        "configuration_urls": ["https://developer.goodhealth.example.org"],
                    }
                ],
            }
        ],
        "links": [
            {
                "fhir_base_url": FHIR_R4,
                "bundle_id": "good-health",
                "identifier": {
                    "system": "urn:ietf:rfc:3986",
                    "value": "https://goodhealth.example.org",
                },
            }
        ],
    }


def example2_seed() -> dict[str, Any]:
    """Return IG example 2 in the seed representation (fixture file)."""
    data: dict[str, Any] = json.loads((FIXTURES / "example2_seed.json").read_text(encoding="utf-8"))
    return data


def brand_settings(
    *,
    seed: object = None,
    endpoints: Sequence[Any] | None = None,
    **brands: object,
) -> AuthorizationServerSettings:
    """Return settings with brands enabled at :data:`BASE` and endpoints R4 (and R5).

    ``seed`` defaults to :func:`good_health_seed`; pass ``{}`` for none.
    """
    brand_data: dict[str, object] = {
        "enabled": True,
        "base_url": BASE,
        "seed": good_health_seed() if seed is None else (seed or None),
    }
    brand_data.update(brands)
    return AuthorizationServerSettings.model_validate(
        {
            "token_endpoint": f"{AUTH}/token",
            "issuer": AUTH,
            "jwks_uri": f"{AUTH}/jwks",
            "authorization_endpoint": f"{AUTH}/authorize",
            "capabilities": {"client-public", "launch-standalone"},
            "endpoints": endpoints
            or [
                FhirEndpointSettings(base_url=FHIR_R4),
                FhirEndpointSettings(base_url=FHIR_R5, fhir_version=FhirVersion.R5),
            ],
            "brands": brand_data,
        }
    )


def a_bundle(bundle_id: str = "good-health", **overrides: Any) -> BrandBundle:
    bundle = BrandBundle(bundle_id, "Good Health system", changed_at=WHEN)
    return replace(bundle, **overrides)


def a_brand(brand_id: str = "gh", bundle_id: str = "good-health", **overrides: Any) -> Brand:
    brand = Brand(
        bundle_id=bundle_id,
        id=brand_id,
        name="Good Health",
        website="https://www.goodhealth.example.org",
        identifiers=(GH_ID,),
        portals=(Portal(("gh-r4",), name="Good Health MyChart"),),
    )
    return replace(brand, **overrides)


def an_endpoint(
    endpoint_id: str = "gh-r4", bundle_id: str = "good-health", **overrides: Any
) -> BrandEndpoint:
    endpoint = BrandEndpoint(
        bundle_id=bundle_id,
        id=endpoint_id,
        configuration_urls=("https://developer.goodhealth.example.org",),
        served_base_url=FHIR_R4,
        name="Good Health FHIR R4",
    )
    return replace(endpoint, **overrides)


def a_link(
    fhir_base_url: str = FHIR_R4, bundle_id: str = "good-health", **overrides: Any
) -> DiscoveryLink:
    return replace(DiscoveryLink(fhir_base_url, bundle_id, GH_ID), **overrides)


def brand_data(
    *entities: BrandBundle | Brand | BrandEndpoint | DiscoveryLink, revision: int = 1
) -> BrandData:
    """Return a snapshot holding ``entities`` (defaults: one valid good-health bundle)."""
    if not entities:
        entities = (a_bundle(), a_brand(), an_endpoint(), a_link())
    return BrandData(
        revision=revision,
        bundles=tuple(e for e in entities if isinstance(e, BrandBundle)),
        brands=tuple(e for e in entities if isinstance(e, Brand)),
        endpoints=tuple(e for e in entities if isinstance(e, BrandEndpoint)),
        links=tuple(e for e in entities if isinstance(e, DiscoveryLink)),
    )


def deep(value: _T) -> _T:
    """Return a deep copy (to mutate seed data safely)."""
    return copy.deepcopy(value)


@dataclass
class Recorder:
    """A brand event listener that records every event."""

    events: list[BrandEvent] = field(default_factory=list["BrandEvent"])

    async def __call__(self, event: BrandEvent) -> None:
        self.events.append(event)


@dataclass
class BrandWorld:
    """A publisher and service over one store, with a frozen clock and recorded events."""

    settings: AuthorizationServerSettings = field(default_factory=brand_settings)
    store: BrandStore = field(default_factory=InMemoryBrandStore)
    clock: FrozenClock = field(default_factory=FrozenClock)
    recorder: Recorder = field(default_factory=Recorder)
    publisher: BrandPublisher = field(init=False)
    service: BrandService = field(init=False)

    def __post_init__(self) -> None:
        self.publisher = BrandPublisher(
            settings=self.settings, store=self.store, events=[self.recorder], clock=self.clock
        )
        self.service = BrandService(
            publisher=self.publisher, store=self.store, events=[self.recorder], clock=self.clock
        )

    async def seeded(self) -> BrandWorld:
        """Seed from the settings and publish."""
        await self.service.seed_if_empty(self.settings.brands.seed)
        await self.publisher.refresh()
        return self


async def reset_brand_tables(engine: object) -> None:
    """Empty the ``fracm_brand_*`` tables and reset the revision row (PostgreSQL tests)."""
    from sqlalchemy import delete, update  # noqa: PLC0415
    from sqlalchemy.ext.asyncio import AsyncEngine  # noqa: PLC0415

    from fracm.db import tables  # noqa: PLC0415

    assert isinstance(engine, AsyncEngine)
    async with engine.begin() as c:
        for table in (tables.brand_link, tables.brand, tables.brand_endpoint, tables.brand_bundle):
            await c.execute(delete(table))
        await c.execute(update(tables.brand_state).values(revision=0, changed_at=WHEN))
