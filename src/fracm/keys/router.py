"""The ``jwks_uri`` endpoint (OIDC Core §10.1.1)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from fastapi import APIRouter
from fastapi.responses import JSONResponse

if TYPE_CHECKING:
    from fracm.keys.provider import KeyProvider

__all__ = ["jwks_router"]


def jwks_router(keys: KeyProvider, *, path: str = "/jwks") -> APIRouter:
    """Return a router serving the public signing keys as a JWK Set.

    The response is cacheable for 5 minutes and readable from any origin. Pre-published
    ``next`` keys keep caches correct across rotations.
    """
    router = APIRouter()

    @router.get(path, include_in_schema=True, summary="JSON Web Key Set")
    async def jwks() -> JSONResponse:
        return JSONResponse(
            {"keys": list(await keys.public_keys())},
            headers={
                "Cache-Control": "public, max-age=300",
                "Access-Control-Allow-Origin": "*",
            },
        )

    return router
