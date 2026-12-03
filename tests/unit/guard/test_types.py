"""ASGI helpers of the guard."""

from __future__ import annotations

from fracm.guard.types import request_path


def test_request_path_prefers_the_encoded_raw_path() -> None:
    assert request_path(
        {"raw_path": b"/r4/Observation/a%2Fb?x=1", "path": "/r4/Observation/a/b"}
    ) == ("/r4/Observation/a%2Fb")
    assert request_path({"path": "/r4/Observation"}) == "/r4/Observation"
    assert request_path({"path": 3}) == ""
    assert request_path({}) == ""
