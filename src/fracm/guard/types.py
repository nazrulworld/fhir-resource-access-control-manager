"""ASGI types used by the guard (ASGI 3.0 specification), without a web-framework import."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, MutableMapping
from typing import TypeAlias

__all__ = ["ASGIApp", "Message", "Receive", "Scope", "Send", "request_path"]

Scope: TypeAlias = MutableMapping[str, object]
Message: TypeAlias = MutableMapping[str, object]
Receive: TypeAlias = Callable[[], Awaitable[Message]]
Send: TypeAlias = Callable[[Message], Awaitable[None]]
ASGIApp: TypeAlias = Callable[[Scope, Receive, Send], Awaitable[None]]


def request_path(scope: Scope) -> str:
    """Return the request path still percent-encoded (``raw_path``), falling back to ``path``.

    Parsing the encoded path keeps ``%2F`` inside one segment instead of splitting it.
    """
    raw = scope.get("raw_path")
    if isinstance(raw, bytes):
        return raw.decode("latin-1").split("?", 1)[0]
    path = scope.get("path", "")
    return path if isinstance(path, str) else ""
