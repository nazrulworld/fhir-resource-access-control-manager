"""ETag and CORS helpers shared by discovery and brand bundles."""

from __future__ import annotations

from fracm.web.http_cache import CORS_PUBLIC_HEADERS, etag_matches, weak_etag


def test_weak_etag_is_stable_and_short() -> None:
    etag = weak_etag(b'{"a":1}')
    assert etag == weak_etag(b'{"a":1}')
    assert etag != weak_etag(b'{"a":2}')
    assert etag.startswith('W/"')
    assert len(etag) == 2 + 1 + 22 + 1


def test_etag_matching_is_weak() -> None:
    etag = 'W/"abc"'
    assert not etag_matches(None, etag)
    assert etag_matches('W/"abc"', etag)
    assert etag_matches('"abc"', etag)
    assert etag_matches('"x", W/"abc"', etag)
    assert etag_matches("*", etag)
    assert etag_matches('W/"abc"', '"abc"')
    assert not etag_matches('"abcd"', etag)


def test_cors_headers_never_allow_credentials() -> None:
    assert CORS_PUBLIC_HEADERS["Access-Control-Allow-Origin"] == "*"
    assert "Access-Control-Allow-Credentials" not in CORS_PUBLIC_HEADERS
