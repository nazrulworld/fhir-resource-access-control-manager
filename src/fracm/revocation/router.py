"""The revocation endpoint (RFC 7009 §2)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from fastapi import APIRouter, Request, Response

from fracm.authz.errors import TokenEndpointError
from fracm.web.forms import endpoint_error_response, read_form
from fracm.web.responses import no_store_headers

if TYPE_CHECKING:
    from fracm.revocation.service import RevocationService
    from fracm.token_endpoint.client_auth import ClientAuthenticator

__all__ = ["revocation_router"]


def revocation_router(
    service: RevocationService, client_auth: ClientAuthenticator, *, path: str = "/revoke"
) -> APIRouter:
    """Return the revocation endpoint router.

    Clients authenticate exactly as at the token endpoint (RFC 7009 §2.1); public clients send
    ``client_id``. Every successfully authenticated request gets ``200`` with an empty body,
    whatever happened to the token (RFC 7009 §2.2).
    """
    router = APIRouter()

    @router.post(path, summary="OAuth 2.0 token revocation (RFC 7009)")
    async def revoke(request: Request) -> Response:
        try:
            form = await read_form(request)
            client = await client_auth.authenticate(form, request.headers.get("authorization"))
            token = form.get("token")
            if not token:
                raise TokenEndpointError("invalid_request", "token is required")
        except TokenEndpointError as error:
            return endpoint_error_response(error, realm="revoke")
        await service.revoke(token, hint=form.get("token_type_hint"), client=client)
        return Response(status_code=200, headers=no_store_headers())

    return router
