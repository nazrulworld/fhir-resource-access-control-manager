"""Shared form parsing of the back-channel endpoints (RFC 6749 §3.2)."""

from __future__ import annotations

import json

import pytest
from starlette.requests import Request

from fracm.authz.errors import InvalidClient, TokenEndpointError
from fracm.web.forms import MAX_BODY, endpoint_error_response, parse_form, read_form

pytestmark = pytest.mark.anyio


def _request(body: bytes, content_type: str | None) -> Request:
    headers = [] if content_type is None else [(b"content-type", content_type.encode())]

    async def receive() -> dict[str, object]:
        return {"type": "http.request", "body": body, "more_body": False}

    scope = {"type": "http", "method": "POST", "path": "/", "headers": headers}
    return Request(scope, receive)


def test_parse_form_keeps_blanks_and_rejects_repeats() -> None:
    assert parse_form(b"a=1&b=&c=%20x") == {"a": "1", "b": "", "c": " x"}
    with pytest.raises(TokenEndpointError, match="repeated") as caught:
        parse_form(b"a=1&a=2")
    assert caught.value.error == "invalid_request"
    with pytest.raises(TokenEndpointError, match="UTF-8"):
        parse_form(b"a=\xff")


async def test_read_form_checks_content_type_and_size() -> None:
    form = await read_form(_request(b"token=x", "application/x-www-form-urlencoded; charset=UTF-8"))
    assert form == {"token": "x"}
    for content_type in (None, "application/json"):
        with pytest.raises(TokenEndpointError, match="must be"):
            await read_form(_request(b"token=x", content_type))
    big = b"scope=" + b"a" * MAX_BODY
    with pytest.raises(TokenEndpointError, match="too large"):
        await read_form(_request(big, "application/x-www-form-urlencoded"))
    just_under = b"scope=" + b"a" * (MAX_BODY - 6)
    form = await read_form(_request(just_under, "application/x-www-form-urlencoded"))
    assert len(form["scope"]) == MAX_BODY - 6


def test_endpoint_error_response() -> None:
    plain = endpoint_error_response(TokenEndpointError("invalid_request", "bad"))
    assert plain.status_code == 400
    assert json.loads(bytes(plain.body)) == {"error": "invalid_request", "error_description": "bad"}
    assert "WWW-Authenticate" not in plain.headers
    basic = endpoint_error_response(InvalidClient("no", basic=True), realm="revoke")
    assert basic.status_code == 401
    assert basic.headers["WWW-Authenticate"] == 'Basic realm="revoke", charset="UTF-8"'
    assert basic.headers["Cache-Control"] == "no-store"
