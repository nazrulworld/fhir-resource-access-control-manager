"""Public Brand Bundle routes (FR-001, FR-005 to FR-007; research R10).

See contracts/http-behaviour.md §1.

Bundles are public: no authentication, and an ``Authorization`` header or cookie changes
nothing. Responses are pre-rendered bytes from the publisher's snapshot, with a weak ``ETag``
(``If-None-Match`` gives 304), ``Cache-Control``, gzip when accepted and CORS for any origin.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Final
from urllib.parse import urlsplit

from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse

from fracm.brands.errors import BrandPublicationError
from fracm.brands.publisher import BrandPublisher
from fracm.web.http_cache import CORS_PUBLIC_HEADERS, etag_matches

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from fracm.brands.publisher import PublishedBundle

__all__ = ["brand_bundle_route", "brand_bundle_router"]

_FHIR_JSON: Final = "application/fhir+json"
_PREFLIGHT_HEADERS: Final = {
    **CORS_PUBLIC_HEADERS,
    "Access-Control-Allow-Methods": "GET, HEAD",
    "Access-Control-Allow-Headers": "Accept, Accept-Encoding, If-None-Match",
    "Access-Control-Max-Age": "86400",
}


def _outcome(status: int, code: str, text: str) -> Response:
    body = {
        "resourceType": "OperationOutcome",
        "issue": [{"severity": "error", "code": code, "diagnostics": text}],
    }
    return JSONResponse(
        body, status_code=status, media_type=_FHIR_JSON, headers=CORS_PUBLIC_HEADERS
    )


def accepts_gzip(header: str | None) -> bool:
    """Return True if an ``Accept-Encoding`` header accepts gzip (q-values honoured)."""
    if not header:
        return False
    weights: dict[str, float] = {}
    for item in header.split(","):
        coding, _, params = item.strip().partition(";")
        weight = 1.0
        name, _, value = params.strip().partition("=")
        if name.strip() == "q":
            try:
                weight = float(value)
            except ValueError:
                weight = 0.0
        weights[coding.strip().lower()] = weight
    if "gzip" in weights:
        return weights["gzip"] > 0
    return weights.get("*", 0.0) > 0


def _bundle_response(request: Request, bundle: PublishedBundle, max_age: int) -> Response:
    headers = {
        **CORS_PUBLIC_HEADERS,
        "ETag": bundle.etag,
        "Cache-Control": f"public, max-age={max_age}",
        "Vary": "Accept-Encoding",
    }
    if etag_matches(request.headers.get("if-none-match"), bundle.etag):
        return Response(status_code=304, headers=headers)
    body = bundle.body
    if accepts_gzip(request.headers.get("accept-encoding")):
        headers["Content-Encoding"] = "gzip"
        body = bundle.gzip_body
    if request.method == "HEAD":
        headers["Content-Length"] = str(len(body))
        return Response(status_code=200, headers=headers, media_type=_FHIR_JSON)
    return Response(content=body, headers=headers, media_type=_FHIR_JSON)


def _handler(
    publisher: BrandPublisher, *, fixed_id: str | None
) -> Callable[[Request], Awaitable[Response]]:
    async def brand_bundle(request: Request) -> Response:
        """Return a User Access Brands Bundle (public; CORS; weak ETag)."""
        await publisher.maybe_refresh()
        try:
            snapshot = publisher.snapshot
        except BrandPublicationError:
            return _outcome(503, "transient", "brand bundles are temporarily unavailable")
        bundle_id = fixed_id or request.path_params.get("bundle_id", "")
        bundle = snapshot.bundles.get(bundle_id)
        default = f"{publisher.base_url.rstrip('/')}/{bundle_id}.json"
        if bundle is None or (fixed_id is None and bundle.url != default):
            return _outcome(404, "not-found", "no brand bundle at this address")
        return _bundle_response(request, bundle, publisher.max_age)

    return brand_bundle


async def _preflight() -> Response:
    """Answer a CORS preflight for a Brand Bundle."""
    return Response(status_code=204, headers=_PREFLIGHT_HEADERS)


def _add(router: APIRouter, path: str, publisher: BrandPublisher, fixed_id: str | None) -> None:
    router.add_api_route(
        path,
        _handler(publisher, fixed_id=fixed_id),
        methods=["GET", "HEAD"],
        summary="User Access Brands Bundle",
        response_class=Response,
        responses={200: {"content": {_FHIR_JSON: {}}}, 304: {}, 404: {}, 503: {}},
    )
    router.add_api_route(
        path, _preflight, methods=["OPTIONS"], include_in_schema=False, response_class=Response
    )


def brand_bundle_router(publisher: BrandPublisher) -> APIRouter:
    """Return a router serving ``{path of brands.base_url}/{bundle_id}.json`` (FR-001).

    Only bundles whose address is the default ``{brands.base_url}/{id}.json`` are served here;
    mount a bundle with its own ``url`` with :func:`brand_bundle_route`.
    """
    router = APIRouter(tags=["SMART user-access brands"])
    prefix = urlsplit(publisher.base_url).path.rstrip("/")
    _add(router, prefix + "/{bundle_id}.json", publisher, None)
    return router


def brand_bundle_route(publisher: BrandPublisher, bundle_id: str, *, path: str) -> APIRouter:
    """Return a router serving one bundle at an explicit ``path`` (FR-001, explicit choice).

    Use it for a bundle whose ``url`` lies outside ``brands.base_url``, for example under a
    FHIR base URL. It behaves exactly like :func:`brand_bundle_router`.
    """
    router = APIRouter(tags=["SMART user-access brands"])
    _add(router, path, publisher, bundle_id)
    return router
