"""The ``fracm-endpoints`` directive (docs/_ext/fracm_endpoints.py)."""

from __future__ import annotations

import os
from typing import TYPE_CHECKING

import pytest
from fastapi import APIRouter, FastAPI
from fracm_endpoints import PLACEHOLDER_ENV, authentication_for, collect_endpoints, load_app

from tests.support.sphinx_build import build_project

if TYPE_CHECKING:
    from pathlib import Path

EXT = ("fracm_endpoints",)
DEMO = "examples.smart_server:app"


@pytest.fixture
def placeholder_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Start from an environment without the demo's variables; load_app fills them."""
    for name in PLACEHOLDER_ENV:
        monkeypatch.delenv(name, raising=False)


@pytest.mark.usefixtures("placeholder_env")
def test_demo_server_lists_every_router_without_a_database() -> None:
    endpoints = collect_endpoints(load_app(DEMO))
    paths = {e.path for e in endpoints}
    for expected in (
        "/fhir/.well-known/smart-configuration",
        "/jwks",
        "/authorize",
        "/authorize/login",
        "/token",
        "/introspect",
        "/revoke",
        "/register",
        "/register/{client_id}",
        "/admin/clients",
        "/admin/resource-servers",
        "/admin/grants/revoke",
        "/appstate/Basic",
    ):
        assert expected in paths
    assert "/openapi.json" not in paths
    assert all(e.purpose for e in endpoints)
    assert all(e.authentication for e in endpoints)
    assert "HEAD" not in {m for e in endpoints for m in e.methods}
    assert os.environ["FRACM_DATABASE_URL"] == PLACEHOLDER_ENV["FRACM_DATABASE_URL"]


@pytest.mark.parametrize(
    ("path", "rule"),
    [
        ("/fhir/.well-known/smart-configuration", "None (public discovery)"),
        ("/authorize", "Browser: the user's sign-in session"),
        ("/authorize/static/x.css", "None (stylesheet and images)"),
        ("/admin/grants/revoke", "Your admin authorizer"),
        ("/revoke", "Client authentication, as at /token"),
        ("/register", "Initial access token, unless open registration is enabled"),
        ("/register/abc", "Registration access token (RFC 7592)"),
        ("/elsewhere", ""),
    ],
)
def test_authentication_rules(path: str, rule: str) -> None:
    assert authentication_for(path) == rule


def test_routes_without_documentation_or_rule() -> None:
    router = APIRouter()

    @router.get("/elsewhere")
    async def elsewhere() -> None:
        pass

    @router.post("/token", summary="Token")
    async def token() -> None:
        """Ignored: the summary wins."""

    app = FastAPI()
    app.include_router(router, prefix="")
    endpoints = {e.path: e for e in collect_endpoints(app)}
    assert endpoints["/elsewhere"].purpose == ""
    assert endpoints["/elsewhere"].authentication == ""
    assert endpoints["/token"].purpose == "Token"
    assert elsewhere.__name__ == "elsewhere"
    assert token.__name__ == "token"


@pytest.mark.usefixtures("placeholder_env")
def test_directive_renders_the_table(tmp_path: Path) -> None:
    result = build_project(
        tmp_path, {"index": f"# Endpoints\n\n```{{fracm-endpoints}} {DEMO}\n```\n"}, extensions=EXT
    )
    html = result.html()
    assert "fracm-endpoints" in html
    assert (
        '<code class="docutils literal notranslate"><span class="pre">/token</span></code>' in html
    )
    assert '<code class="docutils literal notranslate"><span class="pre">ETag</span></code>' in html
    assert result.warnings == ""


def test_directive_warns_about_gaps_and_bad_targets(tmp_path: Path) -> None:
    pages = {
        "index": (
            "# E\n\n```{fracm-endpoints} tests.unit.docs.test_endpoints_directive:GAPS\n```\n\n"
            "```{fracm-endpoints} tests.unit.docs.nowhere:app\n```\n\n"
            "```{fracm-endpoints} tests.unit.docs.test_endpoints_directive:missing\n```\n"
        )
    }
    result = build_project(tmp_path, pages, extensions=EXT)
    assert "endpoint /elsewhere has no summary or docstring" in result.warnings
    assert "endpoint /elsewhere matches no authentication rule" in result.warnings
    assert "cannot load tests.unit.docs.nowhere:app" in result.warnings
    assert "cannot load tests.unit.docs.test_endpoints_directive:missing" in result.warnings


GAPS = FastAPI()


@GAPS.get("/elsewhere")
async def _undocumented() -> None:
    pass
