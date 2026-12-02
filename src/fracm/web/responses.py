"""HTTP response helpers shared by fracm routers (research R10)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from starlette.responses import JSONResponse

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from pydantic import JsonValue

__all__ = [
    "PROBLEM_TYPE_PREFIX",
    "no_store_headers",
    "oauth_error_response",
    "problem_response",
]

PROBLEM_TYPE_PREFIX = "urn:fracm:problem:"
"""Prefix of RFC 9457 problem ``type`` URIs. A URN is used because fracm owns no domain."""


def no_store_headers() -> dict[str, str]:
    """Return headers that forbid caching of credential-bearing responses (RFC 6749 §5.1)."""
    return {"Cache-Control": "no-store", "Pragma": "no-cache"}


def problem_response(
    status: int,
    code: str,
    detail: str,
    *,
    title: str | None = None,
    issues: Sequence[Mapping[str, str]] = (),
    headers: Mapping[str, str] | None = None,
) -> JSONResponse:
    """Return an RFC 9457 ``application/problem+json`` response.

    Args:
        status: The HTTP status code.
        code: A stable machine-readable code. It becomes ``urn:fracm:problem:<code>``.
        detail: A human-readable explanation.
        title: A short summary. Defaults to ``code``.
        issues: Optional field-level issues (``field``, ``code``, ``message``).
        headers: Extra response headers.
    """
    body: dict[str, JsonValue] = {
        "type": PROBLEM_TYPE_PREFIX + code,
        "title": title or code,
        "status": status,
        "detail": detail,
    }
    if issues:
        body["issues"] = [dict(i) for i in issues]
    return JSONResponse(
        body,
        status_code=status,
        media_type="application/problem+json",
        headers=dict(headers or {}),
    )


def oauth_error_response(
    status: int,
    error: str,
    description: str | None = None,
    *,
    www_authenticate: bool = False,
    no_store: bool = True,
) -> JSONResponse:
    """Return an OAuth error response (RFC 6749 §5.2, RFC 7591 §3.2.2, RFC 6750 §3).

    Args:
        status: The HTTP status code.
        error: The OAuth error code, for example ``invalid_client_metadata``.
        description: An optional ``error_description``.
        www_authenticate: Add ``WWW-Authenticate: Bearer error="<error>"`` (for 401 responses).
        no_store: Add ``Cache-Control: no-store`` and ``Pragma: no-cache``.
    """
    body: dict[str, JsonValue] = {"error": error}
    if description:
        body["error_description"] = description
    headers = no_store_headers() if no_store else {}
    if www_authenticate:
        headers["WWW-Authenticate"] = f'Bearer error="{error}"'
    return JSONResponse(body, status_code=status, headers=headers)
