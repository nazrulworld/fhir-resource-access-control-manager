"""ASGI test application wiring discovery, admin and registration routers."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import httpx
from fastapi import FastAPI, HTTPException, Request

from fracm.admin import AdminPrincipal, admin_router
from fracm.clients import ClientService, SessionProvider
from fracm.discovery import discovery_router
from fracm.registration import RegistrationGuard, RegistrationService, registration_router
from tests.support.clients import FAST_HASHER, FakeClock, RecordingListener, registry_settings

if TYPE_CHECKING:
    from fracm.config import AuthorizationServerSettings

ADMIN_TOKEN = "admin-token"
ADMIN = {"Authorization": f"Bearer {ADMIN_TOKEN}"}


async def static_authorizer(request: Request) -> AdminPrincipal:
    """Accept only the test admin token."""
    if request.headers.get("authorization") != f"Bearer {ADMIN_TOKEN}":
        raise HTTPException(status_code=401, detail="unauthorized")
    return AdminPrincipal(id="admin-1")


@dataclass
class AppHarness:
    app: FastAPI
    clients: ClientService
    registration: RegistrationService
    listener: RecordingListener
    clock: FakeClock

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            transport=httpx.ASGITransport(self.app), base_url="https://auth.example.org"
        )


def build_app(
    sessions: SessionProvider,
    *,
    settings: AuthorizationServerSettings | None = None,
    before_register: RegistrationGuard | None = None,
) -> AppHarness:
    settings = settings or registry_settings()
    clock = FakeClock()
    listener = RecordingListener()
    clients = ClientService(
        settings=settings, sessions=sessions, events=[listener], hasher=FAST_HASHER, clock=clock
    )
    registration = RegistrationService(clients)
    app = FastAPI()
    app.include_router(discovery_router(settings))
    app.include_router(
        admin_router(clients, registration, authorize=static_authorizer), prefix="/admin"
    )
    app.include_router(registration_router(registration, before_register=before_register))
    return AppHarness(app, clients, registration, listener, clock)
