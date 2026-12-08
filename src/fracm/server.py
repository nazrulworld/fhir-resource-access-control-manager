"""One-call wiring of a SMART authorization server (convenience over the individual routers).

Example:
    .. code-block:: python

        server = smart_server(
            settings=settings,
            sessions=session_provider(engine),
            keys=DatabaseKeyProvider(settings=settings.keys, sessions=sessions),
            authenticator=MyAuthenticator(),
            directory=MyDirectory(),
        )
        app = FastAPI(lifespan=server.lifespan)
        for router in server.routers:
            app.include_router(router)

Mounting endpoints individually (FR-021):
    Every endpoint is also available on its own: ``token_router`` with
    ``GrantHandler(..., client_credentials=ClientCredentialsGrant(...))`` for backend services,
    :func:`fracm.introspection.router.introspection_router` and
    :func:`fracm.revocation.router.revocation_router`. Discovery advertises
    ``introspection_endpoint`` and ``revocation_endpoint`` whenever the settings name them, so
    set those URLs only for endpoints you actually mount. :func:`smart_server` follows that rule
    automatically.
"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import timedelta
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

import anyio

from fracm.appstate import AppStateService, app_state_router
from fracm.authz import AuthorizationService
from fracm.brands import BrandPublisher, BrandService, brand_bundle_router
from fracm.clients import ClientService
from fracm.config import ConfigurationError, GuardEndpoint, GuardSettings
from fracm.discovery import discovery_router
from fracm.guard import Guard, InProcessValidator
from fracm.introspection import IntrospectionService
from fracm.introspection.router import introspection_router
from fracm.jose import JwksFetcher
from fracm.jose.resolver import ClientKeyResolver
from fracm.keys.router import jwks_router
from fracm.resource_servers import ResourceServerService
from fracm.revocation import GrantAdministration, RevocationService
from fracm.revocation.router import revocation_router
from fracm.scopes import NegotiationPolicy
from fracm.token_endpoint import (
    ClientAuthenticator,
    ClientCredentialsGrant,
    GrantHandler,
    PrivateKeyJwtVerifier,
)
from fracm.token_endpoint.router import token_router
from fracm.tokens import TokenInspector, TokenService
from fracm.ui.environment import UiState
from fracm.ui.launch_router import launch_router
from fracm.ui.router import ui_router

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, Sequence

    import httpx
    from fastapi import APIRouter, FastAPI

    from fracm.admin.router import AdminAuthorizer
    from fracm.appstate import AppStateEventListener, AppStateStore
    from fracm.authz import (
        AuthorizationEventListener,
        ConsentPolicy,
        LaunchAuthorizer,
        ScopePolicy,
        UserAuthenticator,
        UserDirectory,
    )
    from fracm.brands import BrandEventListener, BrandStore
    from fracm.config import AuthorizationServerSettings
    from fracm.guard import (
        GuardEventListener,
        OperationPolicy,
        SharedResourcePolicy,
        UserAccessPolicy,
    )
    from fracm.keys import KeyProvider
    from fracm.storage.ports import Clock, SessionProvider
    from fracm.token_endpoint import AssertionVerifier

__all__ = ["SmartServer", "smart_server"]

_log = logging.getLogger("fracm.server")


def _path(url: str | None, name: str) -> str:
    if url is None:
        msg = f"smart_server requires AuthorizationServerSettings.{name}"
        raise ConfigurationError((msg,))
    return urlsplit(url).path or "/"


@dataclass
class SmartServer:
    """The wired services and routers of a SMART authorization server.

    Attributes:
        key_check_interval: How often :meth:`lifespan` calls the key provider's
            ``ensure_current`` (rotation and retirement). None disables the timer.
        inspector: Recognises this server's tokens (shared by introspection, revocation and
            resource-server guards).
        resource_servers: The resource-server registry; set when ``introspection_endpoint``
            is configured. Pass it to :func:`fracm.admin.admin_router` to manage it.
        revocation: Client-initiated revocation (RFC 7009), framework-free.
        grants: Administrative grant listing and bulk revocation; pass it to
            :func:`fracm.admin.admin_router`.
        settings: The settings the server was built with (used by :meth:`guard`).
        app_state: SMART App State (experimental, feature 006); set when
            ``settings.app_state.enabled``. Schedule its ``cleanup()`` daily.
        brands: User-access brand administration (feature 008); set when
            ``settings.brands.enabled``. Pass it to :func:`fracm.admin.admin_router`.
        brand_publisher: Publishes the Brand Bundles; set when ``settings.brands.enabled``.
    """

    clients: ClientService
    tokens: TokenService
    authz: AuthorizationService
    keys: KeyProvider
    ui: UiState
    routers: list[APIRouter] = field(default_factory=list["APIRouter"])
    key_check_interval: timedelta | None = timedelta(hours=1)
    inspector: TokenInspector | None = None
    resource_servers: ResourceServerService | None = None
    revocation: RevocationService | None = None
    grants: GrantAdministration | None = None
    settings: AuthorizationServerSettings | None = None
    app_state: AppStateService | None = None
    brands: BrandService | None = None
    brand_publisher: BrandPublisher | None = None

    def guard(
        self,
        endpoints: Sequence[GuardEndpoint] | None = None,
        *,
        operation_policy: OperationPolicy | None = None,
        user_access_policy: UserAccessPolicy | None = None,
        shared_resource_policy: SharedResourcePolicy | None = None,
        events: Sequence[GuardEventListener] = (),
    ) -> Guard:
        """Return a resource-server guard validating against this server's own token records.

        Validation is in process (feature 004 ``TokenInspector``), so revocation is immediate.
        Wrap the FHIR application with :class:`fracm.guard.GuardMiddleware` using it.

        Args:
            endpoints: The FHIR base URLs to protect; defaults to this server's endpoints, with
                ``Basic`` excluded where App State is mounted under the FHIR base.
            operation_policy: See :class:`fracm.guard.Guard`.
            user_access_policy: See :class:`fracm.guard.Guard`.
            shared_resource_policy: See :class:`fracm.guard.Guard`.
            events: Receive a guard event per decision.

        Raises:
            ConfigurationError: If the server was not built by :func:`smart_server`.
        """
        if self.settings is None or self.inspector is None or self.settings.issuer is None:
            msg = "SmartServer.guard requires a server built by smart_server"
            raise ConfigurationError((msg,))
        mounted: frozenset[str] = (
            frozenset(self.app_state.settings.fhir_base_urls)
            if self.app_state is not None and self.app_state.settings.url is None
            else frozenset()
        )
        chosen = endpoints or tuple(
            GuardEndpoint(
                base_url=e.base_url,
                fhir_version=e.fhir_version,
                # App State under the FHIR base enforces its own access control (research R10).
                excluded_paths=("Basic",) if e.base_url in mounted else (),
            )
            for e in self.settings.endpoints
        )
        guard_settings = GuardSettings(
            issuer=self.settings.issuer,
            endpoints=tuple(chosen),
            validation="in-process",
            allow_http_loopback=self.settings.allow_http_loopback,
        )
        return Guard(
            settings=guard_settings,
            validator=InProcessValidator(self.inspector),
            operation_policy=operation_policy,
            user_access_policy=user_access_policy,
            shared_resource_policy=shared_resource_policy,
            events=events,
        )

    async def _ensure_keys(self) -> None:
        ensure = getattr(self.keys, "ensure_current", None)
        if ensure is not None:
            await ensure()

    async def startup(self) -> None:
        """Load the UI and make sure signing keys exist (fail closed). Call once at startup.

        With brands enabled, an empty brand store is seeded from ``brands.seed`` and the first
        publication runs. Invalid stored brand data does not stop startup: bundles answer 503
        and discovery omits the brand fields until the data is fixed (feature 008 R6).
        """
        await self.ui.load()
        await self._ensure_keys()
        if self.brands is not None and self.settings is not None:
            await self.brands.seed_if_empty(self.settings.brands.seed)
            await self.brands.publisher.refresh()

    async def check_keys_forever(self) -> None:
        """Run ``ensure_current`` every ``key_check_interval``; failures are logged, not fatal.

        At startup a key failure stops the application (fail closed). Later, a failing check
        keeps the already-loaded keys and is retried at the next interval.
        """
        assert self.key_check_interval is not None  # noqa: S101
        while True:
            await anyio.sleep(self.key_check_interval.total_seconds())
            try:
                await self._ensure_keys()
            except Exception:
                _log.exception("periodic signing key check failed")

    @asynccontextmanager
    async def lifespan(self, app: FastAPI) -> AsyncGenerator[None]:
        """A FastAPI ``lifespan``: :meth:`startup`, the periodic key check and brand refresh."""
        del app
        await self.startup()
        async with anyio.create_task_group() as group:
            if self.key_check_interval is not None:
                group.start_soon(self.check_keys_forever)
            if self.brand_publisher is not None:
                group.start_soon(self.brand_publisher.refresh_forever)
            yield
            group.cancel_scope.cancel()


def smart_server(
    *,
    settings: AuthorizationServerSettings,
    sessions: SessionProvider,
    keys: KeyProvider,
    authenticator: UserAuthenticator,
    directory: UserDirectory,
    clients: ClientService | None = None,
    consent: ConsentPolicy | None = None,
    scope_policy: ScopePolicy | None = None,
    launch_authorizer: LaunchAuthorizer | None = None,
    assertions: AssertionVerifier | None = None,
    launch_api_authorizer: AdminAuthorizer | None = None,
    resource_servers: ResourceServerService | None = None,
    jwks_transport: httpx.AsyncBaseTransport | None = None,
    events: Sequence[AuthorizationEventListener] = (),
    negotiation_policy: NegotiationPolicy = NegotiationPolicy.LENIENT,
    app_state_store: AppStateStore | None = None,
    app_state_events: Sequence[AppStateEventListener] = (),
    brand_store: BrandStore | None = None,
    brand_events: Sequence[BrandEventListener] = (),
    clock: Clock | None = None,
) -> SmartServer:
    """Wire discovery, ``/jwks``, ``/authorize`` with its UI, and ``/token``.

    Route paths are taken from the configured URLs (``jwks_uri``, ``authorization_endpoint``
    and ``token_endpoint``). ``POST /launches`` is added only when ``launch_api_authorizer``
    is given. ``private_key_jwt`` is verified with a :class:`PrivateKeyJwtVerifier` unless
    ``assertions`` is given; ``jwks_transport`` overrides the SSRF-safe transport used to
    fetch client ``jwks_uri`` documents (tests only).

    The ``client_credentials`` grant is wired when ``settings.backend_services_enabled`` is
    true. ``negotiation_policy`` applies to both user-facing and backend scope negotiation.

    The introspection endpoint is mounted at the path of ``introspection_endpoint`` when it is
    set, authenticating callers against ``resource_servers`` (a new in-storage registry by
    default). The revocation endpoint is mounted at the path of ``revocation_endpoint`` when it
    is set, authenticating clients exactly as ``/token`` does. Discovery advertises exactly the
    endpoints mounted here (FR-020).

    App State (experimental, feature 006) is mounted when ``settings.app_state.enabled``; it
    then needs ``app_state_store`` (there is no silent in-memory default for production data).

    User-access brands (feature 008) are published when ``settings.brands.enabled``; they need
    ``brand_store`` (for example :class:`fracm.db.SqlBrandStore`). Discovery then advertises
    each linked endpoint's bundle and primary brand.

    Raises:
        ConfigurationError: When App State is enabled without ``app_state_store``, or brands
            without ``brand_store``.
    """
    registry = clients or ClientService(settings=settings, sessions=sessions, clock=clock)
    tokens = TokenService(settings=settings, keys=keys, sessions=sessions, clock=clock)
    authz = AuthorizationService(
        settings=settings,
        clients=registry,
        sessions=sessions,
        tokens=tokens,
        authenticator=authenticator,
        directory=directory,
        consent=consent,
        scope_policy=scope_policy,
        launch_authorizer=launch_authorizer,
        events=events,
        negotiation_policy=negotiation_policy,
        clock=clock,
    )
    if assertions is None:
        fetcher = JwksFetcher(settings.jwks_fetch, transport=jwks_transport, clock=clock)
        assertions = PrivateKeyJwtVerifier(
            settings=settings,
            clients=registry,
            resolver=ClientKeyResolver(registry, fetcher),
            sessions=sessions,
            clock=clock,
        )
    backend = (
        ClientCredentialsGrant(
            settings=settings,
            tokens=tokens,
            negotiation_policy=negotiation_policy,
            events=events,
            clock=clock,
        )
        if settings.backend_services_enabled
        else None
    )
    client_auth = ClientAuthenticator(clients=registry, assertions=assertions)
    ui = UiState(settings.ui)
    publisher, brands = _brands(settings, brand_store, brand_events, clock)
    routers = [
        discovery_router(settings, brands=publisher),
        jwks_router(keys, path=_path(settings.jwks_uri, "jwks_uri")),
        ui_router(
            authz, ui, prefix=_path(settings.authorization_endpoint, "authorization_endpoint")
        ),
        token_router(
            GrantHandler(authz=authz, tokens=tokens, client_credentials=backend),
            client_auth,
            path=_path(settings.token_endpoint, "token_endpoint"),
        ),
    ]
    if launch_api_authorizer is not None:
        routers.append(launch_router(authz.launches, authorize=launch_api_authorizer))
    inspector = TokenInspector(settings=settings, keys=keys, sessions=sessions, clock=clock)
    if settings.introspection_endpoint is not None:
        resource_servers = resource_servers or ResourceServerService(
            settings=settings, sessions=sessions, clock=clock
        )
        introspection = IntrospectionService(
            settings=settings, inspector=inspector, events=events, clock=clock
        )
        routers.append(
            introspection_router(
                introspection,
                resource_servers,
                path=_path(settings.introspection_endpoint, "introspection_endpoint"),
            )
        )
    revocation = RevocationService(inspector=inspector, tokens=tokens, events=events, clock=clock)
    if settings.revocation_endpoint is not None:
        routers.append(
            revocation_router(
                revocation,
                client_auth,
                path=_path(settings.revocation_endpoint, "revocation_endpoint"),
            )
        )
    app_state = None
    if settings.app_state.enabled:
        if app_state_store is None:
            msg = "app_state.enabled requires app_state_store (for example SqlAppStateStore)"
            raise ConfigurationError((msg,))
        app_state = AppStateService(
            settings=settings.app_state.model_copy(
                update={"fhir_base_urls": settings.app_state_bases}
            ),
            store=app_state_store,
            validator=InProcessValidator(inspector),
            clients=registry,
            events=app_state_events,
            clock=clock,
        )
        routers.append(app_state_router(app_state))
    if publisher is not None:
        routers.append(brand_bundle_router(publisher))
    return SmartServer(
        registry,
        tokens,
        authz,
        keys,
        ui,
        routers,
        inspector=inspector,
        resource_servers=resource_servers,
        revocation=revocation,
        grants=GrantAdministration(sessions=sessions, events=events, clock=clock),
        settings=settings,
        app_state=app_state,
        brands=brands,
        brand_publisher=publisher,
    )


def _brands(
    settings: AuthorizationServerSettings,
    store: BrandStore | None,
    events: Sequence[BrandEventListener],
    clock: Clock | None,
) -> tuple[BrandPublisher | None, BrandService | None]:
    if not settings.brands.enabled:
        return None, None
    if store is None:
        msg = "brands.enabled requires brand_store (for example SqlBrandStore)"
        raise ConfigurationError((msg,))
    publisher = BrandPublisher(settings=settings, store=store, events=events, clock=clock)
    return publisher, BrandService(publisher=publisher, store=store, events=events, clock=clock)
