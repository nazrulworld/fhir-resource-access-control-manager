r"""Publish a SMART User Access Brands Bundle with fracm (feature 008, docs/guides/brands.md).

Run it::

    uv run uvicorn examples.brands_server:app --port 8000

Then::

    curl -s localhost:8000/brands/good-health.json
    curl -s localhost:8000/fhir/r4/.well-known/smart-configuration

The bundle is public (CORS, weak ETag, gzip). Discovery's ``user_access_brand_bundle`` and
``user_access_brand_identifier`` are derived from the published bundle. Brand data lives in an
in-memory store here; use :class:`fracm.db.SqlBrandStore` in production.

From a release download (``fracm-examples-X.Y.Z.zip``), run ``uv sync --locked`` in
the unpacked folder, then the same commands with ``brands_server:app`` instead of
``examples.brands_server:app``.
"""

from __future__ import annotations

import os
from contextlib import asynccontextmanager
from typing import TYPE_CHECKING

from fastapi import FastAPI

from fracm.brands import BrandPublisher, BrandService, InMemoryBrandStore, brand_bundle_router
from fracm.config import (
    AuthorizationServerSettings,
    BrandSeed,
    BrandSettings,
    FhirEndpointSettings,
)
from fracm.discovery import discovery_router

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator

BASE = os.environ.get("FRACM_PUBLIC_URL", "http://localhost:8000")

# docs: start seed
SEED = {
    "bundles": [
        {
            "id": "good-health",
            "name": "Good Health system",
            "brands": [
                {
                    "id": "gh",
                    "name": "Good Health",
                    "identifiers": [
                        {"system": "urn:ietf:rfc:3986", "value": "https://goodhealth.example.org"}
                    ],
                    "website": "https://www.goodhealth.example.org",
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
                    "served_base_url": f"{BASE}/fhir/r4",
                    "name": "Good Health FHIR R4",
                    "configuration_urls": ["https://developer.goodhealth.example.org"],
                }
            ],
        }
    ],
    "links": [
        {
            "fhir_base_url": f"{BASE}/fhir/r4",
            "bundle_id": "good-health",
            "identifier": {
                "system": "urn:ietf:rfc:3986",
                "value": "https://goodhealth.example.org",
            },
        }
    ],
}
# docs: end seed

# docs: start settings
settings = AuthorizationServerSettings(
    token_endpoint=f"{BASE}/token",
    capabilities=frozenset({"client-public"}),
    allow_http_loopback=True,  # local demo only; the IG requires TLS
    endpoints=(FhirEndpointSettings(base_url=f"{BASE}/fhir/r4"),),
    brands=BrandSettings(
        enabled=True, base_url=f"{BASE}/brands", seed=BrandSeed.model_validate(SEED)
    ),
)
# docs: end settings

# docs: start services
store = InMemoryBrandStore()
publisher = BrandPublisher(settings=settings, store=store)
brands = BrandService(publisher=publisher, store=store)
# docs: end services


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncGenerator[None]:
    """Seed the empty store once, then publish."""
    await brands.seed_if_empty(settings.brands.seed)
    await publisher.refresh()
    yield


# docs: start app
app = FastAPI(title="fracm brands example", lifespan=lifespan)
app.include_router(discovery_router(settings, brands=publisher))
app.include_router(brand_bundle_router(publisher))
# docs: end app
