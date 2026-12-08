"""FastAPI routes serving the SMART configuration document (FR-001, FR-002, FR-009).

Each endpoint's document is serialised once, when the router is built, so serving a request
does no per-request work beyond comparing an ETag.
"""

from __future__ import annotations

import hashlib
import json
from typing import TYPE_CHECKING, Final

from fastapi import APIRouter, Request, Response

from fracm.brands.errors import BrandPublicationError
from fracm.discovery.document import build_smart_configuration
from fracm.web.http_cache import CORS_PUBLIC_HEADERS, etag_matches

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from fracm.brands.model import Identifier
    from fracm.brands.publisher import BrandPublisher
    from fracm.config import AuthorizationServerSettings, FhirEndpointSettings

__all__ = ["WELL_KNOWN_PATH", "discovery_router"]

WELL_KNOWN_PATH: Final = "/.well-known/smart-configuration"
"""Path of the SMART configuration document, relative to each FHIR base URL."""

_CORS_HEADERS: Final = CORS_PUBLIC_HEADERS


class _Document:
    """One endpoint's serialised document, rebuilt once per brand publication (R9)."""

    def __init__(
        self,
        settings: AuthorizationServerSettings,
        endpoint: FhirEndpointSettings,
        brands: BrandPublisher | None,
    ) -> None:
        self.settings = settings
        self.endpoint = endpoint
        self.brands = brands
        self.headers = {
            **_CORS_HEADERS,
            "Cache-Control": f"public, max-age={settings.discovery_max_age}",
        }
        self.generation: int | None = None
        self.body, self.etag = self.build(None)

    def build(self, link: tuple[str, Identifier | None] | None) -> tuple[bytes, str]:
        document = build_smart_configuration(self.settings, self.endpoint, brand_link=link)
        body = json.dumps(document, separators=(",", ":"), ensure_ascii=False).encode()
        return body, '"' + hashlib.sha256(body).hexdigest() + '"'

    async def current(self) -> tuple[bytes, str]:
        if self.brands is None:
            return self.body, self.etag
        await self.brands.maybe_refresh()
        try:
            snapshot = self.brands.snapshot
        except BrandPublicationError:
            generation, link = 0, None
        else:
            generation = snapshot.generation
            link = snapshot.links.get(self.endpoint.base_url)
        if generation != self.generation:
            self.body, self.etag = self.build(link)
            self.generation = generation
        return self.body, self.etag

    async def __call__(self, request: Request) -> Response:
        """Serve the document, or 304 when ``If-None-Match`` matches."""
        body, etag = await self.current()
        headers = {**self.headers, "ETag": etag}
        if etag_matches(request.headers.get("if-none-match"), etag):
            return Response(status_code=304, headers=headers)
        return Response(content=body, media_type="application/json", headers=headers)


def _route(document: _Document) -> Callable[[Request], Awaitable[Response]]:
    async def smart_configuration(request: Request) -> Response:
        """Return the SMART configuration document as JSON, whatever the Accept header."""
        return await document(request)

    return smart_configuration


async def _preflight() -> Response:
    """Answer a CORS preflight for the discovery document."""
    return Response(
        status_code=204,
        headers={
            **_CORS_HEADERS,
            "Access-Control-Allow-Methods": "GET",
            "Access-Control-Allow-Headers": "Accept, If-None-Match",
            "Access-Control-Max-Age": "86400",
        },
    )


def discovery_router(
    settings: AuthorizationServerSettings,
    *,
    path_prefix: str = "",
    brands: BrandPublisher | None = None,
) -> APIRouter:
    """Return a router serving ``{base path}/.well-known/smart-configuration`` per endpoint.

    Args:
        settings: The validated server settings.
        path_prefix: A prefix to put before each endpoint's base path, for example when the
            FHIR server itself is mounted under ``/api``. Use it instead of an
            ``include_router`` prefix when the base URLs already contain the full public path
            and the application is mounted below it.
        brands: The brand publisher (feature 008). Linked endpoints then advertise the
            published bundle URL and primary brand identifier; each request first lets the
            publisher check for changes, and a document is rebuilt once per publication.

    Returns:
        A router with one GET and one OPTIONS route per configured FHIR endpoint. Responses
        carry ``Cache-Control: public, max-age=<discovery_max_age>``, a strong ``ETag``
        (``If-None-Match`` gives 304) and ``Access-Control-Allow-Origin: *``.
    """
    router = APIRouter(tags=["SMART discovery"])
    for endpoint in settings.endpoints:
        path = path_prefix.rstrip("/") + endpoint.path + WELL_KNOWN_PATH
        router.add_api_route(
            path,
            _route(_Document(settings, endpoint, brands)),
            methods=["GET"],
            summary="SMART configuration",
            response_class=Response,
            responses={200: {"content": {"application/json": {}}}, 304: {}},
        )
        router.add_api_route(
            path, _preflight, methods=["OPTIONS"], include_in_schema=False, response_class=Response
        )
    return router
