"""Form bodies and error responses of the OAuth back-channel endpoints.

``/token``, the revocation endpoint (RFC 7009 §2.1) and the introspection endpoint
(RFC 7662 §2.1) all accept ``application/x-www-form-urlencoded`` bodies and answer errors as
RFC 6749 §5.2 JSON. They share these helpers so that the rules (size limit, no repeated
parameters) are identical everywhere.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Final
from urllib.parse import parse_qsl

from fracm.authz.errors import InvalidClient, TokenEndpointError
from fracm.web.responses import oauth_error_response

if TYPE_CHECKING:
    from starlette.requests import Request
    from starlette.responses import JSONResponse

__all__ = ["FORM", "MAX_BODY", "endpoint_error_response", "parse_form", "read_form"]

MAX_BODY: Final = 32 * 1024
"""Largest accepted body in bytes."""

FORM: Final = "application/x-www-form-urlencoded"


def parse_form(body: bytes) -> dict[str, str]:
    """Decode a form body.

    Raises:
        TokenEndpointError: ``invalid_request`` for non-UTF-8 bodies and repeated parameters
            (RFC 6749 §3.2: "Request and response parameters MUST NOT be included more than
            once").
    """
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


async def read_form(request: Request) -> dict[str, str]:
    """Read and decode the form body of ``request``.

    Raises:
        TokenEndpointError: ``invalid_request`` when the content type is not a form, the body
            is larger than :data:`MAX_BODY`, or :func:`parse_form` rejects it.
    """
    content_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
    if content_type != FORM:
        raise TokenEndpointError("invalid_request", f"the body must be {FORM}")
    body = await request.body()
    if len(body) > MAX_BODY:
        raise TokenEndpointError("invalid_request", "the request is too large")
    return parse_form(body)


def endpoint_error_response(error: TokenEndpointError, *, realm: str = "token") -> JSONResponse:
    """Return the RFC 6749 §5.2 response for ``error``.

    A failed HTTP Basic authentication adds ``WWW-Authenticate: Basic`` with ``realm``.
    """
    response = oauth_error_response(error.status, error.error, error.description)
    if isinstance(error, InvalidClient) and error.basic:
        response.headers["WWW-Authenticate"] = f'Basic realm="{realm}", charset="UTF-8"'
    return response
