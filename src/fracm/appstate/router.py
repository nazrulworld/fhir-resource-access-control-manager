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


def _bearer(request: Request) -> str | None:
    """Return the bearer token of the ``Authorization`` header (RFC 6750 §2.1 only)."""
    scheme, _, value = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not value.strip():
        return None
    return value.strip()


async def _body(request: Request, limit: int) -> bytes:
    """Read at most ``limit + 1`` bytes, so oversized bodies are refused without buffering."""
    data = bytearray()
    async for chunk in request.stream():
        data.extend(chunk)
        if len(data) > limit:
            break
    return bytes(data)


def _prefixes(service: AppStateService) -> list[str]:
    settings = service.settings
    urls = [settings.url] if settings.url else list(settings.fhir_base_urls)
    return sorted({urlsplit(u).path.rstrip("/") for u in urls})


def app_state_router(service: AppStateService) -> APIRouter:
    """Return the App State router, **experimental** (FR-002, FR-018).

    The routes live under the path of ``settings.url`` (its own address, the default) or, when
    ``url`` is None, under each served FHIR base path (``{fhir-base}/Basic``). Mount the router
    on the application root.
    """
    router = APIRouter()
    limit = service.settings.max_body_bytes

    for prefix in _prefixes(service):
        basic = f"{prefix}/Basic"

        @router.post(basic, include_in_schema=False)
        async def create(request: Request) -> Response:
            body = await _body(request, limit)
            return _response(await service.create(_bearer(request), body))

        @router.get(basic, include_in_schema=False)
        async def search(request: Request) -> Response:
            query = request.query_params.multi_items()
            return _response(await service.search(_bearer(request), query))

        @router.put(basic + "/{record_id}", include_in_schema=False)
        async def update(record_id: str, request: Request) -> Response:
            body = await _body(request, limit)
            if_match = request.headers.get("if-match")
            return _response(await service.update(_bearer(request), record_id, body, if_match))

        @router.delete(basic + "/{record_id}", include_in_schema=False)
        async def delete(record_id: str, request: Request) -> Response:
            if_match = request.headers.get("if-match")
            return _response(await service.delete(_bearer(request), record_id, if_match))

        @router.api_route(basic, methods=["PATCH", "PUT", "DELETE"], include_in_schema=False)
        @router.api_route(
            basic + "/{rest:path}",
            methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
            include_in_schema=False,
        )
        async def not_allowed() -> Response:
            return _not_allowed()

        del create, search, update, delete, not_allowed

    return router
