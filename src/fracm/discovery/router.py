"""FastAPI routes serving the SMART configuration document (FR-001, FR-002, FR-009).

Each endpoint's document is serialised once, when the router is built, so serving a request
does no per-request work beyond comparing an ETag.
"""

from __future__ import annotations

import hashlib
import json
from typing import TYPE_CHECKING, Final

from fastapi import APIRouter, Request, Response

from fracm.discovery.document import build_smart_configuration

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from fracm.config import AuthorizationServerSettings

__all__ = ["WELL_KNOWN_PATH", "discovery_router"]

WELL_KNOWN_PATH: Final = "/.well-known/smart-configuration"
"""Path of the SMART configuration document, relative to each FHIR base URL."""

_CORS_HEADERS: Final = {
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Expose-Headers": "ETag",
}


def _etag_matches(header: str | None, etag: str) -> bool:
    """Return True if an ``If-None-Match`` header matches ``etag`` (RFC 9110 §13.1.2)."""
    if header is None:
        return False
    candidates = {item.strip().removeprefix("W/") for item in header.split(",")}
    return "*" in candidates or etag in candidates


def _document_endpoint(
    body: bytes, etag: str, cache_control: str
) -> Callable[[Request], Awaitable[Response]]:
    headers = {**_CORS_HEADERS, "Cache-Control": cache_control, "ETag": etag}

    async def smart_configuration(request: Request) -> Response:
        """Return the SMART configuration document as JSON, whatever the Accept header."""
        if _etag_matches(request.headers.get("if-none-match"), etag):
            return Response(status_code=304, headers=headers)
        return Response(content=body, media_type="application/json", headers=headers)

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


def discovery_router(settings: AuthorizationServerSettings, *, path_prefix: str = "") -> APIRouter:
    """Return a router serving ``{base path}/.well-known/smart-configuration`` per endpoint.

    Args:
        settings: The validated server settings.
        path_prefix: A prefix to put before each endpoint's base path, for example when the
            FHIR server itself is mounted under ``/api``. Use it instead of an
            ``include_router`` prefix when the base URLs already contain the full public path
            and the application is mounted below it.

    Returns:
        A router with one GET and one OPTIONS route per configured FHIR endpoint. Responses
        carry ``Cache-Control: public, max-age=<discovery_max_age>``, a strong ``ETag``
        (``If-None-Match`` gives 304) and ``Access-Control-Allow-Origin: *``.
    """
    router = APIRouter(tags=["SMART discovery"])
    cache_control = f"public, max-age={settings.discovery_max_age}"
    for endpoint in settings.endpoints:
        document = build_smart_configuration(settings, endpoint)
        body = json.dumps(document, separators=(",", ":"), ensure_ascii=False).encode()
        etag = '"' + hashlib.sha256(body).hexdigest() + '"'
        path = path_prefix.rstrip("/") + endpoint.path + WELL_KNOWN_PATH
        router.add_api_route(
            path,
            _document_endpoint(body, etag, cache_control),
            methods=["GET"],
            summary="SMART configuration",
            response_class=Response,
            responses={200: {"content": {"application/json": {}}}, 304: {}},
        )
        router.add_api_route(
            path, _preflight, methods=["OPTIONS"], include_in_schema=False, response_class=Response
        )
    return router
