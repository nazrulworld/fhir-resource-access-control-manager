"""HTTP endpoint for App State, **experimental** (feature 006 contracts/http-behaviour.md).

Only the interactions app-state.html requires are served. Reads by id, history, ``PATCH`` and
``POST _search`` answer 405, so ids cannot be probed. CORS is left to the integrator's
middleware.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Final
from urllib.parse import urlsplit

from fastapi import APIRouter, Request, Response

from fracm.appstate.service import AppStateResult
from fracm.web.bearer import bearer_token

if TYPE_CHECKING:
    from fracm.appstate.service import AppStateService

__all__ = ["app_state_router"]

FHIR_JSON: Final = "application/fhir+json"
_NOT_ALLOWED: Final = "this interaction is not supported by the App State endpoint"


def _response(result: AppStateResult) -> Response:
    content = b"" if result.body is None else json.dumps(result.body).encode()
    media = None if result.body is None else FHIR_JSON
    return Response(
        content, status_code=result.status, headers=dict(result.headers), media_type=media
    )


def _not_allowed() -> Response:
    body = {
        "resourceType": "OperationOutcome",
        "issue": [{"severity": "error", "code": "not-supported", "diagnostics": _NOT_ALLOWED}],
    }
    return Response(
        json.dumps(body).encode(),
        status_code=405,
        headers={"Cache-Control": "no-store", "Allow": "GET, POST, PUT, DELETE"},
        media_type=FHIR_JSON,
    )


async def _body(request: Request, limit: int) -> bytes:
    """Read at most ``limit + 1`` bytes, so oversized bodies are refused without buffering."""
    data = bytearray()
    async for chunk in request.stream():
        data.extend(chunk)
        if len(data) > limit:
            break
    return bytes(data)


def _prefixes(service: AppStateService) -> dict[str, tuple[str, ...] | None]:
    """Map each route prefix to the FHIR bases it serves (None: App State's own address).

    Bases that share a path share a prefix; a token for any of them is accepted there.
    """
    settings = service.settings
    if settings.url:
        return {urlsplit(settings.url).path.rstrip("/"): None}
    found: dict[str, tuple[str, ...]] = {}
    for base in settings.fhir_base_urls:
        prefix = urlsplit(base).path.rstrip("/")
        found[prefix] = (*found.get(prefix, ()), base)
    return dict(sorted(found.items()))


def app_state_router(service: AppStateService) -> APIRouter:
    """Return the App State router, **experimental** (FR-002, FR-018).

    The routes live under the path of ``settings.url`` (its own address, the default) or, when
    ``url`` is None, under each served FHIR base path (``{fhir-base}/Basic``). Mount the router
    on the application root.
    """
    router = APIRouter()
    limit = service.settings.max_body_bytes

    for prefix, bases in _prefixes(service).items():
        _add_routes(router, service, f"{prefix}/Basic", bases, limit)
    return router


def _add_routes(
    router: APIRouter,
    service: AppStateService,
    basic: str,
    bases: tuple[str, ...] | None,
    limit: int,
) -> None:
    """Add the routes of one ``…/Basic`` prefix; ``bases`` binds them to their FHIR bases."""

    @router.post(basic, include_in_schema=False)
    async def create(request: Request) -> Response:
        """Create an App State record (``Basic``); answers 201 with ``ETag`` and ``Location``."""
        body = await _body(request, limit)
        return _response(await service.create(bearer_token(request), body, bases=bases))

    @router.get(basic, include_in_schema=False)
    async def search(request: Request) -> Response:
        """Search the app's records by ``code`` and ``subject`` (or ``subject:missing=true``)."""
        query = request.query_params.multi_items()
        return _response(await service.search(bearer_token(request), query, bases=bases))

    @router.put(basic + "/{record_id}", include_in_schema=False)
    async def update(record_id: str, request: Request) -> Response:
        """Replace a record; ``If-Match`` with its current version is required."""
        body = await _body(request, limit)
        if_match = request.headers.get("if-match")
        result = await service.update(bearer_token(request), record_id, body, if_match, bases=bases)
        return _response(result)

    @router.delete(basic + "/{record_id}", include_in_schema=False)
    async def delete(record_id: str, request: Request) -> Response:
        """Delete a record; ``If-Match`` with its current version is required."""
        if_match = request.headers.get("if-match")
        result = await service.delete(bearer_token(request), record_id, if_match, bases=bases)
        return _response(result)

    @router.api_route(basic, methods=["PATCH", "PUT", "DELETE"], include_in_schema=False)
    @router.api_route(
        basic + "/{rest:path}",
        methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        include_in_schema=False,
    )
    async def not_allowed() -> Response:
        """Refuse every other interaction with 405 (reads by id and history are not offered)."""
        return _not_allowed()

    del create, search, update, delete, not_allowed
