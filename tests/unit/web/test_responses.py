from __future__ import annotations

import json

from fracm.web import no_store_headers, oauth_error_response, problem_response


def test_problem_response() -> None:
    response = problem_response(
        400,
        "invalid-redirect-uri",
        "bad",
        issues=[{"field": "redirect_uris", "code": "x", "message": "m"}],
        headers={"X-A": "1"},
    )
    assert response.status_code == 400
    assert response.media_type == "application/problem+json"
    body = json.loads(bytes(response.body))
    assert body == {
        "type": "urn:fracm:problem:invalid-redirect-uri",
        "title": "invalid-redirect-uri",
        "status": 400,
        "detail": "bad",
        "issues": [{"field": "redirect_uris", "code": "x", "message": "m"}],
    }
    assert response.headers["X-A"] == "1"
    plain = json.loads(bytes(problem_response(404, "not-found", "gone", title="Not found").body))
    assert plain["title"] == "Not found"
    assert "issues" not in plain


def test_oauth_error_response() -> None:
    response = oauth_error_response(401, "invalid_token", "expired", www_authenticate=True)
    assert json.loads(bytes(response.body)) == {
        "error": "invalid_token",
        "error_description": "expired",
    }
    assert response.headers["WWW-Authenticate"] == 'Bearer error="invalid_token"'
    assert response.headers["Cache-Control"] == "no-store"
    bare = oauth_error_response(400, "invalid_client_metadata", no_store=False)
    assert json.loads(bytes(bare.body)) == {"error": "invalid_client_metadata"}
    assert "Cache-Control" not in bare.headers


def test_no_store_headers() -> None:
    assert no_store_headers() == {"Cache-Control": "no-store", "Pragma": "no-cache"}
