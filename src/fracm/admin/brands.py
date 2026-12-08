"""Administrative routes for user-access brands (feature 008 FR-027a; contracts/admin-api.md).

Every route inherits the admin router's required authorizer. Bodies use the admin
representation and are decoded by :mod:`fracm.brands.codec`; every write is validated as a
whole before it is stored (FR-028) and published before the response is sent (FR-029).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Annotated, Final

from fastapi import Depends, Query, Request, Response
from fastapi.responses import JSONResponse

from fracm.admin._http import Problem, expected_version, json_object
from fracm.admin.schemas import (
    AdminPrincipal,
    BrandBundleView,
    BrandPreview,
    BrandView,
    EndpointView,
    LinkView,
)
from fracm.brands.codec import (
    brand_from_json,
    bundle_from_json,
    endpoint_from_json,
    link_from_json,
    to_json,
)
from fracm.brands.errors import (
    BrandAlreadyExists,
    BrandDataError,
    BrandIfMatchRequired,
    BrandNotFound,
    BrandStoreConflict,
    BrandValidationError,
    BrandVersionConflict,
    BundleNotEmpty,
)
from fracm.brands.model import Severity
from fracm.brands.rules import bundle_url
from fracm.config.settings import normalize_base_url
from fracm.web import problem_response

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Sequence

    from fastapi import APIRouter
    from pydantic import JsonValue

    from fracm.brands.model import (
        Brand,
        BrandBundle,
        BrandData,
        BrandEndpoint,
        BrandIssue,
        DiscoveryLink,
    )
    from fracm.brands.service import BrandService

__all__ = ["MAX_BRAND_BODY_BYTES", "add_brand_routes"]

MAX_BRAND_BODY_BYTES: Final = 256 * 1024
"""Largest accepted admin brand body (plan.md, Principle V)."""

_NOT_FOUND: Final = {
    "bundle": "brand-bundle-not-found",
    "brand": "brand-not-found",
    "endpoint": "brand-endpoint-not-found",
    "link": "brand-link-not-found",
}


def _issues(issues: Sequence[BrandIssue]) -> list[dict[str, str]]:
    return [
        {"code": i.code, "path": i.path, "message": i.message, "severity": i.severity.value}
        for i in issues
    ]


def _invalid(issues: Sequence[BrandIssue]) -> Response:
    errors = [i for i in issues if i.severity is Severity.ERROR]
    return problem_response(
        422,
        "invalid-brand-data",
        f"the change breaks {len(errors)} rule(s)",
        issues=_issues(errors),
    )


async def _guard(call: Callable[[], Awaitable[Response]]) -> Response:
    """Run a handler and map brand errors to RFC 9457 problems."""
    try:
        return await call()
    except Problem as problem:
        return problem.response
    except (BrandDataError, BrandValidationError) as exc:
        return _invalid(exc.issues)
    except BrandNotFound as exc:
        return problem_response(404, _NOT_FOUND[exc.kind], f"no such {exc.kind}")
    except BrandAlreadyExists as exc:
        return problem_response(409, "already-exists", f"the {exc.kind} already exists")
    except BrandIfMatchRequired:
        return problem_response(428, "if-match-required", "send If-Match with the ETag")
    except BrandVersionConflict:
        return problem_response(412, "version-mismatch", "the entity changed; reload and retry")
    except BundleNotEmpty:
        return problem_response(
            422, "bundle-not-empty", "delete the bundle's brands, endpoints and links first"
        )
    except BrandStoreConflict:
        return problem_response(409, "concurrent-change", "brand data changed; retry")


async def _body(request: Request) -> dict[str, JsonValue]:
    """Return the JSON object body; 413 above :data:`MAX_BRAND_BODY_BYTES`."""
    declared = request.headers.get("content-length", "")
    too_large = problem_response(413, "body-too-large", "the body exceeds 256 KB")
    if declared.isdigit() and int(declared) > MAX_BRAND_BODY_BYTES:
        raise Problem(too_large)
    if len(await request.body()) > MAX_BRAND_BODY_BYTES:
        raise Problem(too_large)
    return await json_object(request)


def _optional_version(request: Request) -> int | None:
    return None if request.headers.get("if-match") is None else expected_version(request)


def _same_id(path_id: str, body_id: str) -> None:
    if path_id != body_id:
        raise Problem(problem_response(422, "id-mismatch", "the body id differs from the path"))


def _stamps(entity: Brand | BrandEndpoint | BrandBundle) -> dict[str, JsonValue]:
    return {
        "version": entity.version,
        "created_at": None if entity.created_at is None else entity.created_at.isoformat(),
        "updated_at": None if entity.updated_at is None else entity.updated_at.isoformat(),
    }


def _bundle_view(bundle: BrandBundle, data: BrandData, base_url: str) -> dict[str, JsonValue]:
    view = to_json(bundle)
    view.update(_stamps(bundle))
    view["url"] = bundle_url(bundle, base_url)
    view["changed_at"] = None if bundle.changed_at is None else bundle.changed_at.isoformat()
    view["brand_count"] = sum(1 for b in data.brands if b.bundle_id == bundle.id)
    view["endpoint_count"] = sum(1 for e in data.endpoints if e.bundle_id == bundle.id)
    return view


def _view(entity: Brand | BrandEndpoint) -> dict[str, JsonValue]:
    view = to_json(entity)
    view.update(_stamps(entity))
    return view


def _link_view(link: DiscoveryLink) -> dict[str, JsonValue]:
    view = to_json(link)
    view["version"] = link.version
    view["updated_at"] = None if link.updated_at is None else link.updated_at.isoformat()
    return view


def _entity(body: dict[str, JsonValue], version: int, *, status: int = 200) -> Response:
    return JSONResponse(body, status_code=status, headers={"ETag": f'"{version}"'})


def add_brand_routes(  # noqa: PLR0915 - one nested handler per route
    router: APIRouter,
    service: BrandService,
    principal: Callable[..., Awaitable[AdminPrincipal]],
) -> None:
    """Add the ``/brand-bundles`` and ``/brand-links`` routes to an administrative router."""
    base_url = service.publisher.base_url

    async def bundle_response(bundle_id: str, *, status: int = 200) -> Response:
        data = await service.data()
        bundle = next(b for b in data.bundles if b.id == bundle_id)
        return _entity(_bundle_view(bundle, data, base_url), bundle.version, status=status)

    # ------------------------------------------------------------------ bundles
    @router.get("/brand-bundles", response_model=list[BrandBundleView])
    async def list_brand_bundles() -> Response:
        """List every Brand Bundle."""
        data = await service.data()
        return JSONResponse([_bundle_view(b, data, base_url) for b in data.bundles])

    @router.post("/brand-bundles", status_code=201, response_model=BrandBundleView)
    async def create_brand_bundle(
        request: Request, admin: AdminPrincipal = Depends(principal)
    ) -> Response:
        """Create a Brand Bundle with the ``id`` from the body."""

        async def run() -> Response:
            bundle = bundle_from_json(await _body(request))
            saved = await service.put_bundle(
                bundle, expected_version=None, admin=admin.id, create_only=True
            )
            return await bundle_response(saved.id, status=201)

        return await _guard(run)

    @router.get("/brand-bundles/{bundle_id}", response_model=BrandBundleView)
    async def get_brand_bundle(bundle_id: str) -> Response:
        """Return one Brand Bundle with its ``ETag``."""

        async def run() -> Response:
            await service.get_bundle(bundle_id)
            return await bundle_response(bundle_id)

        return await _guard(run)

    @router.put("/brand-bundles/{bundle_id}", response_model=BrandBundleView)
    async def put_brand_bundle(
        bundle_id: str, request: Request, admin: AdminPrincipal = Depends(principal)
    ) -> Response:
        """Create (no ``If-Match``) or replace (``If-Match``) a Brand Bundle."""

        async def run() -> Response:
            version = _optional_version(request)
            bundle = bundle_from_json(await _body(request))
            _same_id(bundle_id, bundle.id)
            await service.put_bundle(bundle, expected_version=version, admin=admin.id)
            return await bundle_response(bundle_id, status=201 if version is None else 200)

        return await _guard(run)

    @router.delete("/brand-bundles/{bundle_id}", status_code=204)
    async def delete_brand_bundle(
        bundle_id: str, request: Request, admin: AdminPrincipal = Depends(principal)
    ) -> Response:
        """Delete an empty Brand Bundle. ``If-Match`` is required."""

        async def run() -> Response:
            await service.get_bundle(bundle_id)
            version = expected_version(request)
            await service.delete_bundle(bundle_id, expected_version=version, admin=admin.id)
            return Response(status_code=204)

        return await _guard(run)

    @router.get("/brand-bundles/{bundle_id}/preview", response_model=BrandPreview)
    async def preview_brand_bundle(bundle_id: str) -> Response:
        """Return the bundle as published from the stored data, and the rule warnings."""

        async def run() -> Response:
            bundle, warnings = await service.preview(bundle_id)
            return JSONResponse({"bundle": bundle, "warnings": _issues(warnings)})

        return await _guard(run)

    # ------------------------------------------------------------------ brands
    @router.get("/brand-bundles/{bundle_id}/brands", response_model=list[BrandView])
    async def list_brands(bundle_id: str) -> Response:
        """List the bundle's brands."""

        async def run() -> Response:
            return JSONResponse([_view(b) for b in await service.list_brands(bundle_id)])

        return await _guard(run)

    @router.post("/brand-bundles/{bundle_id}/brands", status_code=201, response_model=BrandView)
    async def create_brand(
        bundle_id: str, request: Request, admin: AdminPrincipal = Depends(principal)
    ) -> Response:
        """Create a brand with the ``id`` from the body."""

        async def run() -> Response:
            await service.get_bundle(bundle_id)
            brand = brand_from_json(await _body(request), bundle_id)
            saved = await service.put_brand(
                brand, expected_version=None, admin=admin.id, create_only=True
            )
            return _entity(_view(saved), saved.version, status=201)

        return await _guard(run)

    @router.get("/brand-bundles/{bundle_id}/brands/{brand_id}", response_model=BrandView)
    async def get_brand(bundle_id: str, brand_id: str) -> Response:
        """Return one brand with its ``ETag``."""

        async def run() -> Response:
            brand = await service.get_brand(bundle_id, brand_id)
            return _entity(_view(brand), brand.version)

        return await _guard(run)

    @router.put("/brand-bundles/{bundle_id}/brands/{brand_id}", response_model=BrandView)
    async def put_brand(
        bundle_id: str, brand_id: str, request: Request, admin: AdminPrincipal = Depends(principal)
    ) -> Response:
        """Create (no ``If-Match``) or replace (``If-Match``) a brand."""

        async def run() -> Response:
            version = _optional_version(request)
            brand = brand_from_json(await _body(request), bundle_id)
            _same_id(brand_id, brand.id)
            saved = await service.put_brand(brand, expected_version=version, admin=admin.id)
            return _entity(_view(saved), saved.version, status=201 if version is None else 200)

        return await _guard(run)

    @router.delete("/brand-bundles/{bundle_id}/brands/{brand_id}", status_code=204)
    async def delete_brand(
        bundle_id: str, brand_id: str, request: Request, admin: AdminPrincipal = Depends(principal)
    ) -> Response:
        """Delete a brand. ``If-Match`` is required."""

        async def run() -> Response:
            await service.get_brand(bundle_id, brand_id)
            version = expected_version(request)
            await service.delete_brand(
                bundle_id, brand_id, expected_version=version, admin=admin.id
            )
            return Response(status_code=204)

        return await _guard(run)

    # ------------------------------------------------------------------ endpoints
    @router.get("/brand-bundles/{bundle_id}/endpoints", response_model=list[EndpointView])
    async def list_brand_endpoints(bundle_id: str) -> Response:
        """List the bundle's endpoints."""

        async def run() -> Response:
            return JSONResponse([_view(e) for e in await service.list_endpoints(bundle_id)])

        return await _guard(run)

    @router.post(
        "/brand-bundles/{bundle_id}/endpoints", status_code=201, response_model=EndpointView
    )
    async def create_brand_endpoint(
        bundle_id: str, request: Request, admin: AdminPrincipal = Depends(principal)
    ) -> Response:
        """Create an endpoint with the ``id`` from the body."""

        async def run() -> Response:
            await service.get_bundle(bundle_id)
            endpoint = endpoint_from_json(await _body(request), bundle_id)
            saved = await service.put_endpoint(
                endpoint, expected_version=None, admin=admin.id, create_only=True
            )
            return _entity(_view(saved), saved.version, status=201)

        return await _guard(run)

    @router.get("/brand-bundles/{bundle_id}/endpoints/{endpoint_id}", response_model=EndpointView)
    async def get_brand_endpoint(bundle_id: str, endpoint_id: str) -> Response:
        """Return one endpoint with its ``ETag``."""

        async def run() -> Response:
            endpoint = await service.get_endpoint(bundle_id, endpoint_id)
            return _entity(_view(endpoint), endpoint.version)

        return await _guard(run)

    @router.put("/brand-bundles/{bundle_id}/endpoints/{endpoint_id}", response_model=EndpointView)
    async def put_brand_endpoint(
        bundle_id: str,
        endpoint_id: str,
        request: Request,
        admin: AdminPrincipal = Depends(principal),
    ) -> Response:
        """Create (no ``If-Match``) or replace (``If-Match``) an endpoint."""

        async def run() -> Response:
            version = _optional_version(request)
            endpoint = endpoint_from_json(await _body(request), bundle_id)
            _same_id(endpoint_id, endpoint.id)
            saved = await service.put_endpoint(endpoint, expected_version=version, admin=admin.id)
            return _entity(_view(saved), saved.version, status=201 if version is None else 200)

        return await _guard(run)

    @router.delete("/brand-bundles/{bundle_id}/endpoints/{endpoint_id}", status_code=204)
    async def delete_brand_endpoint(
        bundle_id: str,
        endpoint_id: str,
        request: Request,
        admin: AdminPrincipal = Depends(principal),
    ) -> Response:
        """Delete an endpoint. ``If-Match`` is required."""

        async def run() -> Response:
            await service.get_endpoint(bundle_id, endpoint_id)
            version = expected_version(request)
            await service.delete_endpoint(
                bundle_id, endpoint_id, expected_version=version, admin=admin.id
            )
            return Response(status_code=204)

        return await _guard(run)

    # ------------------------------------------------------------------ links
    @router.get("/brand-links", response_model=list[LinkView])
    async def list_brand_links() -> Response:
        """List every discovery link."""
        return JSONResponse([_link_view(x) for x in await service.list_links()])

    @router.put("/brand-links", response_model=LinkView)
    async def put_brand_link(
        request: Request, admin: AdminPrincipal = Depends(principal)
    ) -> Response:
        """Create (no ``If-Match``) or replace (``If-Match``) a served endpoint's link."""

        async def run() -> Response:
            version = _optional_version(request)
            link = link_from_json(await _body(request))
            saved = await service.put_link(link, expected_version=version, admin=admin.id)
            body = _link_view(saved)
            return _entity(body, saved.version, status=201 if version is None else 200)

        return await _guard(run)

    @router.delete("/brand-links", status_code=204)
    async def delete_brand_link(
        request: Request,
        fhir_base_url: Annotated[str, Query(min_length=1)],
        admin: AdminPrincipal = Depends(principal),
    ) -> Response:
        """Delete a discovery link. ``If-Match`` is required."""

        async def run() -> Response:
            base = normalize_base_url(fhir_base_url)
            await service.get_link(base)
            version = expected_version(request)
            await service.delete_link(base, expected_version=version, admin=admin.id)
            return Response(status_code=204)

        return await _guard(run)
