"""The ``/token`` endpoint (RFC 6749 §3.2, §5)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Final
from urllib.parse import parse_qsl

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from fracm.authz.errors import InvalidClient, TokenEndpointError
from fracm.web.responses import no_store_headers, oauth_error_response

if TYPE_CHECKING:
    from fracm.token_endpoint.client_auth import ClientAuthenticator
    from fracm.token_endpoint.grants import GrantHandler

__all__ = ["token_router"]

MAX_BODY: Final = 32 * 1024
FORM: Final = "application/x-www-form-urlencoded"


def _form(body: bytes) -> dict[str, str]:
    values: dict[str, str] = {}
    try:
        pairs = parse_qsl(body.decode("utf-8"), keep_blank_values=True, strict_parsing=False)
    except UnicodeDecodeError:
        raise TokenEndpointError("invalid_request", "the body is not UTF-8") from None
    for name, value in pairs:
        if name in values:
            raise TokenEndpointError("invalid_request", f"parameter {name!r} must not be repeated")
        values[name] = value
    return values


def _error(error: TokenEndpointError) -> JSONResponse:
    response = oauth_error_response(error.status, error.error, error.description)
    if isinstance(error, InvalidClient) and error.basic:
        response.headers["WWW-Authenticate"] = 'Basic realm="token", charset="UTF-8"'
    return response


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
            content_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
            if content_type != FORM:
                raise TokenEndpointError("invalid_request", f"the body must be {FORM}")
            body = await request.body()
            if len(body) > MAX_BODY:
                raise TokenEndpointError("invalid_request", "the request is too large")
            form = _form(body)
            client = await client_auth.authenticate(form, request.headers.get("authorization"))
            issued = await grants.handle(form, client)
        except TokenEndpointError as error:
            return _error(error)
        return JSONResponse(issued.to_response(), headers=no_store_headers())

    return router
