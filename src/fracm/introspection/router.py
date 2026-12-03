"""The introspection endpoint (RFC 7662 §2; token-introspection.html)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse

from fracm.authz.errors import TokenEndpointError
from fracm.resource_servers.errors import ResourceServerAuthenticationError
from fracm.web.forms import endpoint_error_response, read_form
from fracm.web.responses import no_store_headers

if TYPE_CHECKING:
    from fracm.introspection.service import IntrospectionService
    from fracm.resource_servers import ResourceServerAuthenticator

__all__ = ["introspection_router"]

_CHALLENGE: Final = 'Basic realm="introspect"'


def _unauthorized() -> JSONResponse:
    headers = {**no_store_headers(), "WWW-Authenticate": _CHALLENGE}
    return JSONResponse({"error": "invalid_client"}, status_code=401, headers=headers)


def introspection_router(
    service: IntrospectionService,
    authenticator: ResourceServerAuthenticator,
    *,
    path: str = "/introspect",
) -> APIRouter:
    """Return the introspection endpoint router.

    The caller is authenticated from the ``Authorization`` header **before** the body is read,
    so an unauthorized caller learns nothing about the token (RFC 7662 §2.3, §4). Every
    response carries ``Cache-Control: no-store`` (FR-012).
    """
    router = APIRouter()

    @router.post(path, summary="OAuth 2.0 token introspection (RFC 7662)")
    async def introspect(request: Request) -> Response:
        try:
            caller = await authenticator.authenticate(request.headers.get("authorization"))
        except ResourceServerAuthenticationError:
            return _unauthorized()
        try:
            form = await read_form(request)
            token = form.get("token")
            if not token:
                raise TokenEndpointError("invalid_request", "token is required")
        except TokenEndpointError as error:
            return endpoint_error_response(error)
        result = await service.introspect(token, hint=form.get("token_type_hint"), caller=caller)
        return Response(
            content=result.to_body(), media_type="application/json", headers=no_store_headers()
        )

    return router
