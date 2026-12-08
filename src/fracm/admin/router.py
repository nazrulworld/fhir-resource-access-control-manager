"""The administrative HTTP API (FR-016; contracts/http-api.md §2).

The router cannot be built without an authorizer: ``authorize`` is a required keyword
argument and runs as a router-wide dependency on every route. Errors are RFC 9457
``application/problem+json``.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import timedelta
from typing import TYPE_CHECKING, Annotated, TypeAlias
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import JSONResponse

from fracm.admin._http import Problem, expected_version, json_object
from fracm.admin.brands import add_brand_routes
from fracm.admin.grants import add_grant_routes
from fracm.admin.resource_servers import add_resource_server_routes
from fracm.admin.schemas import (
    AdminPrincipal,
    ClientCreated,
    ClientPage,
    ClientView,
    InitialAccessTokenCreate,
    InitialAccessTokenIssued,
    InitialAccessTokenView,
    RotateSecretRequest,
    RotateSecretResponse,
)
from fracm.clients import (
    ClientConflictError,
    ClientNotFound,
    ClientStatus,
    ClientType,
    ClientValidationCode,
    ClientValidationError,
    DuplicateClientError,
    InvalidCursorError,
    client_to_metadata,
    draft_from_metadata,
)
from fracm.registration.errors import UnknownProfileError
from fracm.web import no_store_headers, problem_response

if TYPE_CHECKING:
    from pydantic import JsonValue

    from fracm.brands.service import BrandService
    from fracm.clients import Client, ClientService
    from fracm.clients.ports import InitialAccessToken
    from fracm.registration import RegistrationService
    from fracm.resource_servers import ResourceServerService
    from fracm.revocation import GrantAdministration

__all__ = ["AdminAuthorizer", "admin_router"]

AdminAuthorizer: TypeAlias = Callable[[Request], Awaitable[AdminPrincipal]]
"""Authenticates the administrator. Raise ``HTTPException(401 or 403)`` to reject."""


def _etag(client: Client) -> str:
    return f'"{client.version}"'


def _validation_problem(exc: ClientValidationError) -> Response:
    issues = [{"field": i.field, "code": str(i.code), "message": i.message} for i in exc.issues]
    return problem_response(
        400, "invalid-client", "the client registration is invalid", issues=issues
    )


def _client_response(
    client: Client, *, status: int = 200, extra: dict[str, JsonValue] | None = None
) -> JSONResponse:
    body = client_to_metadata(client, admin=True)
    headers = {"ETag": _etag(client)}
    if extra:
        body.update(extra)
        headers.update(no_store_headers())
    return JSONResponse(body, status_code=status, headers=headers)


def _iat_view(token: InitialAccessToken) -> dict[str, JsonValue]:
    return InitialAccessTokenView(
        id=token.id,
        profile=token.profile,
        max_uses=token.max_uses,
        uses=token.uses,
        expires_at=token.expires_at,
        created_at=token.created_at,
        description=token.description,
        revoked_at=token.revoked_at,
        created_by=token.created_by,
    ).model_dump(mode="json")


async def _guard(call: Callable[[], Awaitable[Response]]) -> Response:
    """Run a handler and map fracm errors to problem responses."""
    try:
        return await call()
    except Problem as problem:
        return problem.response
    except ClientValidationError as exc:
        return _validation_problem(exc)
    except DuplicateClientError as exc:
        return problem_response(409, "duplicate-client-id", str(exc))
    except ClientNotFound as exc:
        return problem_response(404, "client-not-found", str(exc))
    except ClientConflictError:
        return problem_response(412, "version-mismatch", "the client changed; reload and retry")
    except InvalidCursorError:
        return problem_response(400, "invalid-cursor", "the pagination cursor is invalid")


def admin_router(
    clients: ClientService,
    registration: RegistrationService | None,
    *,
    authorize: AdminAuthorizer,
    resource_servers: ResourceServerService | None = None,
    grants: GrantAdministration | None = None,
    brands: BrandService | None = None,
) -> APIRouter:
    """Return the administrative router.

    Args:
        clients: The client registry service.
        registration: The registration service. When given, the initial access token routes
            are added.
        authorize: **Required.** Authenticates and authorizes the administrator on every
            route. Raise ``fastapi.HTTPException(401 or 403)`` to reject the request.
        resource_servers: When given, the ``/resource-servers`` routes are added
            (feature 004).
        grants: When given, ``GET /grants`` and ``POST /grants/revoke`` are added
            (feature 004).
        brands: When given, the ``/brand-bundles`` and ``/brand-links`` routes are added
            (feature 008).

    Returns:
        A router with the client routes, plus the initial access token routes when
        ``registration`` is given. Mount it under a path of your choice, for example
        ``app.include_router(admin_router(...), prefix="/admin")``.
    """

    async def principal(request: Request) -> AdminPrincipal:
        return await authorize(request)

    router = APIRouter(tags=["SMART client administration"], dependencies=[Depends(principal)])
    _add_client_routes(router, clients, principal)
    if registration is not None:
        _add_initial_access_token_routes(router, registration, principal)
    if resource_servers is not None:
        add_resource_server_routes(router, resource_servers)
    if grants is not None:
        add_grant_routes(router, grants, principal)
    if brands is not None:
        add_brand_routes(router, brands, principal)
    return router


def _add_client_routes(
    router: APIRouter,
    clients: ClientService,
    principal: Callable[[Request], Awaitable[AdminPrincipal]],
) -> None:

    @router.post("/clients", status_code=201, response_model=ClientCreated)
    async def create_client(
        request: Request, admin: AdminPrincipal = Depends(principal)
    ) -> Response:
        """Register a client. A symmetric client's secret is in the response, once."""

        async def run() -> Response:
            draft = draft_from_metadata(await json_object(request), admin=True)
            client, issued = await clients.create(draft, actor=admin.id)
            extra: dict[str, JsonValue] | None = None
            if issued is not None:
                extra = {"client_secret": issued.value.reveal()}
            response = _client_response(client, status=201, extra=extra)
            response.headers["Location"] = str(
                request.url_for("get_client", client_id=client.client_id)
            )
            return response

        return await _guard(run)

    @router.get("/clients", response_model=ClientPage)
    async def list_clients(
        status: Annotated[ClientStatus | None, Query()] = None,
        client_type: Annotated[ClientType | None, Query()] = None,
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
        cursor: Annotated[str | None, Query()] = None,
    ) -> Response:
        """List clients, oldest first, with keyset pagination."""

        async def run() -> Response:
            page = await clients.list(
                status=status, client_type=client_type, limit=limit, cursor=cursor
            )
            return JSONResponse(
                {
                    "items": [client_to_metadata(c, admin=True) for c in page.items],
                    "next_cursor": page.next_cursor,
                }
            )

        return await _guard(run)

    @router.get("/clients/{client_id}", response_model=ClientView, name="get_client")
    async def get_client(client_id: str) -> Response:
        """Return one client with its ``ETag``."""

        async def run() -> Response:
            return _client_response(await clients.get(client_id))

        return await _guard(run)

    @router.put("/clients/{client_id}", response_model=ClientView)
    async def replace_client(
        client_id: str, request: Request, admin: AdminPrincipal = Depends(principal)
    ) -> Response:
        """Replace a client. ``If-Match`` with the current ``ETag`` is required."""

        async def run() -> Response:
            version = expected_version(request)
            draft = draft_from_metadata(await json_object(request), admin=True)
            client = await clients.replace(
                client_id, draft, expected_version=version, actor=admin.id
            )
            return _client_response(client)

        return await _guard(run)

    @router.patch("/clients/{client_id}", response_model=ClientView)
    async def patch_client(
        client_id: str, request: Request, admin: AdminPrincipal = Depends(principal)
    ) -> Response:
        """Apply a JSON Merge Patch (RFC 7396). ``If-Match`` is required."""

        async def run() -> Response:
            version = expected_version(request)
            changes = await json_object(request)
            client = await clients.patch(
                client_id, changes, expected_version=version, actor=admin.id
            )
            return _client_response(client)

        return await _guard(run)

    @router.post("/clients/{client_id}/disable", response_model=ClientView)
    async def disable_client(
        client_id: str, admin: AdminPrincipal = Depends(principal)
    ) -> Response:
        """Disable a client. It can no longer authenticate."""

        async def run() -> Response:
            return _client_response(
                await clients.set_status(client_id, ClientStatus.DISABLED, actor=admin.id)
            )

        return await _guard(run)

    @router.post("/clients/{client_id}/enable", response_model=ClientView)
    async def enable_client(client_id: str, admin: AdminPrincipal = Depends(principal)) -> Response:
        """Re-enable a disabled client."""

        async def run() -> Response:
            return _client_response(
                await clients.set_status(client_id, ClientStatus.ACTIVE, actor=admin.id)
            )

        return await _guard(run)

    @router.post("/clients/{client_id}/rotate-secret", response_model=RotateSecretResponse)
    async def rotate_secret(
        client_id: str,
        body: RotateSecretRequest | None = None,
        admin: AdminPrincipal = Depends(principal),
    ) -> Response:
        """Issue a new secret for a symmetric client. The new secret is returned once."""

        async def run() -> Response:
            grace = timedelta(seconds=body.grace_period_seconds if body else 0)
            try:
                issued = await clients.rotate_secret(client_id, grace_period=grace, actor=admin.id)
            except ClientValidationError as exc:
                if exc.issues[0].code is ClientValidationCode.AUTH_METHOD_MISMATCH:
                    return problem_response(
                        409, "not-symmetric", "only symmetric clients have secrets"
                    )
                raise  # pragma: no cover - rotate_secret raises no other validation errors
            expires = int(issued.expires_at.timestamp()) if issued.expires_at else 0
            return JSONResponse(
                {"client_secret": issued.value.reveal(), "client_secret_expires_at": expires},
                headers=no_store_headers(),
            )

        return await _guard(run)

    @router.delete("/clients/{client_id}", status_code=204)
    async def delete_client(client_id: str, admin: AdminPrincipal = Depends(principal)) -> Response:
        """Delete a client and its registration access token."""

        async def run() -> Response:
            await clients.delete(client_id, actor=admin.id)
            return Response(status_code=204)

        return await _guard(run)


def _add_initial_access_token_routes(
    router: APIRouter,
    service: RegistrationService,
    principal: Callable[[Request], Awaitable[AdminPrincipal]],
) -> None:
    @router.post("/initial-access-tokens", status_code=201, response_model=InitialAccessTokenIssued)
    async def issue_initial_access_token(
        body: InitialAccessTokenCreate, admin: AdminPrincipal = Depends(principal)
    ) -> Response:
        """Issue an initial access token for dynamic registration. Shown once."""
        try:
            issued = await service.issue_initial_access_token(
                profile=body.profile,
                max_uses=body.max_uses,
                expires_in=timedelta(seconds=body.expires_in),
                description=body.description,
                actor=admin.id,
            )
        except UnknownProfileError as exc:
            return problem_response(400, "unknown-profile", str(exc))
        return JSONResponse(
            {**_iat_view(issued.token), "token": issued.value.reveal()},
            status_code=201,
            headers=no_store_headers(),
        )

    @router.get("/initial-access-tokens", response_model=list[InitialAccessTokenView])
    async def list_initial_access_tokens() -> Response:
        """List initial access tokens. Token values are never shown."""
        return JSONResponse([_iat_view(t) for t in await service.list_initial_access_tokens()])

    @router.delete("/initial-access-tokens/{token_id}", status_code=204)
    async def revoke_initial_access_token(token_id: UUID) -> Response:
        """Revoke an initial access token."""
        if not await service.revoke_initial_access_token(token_id):
            return problem_response(404, "token-not-found", "no such initial access token")
        return Response(status_code=204)
