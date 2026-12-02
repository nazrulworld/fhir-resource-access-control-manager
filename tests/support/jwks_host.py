"""A controllable JWK Set host built on httpx.MockTransport."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

import anyio
import httpx

if TYPE_CHECKING:
    from pydantic import JsonValue


@dataclass
class JwksHost:
    """Serves a JWK Set and records requests."""

    jwks: dict[str, JsonValue]
    headers: dict[str, str] = field(default_factory=lambda: {"Cache-Control": "max-age=600"})
    status: int = 200
    content_type: str = "application/json"
    body: bytes | None = None
    delay: float = 0.0
    fail: bool = False
    calls: int = 0

    async def handler(self, request: httpx.Request) -> httpx.Response:
        self.calls += 1
        if self.delay:
            await anyio.sleep(self.delay)
        if self.fail:
            raise httpx.ConnectTimeout("timeout", request=request)
        content = self.body if self.body is not None else json.dumps(self.jwks).encode()
        return httpx.Response(
            self.status,
            content=content,
            headers={"Content-Type": self.content_type, **self.headers},
        )

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handler)
