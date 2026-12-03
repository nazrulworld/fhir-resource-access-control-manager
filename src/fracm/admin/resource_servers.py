"""Administrative routes for resource servers (contracts/http-api.md "Resource servers")."""

from __future__ import annotations

from datetime import timedelta
from typing import TYPE_CHECKING

from fastapi import Request, Response
from fastapi.responses import JSONResponse

from fracm.admin._http import Problem, expected_version
from fracm.admin.schemas import (
    ResourceServerCreate,
    ResourceServerIssued,
    ResourceServerPatch,
    ResourceServerView,
    RotateCredentialRequest,
    RotateCredentialResponse,
)
from fracm.resource_servers import (
    IssuedCredential,
    ResourceServer,
    ResourceServerConflict,
    ResourceServerDraft,
    ResourceServerNotFound,
    ResourceServerService,
    ResourceServerStatus,
    ResourceServerValidationError,
)
from fracm.web import no_store_headers, problem_response

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from fastapi import APIRouter

__all__ = ["add_resource_server_routes"]


def _view(rs: ResourceServer) -> ResourceServerView:
    return ResourceServerView(
        id=rs.id,
        name=rs.name,
        fhir_base_urls=sorted(rs.fhir_base_urls),
        status=rs.status.value,
        created_at=rs.created_at,
        updated_at=rs.updated_at,
        previous_valid_until=rs.previous_valid_until,
    )


def _response(rs: ResourceServer) -> JSONResponse:
    return JSONResponse(_view(rs).model_dump(mode="json"), headers={"ETag": f'"{rs.version}"'})


def _issued(issued: IssuedCredential, *, status: int = 200, rotated: bool = False) -> JSONResponse:
    view = _view(issued.resource_server)
    body = (
        RotateCredentialResponse(
            resource_server=view,
            credential=issued.credential,
            previous_valid_until=issued.resource_server.previous_valid_until,
        )
        if rotated
        else ResourceServerIssued(resource_server=view, credential=issued.credential)
    )
    return JSONResponse(
        body.model_dump(mode="json"), status_code=status, headers=no_store_headers()
    )


async def _guard(call: Callable[[], Awaitable[Response]]) -> Response:
    try:
        return await call()
    except Problem as problem:
        return problem.response
    except ResourceServerNotFound as exc:
        return problem_response(404, "resource-server-not-found", str(exc))
    except ResourceServerConflict:
        return problem_response(412, "version-mismatch", "the resource server changed")
    except ResourceServerValidationError as exc:
        return problem_response(422, exc.code, str(exc))


def add_resource_server_routes(router: APIRouter, service: ResourceServerService) -> None:
    """Add the ``/resource-servers`` routes to an administrative router."""

    @router.post("/resource-servers", status_code=201, response_model=ResourceServerIssued)
    async def create_resource_server(body: ResourceServerCreate) -> Response:
        """Register a resource server. Its credential is returned once."""

        async def run() -> Response:
            draft = ResourceServerDraft(body.name, frozenset(body.fhir_base_urls))
            return _issued(await service.register(draft), status=201)

        return await _guard(run)

    @router.get("/resource-servers", response_model=list[ResourceServerView])
    async def list_resource_servers() -> Response:
        """List every resource server."""
        views = [_view(rs).model_dump(mode="json") for rs in await service.list()]
        return JSONResponse(views)

    @router.get("/resource-servers/{rs_id}", response_model=ResourceServerView)
    async def get_resource_server(rs_id: str) -> Response:
        """Return one resource server with its version as ``ETag``."""

        async def run() -> Response:
            return _response(await service.get(rs_id))

        return await _guard(run)

    @router.patch("/resource-servers/{rs_id}", response_model=ResourceServerView)
    async def patch_resource_server(
        rs_id: str, body: ResourceServerPatch, request: Request
    ) -> Response:
        """Change the name or FHIR base URLs. ``If-Match`` is required."""

        async def run() -> Response:
            version = expected_version(request)
            urls = None if body.fhir_base_urls is None else frozenset(body.fhir_base_urls)
            updated = await service.update(
                rs_id, name=body.name, fhir_base_urls=urls, expected_version=version
            )
            return _response(updated)

        return await _guard(run)

    @router.post(
        "/resource-servers/{rs_id}/rotate-credential", response_model=RotateCredentialResponse
    )
    async def rotate_credential(
        rs_id: str, body: RotateCredentialRequest | None = None
    ) -> Response:
        """Issue a new credential, returned once; the old one works for ``grace_seconds``."""

        async def run() -> Response:
            chosen = body or RotateCredentialRequest()
            grace = timedelta(seconds=chosen.grace_seconds)
            return _issued(await service.rotate_credential(rs_id, grace=grace), rotated=True)

        return await _guard(run)

    @router.post("/resource-servers/{rs_id}/disable", response_model=ResourceServerView)
    async def disable_resource_server(rs_id: str) -> Response:
        """Disable a resource server; it can no longer introspect."""

        async def run() -> Response:
            return _response(await service.set_status(rs_id, ResourceServerStatus.DISABLED))

        return await _guard(run)

    @router.post("/resource-servers/{rs_id}/enable", response_model=ResourceServerView)
    async def enable_resource_server(rs_id: str) -> Response:
        """Re-enable a resource server."""

        async def run() -> Response:
            return _response(await service.set_status(rs_id, ResourceServerStatus.ACTIVE))

        return await _guard(run)

    @router.delete("/resource-servers/{rs_id}", status_code=204)
    async def delete_resource_server(rs_id: str) -> Response:
        """Delete a resource server; its credentials stop working at once."""

        async def run() -> Response:
            await service.delete(rs_id)
            return Response(status_code=204)

        return await _guard(run)
