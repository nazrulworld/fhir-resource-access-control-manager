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
"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import timedelta
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

import anyio

from fracm.authz import AuthorizationService
from fracm.clients import ClientService
from fracm.config import ConfigurationError
from fracm.discovery import discovery_router
from fracm.jose import JwksFetcher
from fracm.jose.resolver import ClientKeyResolver
from fracm.keys.router import jwks_router
from fracm.token_endpoint import ClientAuthenticator, GrantHandler, PrivateKeyJwtVerifier
from fracm.token_endpoint.router import token_router
from fracm.tokens import TokenService
from fracm.ui.environment import UiState
from fracm.ui.launch_router import launch_router
from fracm.ui.router import ui_router

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, Sequence

    import httpx
    from fastapi import APIRouter, FastAPI

    from fracm.admin.router import AdminAuthorizer
    from fracm.authz import (
        AuthorizationEventListener,
        ConsentPolicy,
        LaunchAuthorizer,
        ScopePolicy,
        UserAuthenticator,
        UserDirectory,
    )
    from fracm.config import AuthorizationServerSettings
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
    """

    clients: ClientService
    tokens: TokenService
    authz: AuthorizationService
    keys: KeyProvider
    ui: UiState
    routers: list[APIRouter] = field(default_factory=list["APIRouter"])
    key_check_interval: timedelta | None = timedelta(hours=1)

    async def _ensure_keys(self) -> None:
        ensure = getattr(self.keys, "ensure_current", None)
        if ensure is not None:
            await ensure()

    async def startup(self) -> None:
        """Load the UI and make sure signing keys exist (fail closed). Call once at startup."""
        await self.ui.load()
        await self._ensure_keys()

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
        """A FastAPI ``lifespan``: :meth:`startup`, then the periodic key check."""
        del app
        await self.startup()
        async with anyio.create_task_group() as group:
            if self.key_check_interval is not None:
                group.start_soon(self.check_keys_forever)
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
    jwks_transport: httpx.AsyncBaseTransport | None = None,
    events: Sequence[AuthorizationEventListener] = (),
    clock: Clock | None = None,
) -> SmartServer:
    """Wire discovery, ``/jwks``, ``/authorize`` with its UI, and ``/token``.

    Route paths are taken from the configured URLs (``jwks_uri``, ``authorization_endpoint``
    and ``token_endpoint``). ``POST /launches`` is added only when ``launch_api_authorizer``
    is given. ``private_key_jwt`` is verified with a :class:`PrivateKeyJwtVerifier` unless
    ``assertions`` is given; ``jwks_transport`` overrides the SSRF-safe transport used to
    fetch client ``jwks_uri`` documents (tests only).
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
    ui = UiState(settings.ui)
    routers = [
        discovery_router(settings),
        jwks_router(keys, path=_path(settings.jwks_uri, "jwks_uri")),
        ui_router(
            authz, ui, prefix=_path(settings.authorization_endpoint, "authorization_endpoint")
        ),
        token_router(
            GrantHandler(authz=authz, tokens=tokens),
            ClientAuthenticator(clients=registry, assertions=assertions),
            path=_path(settings.token_endpoint, "token_endpoint"),
        ),
    ]
    if launch_api_authorizer is not None:
        routers.append(launch_router(authz.launches, authorize=launch_api_authorizer))
    return SmartServer(registry, tokens, authz, keys, ui, routers)
