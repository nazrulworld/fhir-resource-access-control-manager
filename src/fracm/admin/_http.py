"""Request helpers shared by the administrative route modules (RFC 9457 problems)."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, cast

from fracm.web import problem_response

if TYPE_CHECKING:
    from fastapi import Request, Response
    from pydantic import JsonValue


class Problem(Exception):
    """Short-circuits a handler with a ready problem response."""

    def __init__(self, response: Response) -> None:
        self.response = response


def expected_version(request: Request) -> int:
    """Return the version in ``If-Match``; 428 when missing, 412 when not a version."""
    header = request.headers.get("if-match")
    if header is None:
        raise Problem(problem_response(428, "if-match-required", "send If-Match with the ETag"))
    try:
        return int(header.strip().removeprefix("W/").strip('"'))
    except ValueError:
        raise Problem(
            problem_response(412, "version-mismatch", "If-Match is not a version")
        ) from None


async def json_object(request: Request) -> dict[str, JsonValue]:
    """Return the request body as a JSON object; 400 ``invalid-json`` otherwise."""
    try:
        body = json.loads(await request.body())
    except ValueError:
        raise Problem(problem_response(400, "invalid-json", "the body is not valid JSON")) from None
    if not isinstance(body, dict):
        raise Problem(problem_response(400, "invalid-json", "the body must be a JSON object"))
    return cast("dict[str, JsonValue]", body)
