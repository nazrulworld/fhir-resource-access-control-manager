"""HTTP endpoints for RFC 7591 registration and RFC 7592 client configuration."""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, TypeAlias, cast

from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse

from fracm.registration.errors import RegistrationError, RegistrationErrorCode
from fracm.web import no_store_headers, oauth_error_response

if TYPE_CHECKING:
    from pydantic import JsonValue

    from fracm.registration.service import RegistrationService

__all__ = ["RegistrationGuard", "registration_router"]

RegistrationGuard: TypeAlias = Callable[[Request], Awaitable[None]]
"""Runs before a registration is processed, for example to rate-limit. Raise
``HTTPException`` (for example 429 with ``Retry-After``) to reject."""


def _bearer(request: Request) -> str | None:
    """Extract a bearer token (RFC 6750 §2.1)."""
    header = request.headers.get("authorization")
    if header is None:
        return None
    scheme, _, value = header.partition(" ")
    if scheme.lower() != "bearer" or not value.strip():
        return None
    return value.strip()


def _error(exc: RegistrationError) -> Response:
    return oauth_error_response(
        exc.status,
        str(exc.code),
        exc.description,
        www_authenticate=exc.code is RegistrationErrorCode.INVALID_TOKEN,
    )


async def _metadata(request: Request) -> dict[str, JsonValue]:
    try:
        body = json.loads(await request.body())
    except ValueError:
        raise RegistrationError(
            RegistrationErrorCode.INVALID_CLIENT_METADATA, "the body is not valid JSON"
        ) from None
    if not isinstance(body, dict):
        raise RegistrationError(
            RegistrationErrorCode.INVALID_CLIENT_METADATA, "the body must be a JSON object"
        )
    return cast("dict[str, JsonValue]", body)


def _is_json(request: Request) -> bool:
    content_type = request.headers.get("content-type", "")
    return content_type.split(";", 1)[0].strip().lower() == "application/json"


def registration_router(
    service: RegistrationService,
    *,
    path: str = "/register",
    before_register: RegistrationGuard | None = None,
) -> APIRouter:
    """Return the registration router.

    Args:
        service: The registration service.
        path: Where the registration endpoint lives. Client configuration endpoints are at
            ``{path}/{client_id}``.
        before_register: An optional guard, for example a rate limiter, awaited before any
            registration request is parsed.

    Returns:
        A router with ``POST {path}`` and ``GET/PUT/DELETE {path}/{client_id}``. Every response
        carries ``Cache-Control: no-store`` and ``Pragma: no-cache``.
    """
    router = APIRouter(tags=["SMART dynamic client registration"])

    def client_uri_for(request: Request) -> Callable[[str], str]:
        return lambda cid: str(request.url_for("read_registration", client_id=cid))

    @router.post(path, status_code=201)
    async def register(request: Request) -> Response:
        """Register a client (RFC 7591 §3)."""
        if before_register is not None:
            await before_register(request)
        if not _is_json(request):
            return JSONResponse(
                {"error": "invalid_client_metadata", "error_description": "use application/json"},
                status_code=415,
                headers=no_store_headers(),
            )
        try:
            result = await service.register(
                await _metadata(request),
                bearer=_bearer(request),
                client_uri=client_uri_for(request),
            )
        except RegistrationError as exc:
            return _error(exc)
        return JSONResponse(result.response, status_code=201, headers=no_store_headers())

    @router.get(path + "/{client_id}", name="read_registration")
    async def read_registration(client_id: str, request: Request) -> Response:
        """Read the client's registration (RFC 7592 §2.1)."""
        try:
            body = await service.read(
                client_id, bearer=_bearer(request), client_uri=client_uri_for(request)
            )
        except RegistrationError as exc:
            return _error(exc)
        return JSONResponse(body, headers=no_store_headers())

    @router.put(path + "/{client_id}")
    async def update_registration(client_id: str, request: Request) -> Response:
        """Replace the client's registration (RFC 7592 §2.2)."""
        try:
            result = await service.update(
                client_id,
                await _metadata(request),
                bearer=_bearer(request),
                client_uri=client_uri_for(request),
            )
        except RegistrationError as exc:
            return _error(exc)
        return JSONResponse(result.response, headers=no_store_headers())

    @router.delete(path + "/{client_id}", status_code=204)
    async def delete_registration(client_id: str, request: Request) -> Response:
        """Delete the client (RFC 7592 §2.3)."""
        try:
            await service.delete(client_id, bearer=_bearer(request))
        except RegistrationError as exc:
            return _error(exc)
        return Response(status_code=204, headers=no_store_headers())

    return router
