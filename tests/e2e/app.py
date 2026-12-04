"""A SMART server application for end-to-end tests."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from fastapi import FastAPI

from fracm.authz import PatientSummary
from fracm.server import smart_server
from fracm.storage.ports import SystemClock
from tests.support.app import static_authorizer
from tests.support.authz import KEYS, FakeAuthenticator, FakeDirectory, Recorder
from tests.support.clients import FAST_HASHER, public_draft, registry_settings

if TYPE_CHECKING:
    import httpx

    from fracm.appstate import AppStateStore
    from fracm.config import AuthorizationServerSettings
    from fracm.keys import KeyProvider
    from fracm.server import SmartServer
    from fracm.storage import SessionProvider

SCOPE = "launch launch/patient launch/encounter patient/*.rs openid fhirUser offline_access"


@dataclass
class TestServer:
    app: FastAPI
    server: SmartServer
    authenticator: FakeAuthenticator
    directory: FakeDirectory
    recorder: Recorder


async def build_app(
    sessions: SessionProvider,
    settings: AuthorizationServerSettings | None = None,
    keys: KeyProvider | None = None,
    jwks_transport: httpx.AsyncBaseTransport | None = None,
    *,
    register_client: bool = True,
    client_scope: str = SCOPE,
    app_state_store: AppStateStore | None = None,
) -> TestServer:
    """Wire a server with client ``app`` (public), user ``alice`` and two patients."""
    chosen = settings or registry_settings(extra_auth_methods=("client_secret_post",))
    authenticator = FakeAuthenticator(SystemClock())  # type: ignore[arg-type]
    authenticator.add("alice")
    directory = FakeDirectory()
    directory.patients["alice"] = [PatientSummary("p1", "Ann Smith"), PatientSummary("p2", "Bob")]
    recorder = Recorder()
    server = smart_server(
        settings=chosen,
        sessions=sessions,
        keys=keys or KEYS,
        authenticator=authenticator,
        directory=directory,
        events=[recorder],
        launch_api_authorizer=static_authorizer,
        jwks_transport=jwks_transport,
        app_state_store=app_state_store,
    )
    server.clients.hasher = FAST_HASHER
    if register_client:
        await server.clients.create(public_draft(client_id="app", scope=client_scope), actor=None)
    await server.startup()
    app = FastAPI()
    for router in server.routers:
        app.include_router(router)
    return TestServer(app, server, authenticator, directory, recorder)
