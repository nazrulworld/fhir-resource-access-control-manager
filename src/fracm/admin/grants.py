"""Administrative routes for listing and revoking grants (contracts/http-api.md "Grants")."""

from __future__ import annotations

from dataclasses import asdict
from typing import TYPE_CHECKING, Annotated

from fastapi import Depends, Query, Response
from fastapi.responses import JSONResponse

from fracm.admin.schemas import (
    AdminPrincipal,
    GrantRevokeRequest,
    GrantRevokeResponse,
    GrantViewModel,
)
from fracm.revocation import GrantAdministration, GrantFilter, GrantNotFound, InvalidGrantFilter
from fracm.web import no_store_headers, problem_response

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from fastapi import APIRouter

__all__ = ["add_grant_routes"]


def add_grant_routes(
    router: APIRouter,
    grants: GrantAdministration,
    principal: Callable[..., Awaitable[AdminPrincipal]],
) -> None:
    """Add ``GET /grants`` and ``POST /grants/revoke`` to an administrative router."""

    @router.get("/grants", response_model=list[GrantViewModel])
    async def list_grants(
        user_id: Annotated[str, Query(min_length=1)],
        client_id: Annotated[str | None, Query(min_length=1)] = None,
    ) -> Response:
        """List a user's active grants (FR-018b)."""
        views = await grants.list_grants(user_id=user_id, client_id=client_id)
        body = [GrantViewModel(**asdict(v)).model_dump(mode="json") for v in views]
        return JSONResponse(body, headers=no_store_headers())

    @router.post("/grants/revoke", response_model=GrantRevokeResponse)
    async def revoke_grants(
        body: GrantRevokeRequest, admin: AdminPrincipal = Depends(principal)
    ) -> Response:
        """Revoke one grant, a user's grants, or a client's grants (FR-018a)."""
        try:
            chosen = GrantFilter(
                grant_id=body.grant_id, user_id=body.user_id, client_id=body.client_id
            )
            count = await grants.revoke(chosen, actor=admin.id)
        except InvalidGrantFilter as exc:
            return problem_response(400, "invalid-revocation-filter", str(exc))
        except GrantNotFound as exc:
            return problem_response(404, "grant-not-found", str(exc))
        return JSONResponse(GrantRevokeResponse(revoked=count).model_dump())
