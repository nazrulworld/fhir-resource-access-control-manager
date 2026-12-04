"""The ``fracm-endpoints`` directive: the HTTP endpoints of a fully featured fracm server.

Usage in a MyST page::

    ```{fracm-endpoints} examples.smart_server:app
    ```

The directive imports the application (the demo server, which enables every feature) with
placeholder environment values, walks its routes and renders method, path, purpose and
authentication. Importing opens no database connection. Purpose is the endpoint's OpenAPI
summary or the first line of its docstring; a route with neither, or a path with no
authentication rule below, is a build warning, so new endpoints cannot be left undocumented.
"""

from __future__ import annotations

import base64
import importlib
import os
from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar, Final

from docutils import nodes
from fracm_tables import Cell, table
from sphinx.util import logging
from sphinx.util.docutils import SphinxDirective

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator

    from sphinx.application import Sphinx
    from sphinx.util.typing import ExtensionMetadata

__all__ = [
    "AUTHENTICATION",
    "PLACEHOLDER_ENV",
    "Endpoint",
    "EndpointsDirective",
    "authentication_for",
    "collect_endpoints",
    "load_app",
    "setup",
]

logger = logging.getLogger(__name__)

PLACEHOLDER_ENV: Final = {
    "FRACM_DATABASE_URL": "postgresql+asyncpg://docs:docs@127.0.0.1:1/docs",
    "FRACM_DEMO_ADMIN_TOKEN": "docs-build-placeholder",
    "FRACM_MASTER_KEY": base64.b64encode(bytes(32)).decode(),
    "FRACM_DEMO_USERS": "{}",
}
"""Environment the demo server needs at import time; none of it is used to connect anywhere."""

AUTHENTICATION: Final = (
    ("*/.well-known/smart-configuration", "None (public discovery)"),
    ("/jwks", "None (public keys)"),
    ("/authorize/static/", "None (stylesheet and images)"),
    ("/authorize/", "Browser: the user's sign-in session, CSRF-protected forms"),
    ("/authorize", "Browser: the user's sign-in session"),
    ("/token", "Client authentication (none, client_secret_*, private_key_jwt)"),
    ("/revoke", "Client authentication, as at /token"),
    ("/admin/", "Your admin authorizer"),
    ("/introspect", "Resource-server credential (Bearer or HTTP Basic)"),
    ("/register/", "Registration access token (RFC 7592)"),
    ("/register", "Initial access token, unless open registration is enabled"),
    ("/launches", "Your launch API authorizer"),
    ("/appstate/", "SMART access token (Bearer) with Basic scopes"),
)
"""Path rule → how callers authenticate; the first match wins. A rule ending in ``/`` matches
that prefix, one starting with ``*`` matches that suffix, any other rule the exact path."""

_HIDDEN: Final = frozenset({"/openapi.json", "/docs", "/docs/oauth2-redirect", "/redoc"})


@dataclass(frozen=True)
class Endpoint:
    """One documented route.

    Attributes:
        methods: HTTP methods of the route, sorted (``HEAD`` omitted).
        path: The full path.
        purpose: One line saying what the endpoint does, empty when undocumented.
        authentication: How callers authenticate, empty when no rule matches.
    """

    methods: tuple[str, ...]
    path: str
    purpose: str
    authentication: str


def authentication_for(path: str) -> str:
    """Return the authentication rule for ``path`` (empty when none matches)."""
    for pattern, rule in AUTHENTICATION:
        if pattern.startswith("*"):
            matched = path.endswith(pattern[1:])
        elif pattern.endswith("/"):
            matched = path.startswith(pattern)
        else:
            matched = path == pattern
        if matched:
            return rule
    return ""


def load_app(target: str) -> object:
    """Import ``module:attribute`` with :data:`PLACEHOLDER_ENV` for unset variables."""
    for name, value in PLACEHOLDER_ENV.items():
        os.environ.setdefault(name, value)
    module_name, _, attribute = target.partition(":")
    return getattr(importlib.import_module(module_name), attribute)


def _routes(routes: Iterable[object], prefix: str = "") -> Iterator[tuple[str, object]]:
    """Yield ``(full path, route)`` for every leaf route, through included routers.

    FastAPI 0.165 keeps included routers as nodes holding ``original_router`` and an include
    context with the prefix; earlier versions copy the routes into the application.
    """
    for route in routes:
        router = getattr(route, "original_router", None)
        if router is not None:
            context = getattr(route, "include_context", None)
            yield from _routes(router.routes, prefix + str(getattr(context, "prefix", "")))
        elif isinstance(getattr(route, "methods", None), set | frozenset):
            yield prefix + str(getattr(route, "path", "")), route


def _purpose(route: object) -> str:
    summary = getattr(route, "summary", None)
    if summary:
        return str(summary)
    doc = getattr(getattr(route, "endpoint", None), "__doc__", None) or ""
    return doc.strip().split("\n", 1)[0]


def collect_endpoints(app: object) -> list[Endpoint]:
    """List the application's routes, one entry per route, sorted by path.

    Args:
        app: A FastAPI or Starlette application.

    Returns:
        The documented endpoints (framework routes such as ``/docs`` are skipped).
    """
    found = [
        Endpoint(
            methods=tuple(sorted(m for m in getattr(route, "methods", ()) if m != "HEAD")),
            path=path,
            purpose=_purpose(route),
            authentication=authentication_for(path),
        )
        for path, route in _routes(getattr(app, "routes", ()))
        if path not in _HIDDEN
    ]
    return sorted(found, key=lambda e: (e.path, e.methods))


def _inline(text: str) -> nodes.inline:
    """Render text, turning ````literal```` spans into literal nodes."""
    node = nodes.inline()
    for index, part in enumerate(text.split("``")):
        if part:
            node += nodes.literal(text=part) if index % 2 else nodes.Text(part)
    return node


class EndpointsDirective(SphinxDirective):
    """Render the endpoint table of the application named by the directive argument."""

    required_arguments: ClassVar[int] = 1
    has_content: ClassVar[bool] = False

    def run(self) -> list[nodes.Node]:
        """Import the application and build the table."""
        target = self.arguments[0]
        try:
            endpoints = collect_endpoints(load_app(target))
        except (ImportError, AttributeError) as exc:
            logger.warning(
                "fracm-endpoints cannot load %s: %s", target, exc, location=self.get_location()
            )
            return []
        rows: list[list[Cell]] = []
        for endpoint in endpoints:
            if not endpoint.purpose:
                logger.warning(
                    "endpoint %s has no summary or docstring",
                    endpoint.path,
                    location=self.get_location(),
                )
            if not endpoint.authentication:
                logger.warning(
                    "endpoint %s matches no authentication rule in fracm_endpoints.AUTHENTICATION",
                    endpoint.path,
                    location=self.get_location(),
                )
            rows.append(
                [
                    nodes.literal(text=" ".join(endpoint.methods)),
                    nodes.literal(text=endpoint.path),
                    _inline(endpoint.purpose),
                    endpoint.authentication,
                ]
            )
        return [
            table(("Method", "Path", "Purpose", "Authentication"), rows, classes="fracm-endpoints")
        ]


def setup(app: Sphinx) -> ExtensionMetadata:
    """Register the ``fracm-endpoints`` directive."""
    app.add_directive("fracm-endpoints", EndpointsDirective)
    return {"version": "1", "parallel_read_safe": True, "parallel_write_safe": True}
