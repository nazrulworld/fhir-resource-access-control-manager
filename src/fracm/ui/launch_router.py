"""``POST /launches``: create an EHR launch over HTTP (optional; research R8).

EHRs usually call :class:`~fracm.authz.LaunchService` in-process. This router is for EHRs that
run in another process. It is always behind the integrator's administrator authorizer.
"""

from __future__ import annotations

from datetime import timedelta
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import Field, ValidationError

from fracm.clients.errors import ClientUnavailable
from fracm.context import LaunchContext
from fracm.web.responses import no_store_headers, problem_response

if TYPE_CHECKING:
    from fracm.admin.router import AdminAuthorizer
    from fracm.admin.schemas import AdminPrincipal
    from fracm.authz.launches import LaunchService

__all__ = ["LaunchRequest", "launch_router"]


class LaunchRequest(LaunchContext):
    """The body of ``POST /launches``: the launch context plus who it is for."""

    client_id: str = Field(min_length=1, max_length=255)
    user_id: str | None = Field(default=None, max_length=255)
    ttl_seconds: int | None = Field(default=None, ge=10, le=3600)

    def context(self) -> LaunchContext:
        """Return only the launch context."""
        return LaunchContext.model_validate(
            self.model_dump(by_alias=True, exclude={"client_id", "user_id", "ttl_seconds"})
        )


def launch_router(
    launches: LaunchService, *, authorize: AdminAuthorizer, path: str = "/launches"
) -> APIRouter:
    """Return the launch-creation router.

    Args:
        launches: The launch service.
        authorize: **Required.** Authenticates the calling EHR (raise 401/403 to reject).
        path: The route path.
    """

    async def principal(request: Request) -> AdminPrincipal:
        return await authorize(request)

    router = APIRouter(tags=["SMART EHR launch"], dependencies=[Depends(principal)])

    @router.post(path, status_code=201, summary="Create an EHR launch")
    async def create_launch(request: Request) -> JSONResponse:
        try:
            raw: Any = await request.json()
            body = LaunchRequest.model_validate(raw)
        except ValueError as error:
            issues = (
                [
                    {
                        "field": ".".join(str(p) for p in e["loc"]),
                        "code": e["type"],
                        "message": e["msg"],
                    }
                    for e in error.errors()
                ]
                if isinstance(error, ValidationError)
                else []
            )
            return problem_response(
                400, "invalid-launch", "the launch request is invalid", issues=issues
            )
        ttl = None if body.ttl_seconds is None else timedelta(seconds=body.ttl_seconds)
        try:
            issued = await launches.create(
                body.client_id, body.context(), user_id=body.user_id, ttl=ttl
            )
        except ClientUnavailable:
            return problem_response(404, "unknown-client", "the client is unknown or not active")
        return JSONResponse(
            {"launch": issued.value, "expires_at": issued.expires_at.isoformat()},
            status_code=201,
            headers=no_store_headers(),
        )

    return router
