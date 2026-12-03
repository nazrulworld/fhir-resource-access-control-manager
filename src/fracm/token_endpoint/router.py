"""The ``/token`` endpoint (RFC 6749 §3.2, §5)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from fracm.authz.errors import TokenEndpointError
from fracm.web.forms import endpoint_error_response, read_form
from fracm.web.responses import no_store_headers

if TYPE_CHECKING:
    from fracm.token_endpoint.client_auth import ClientAuthenticator
    from fracm.token_endpoint.grants import GrantHandler

__all__ = ["token_router"]


def token_router(
    grants: GrantHandler, client_auth: ClientAuthenticator, *, path: str = "/token"
) -> APIRouter:
    """Return the token endpoint router.

    Responses always carry ``Cache-Control: no-store`` and ``Pragma: no-cache``.
    """
    router = APIRouter()

    @router.post(path, summary="OAuth 2.0 token endpoint")
    async def token(request: Request) -> JSONResponse:
        try:
            form = await read_form(request)
            client = await client_auth.authenticate(form, request.headers.get("authorization"))
            issued = await grants.handle(form, client)
        except TokenEndpointError as error:
            return endpoint_error_response(error)
        return JSONResponse(issued.to_response(), headers=no_store_headers())

    return router
