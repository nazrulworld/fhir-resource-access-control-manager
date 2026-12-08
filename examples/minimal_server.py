r"""A minimal SMART discovery + client registry server built with fracm (SC-005).

Run it::

    docker run -d --name fracm-pg -e POSTGRES_PASSWORD=fracm -p 5432:5432 postgres:17
    export FRACM_DATABASE_URL=postgresql+asyncpg://postgres:fracm@localhost:5432/postgres
    export FRACM_DEMO_ADMIN_TOKEN=change-me
    uv run python -m fracm.db upgrade
    uv run uvicorn examples.minimal_server:app --port 8000

Then::

    curl -s localhost:8000/fhir/.well-known/smart-configuration
    curl -s -X POST localhost:8000/admin/clients \
         -H "Authorization: Bearer $FRACM_DEMO_ADMIN_TOKEN" \
         -H 'Content-Type: application/json' \
         -d '{"redirect_uris":["https://app.example.org/cb"],"scope":"launch/patient patient/*.rs"}'

The static admin token is for demonstration only. Use your own authentication in production.

From a release download (``fracm-examples-X.Y.Z.zip``), run ``uv sync --locked`` in
the unpacked folder, then the same commands with ``minimal_server:app`` instead of
``examples.minimal_server:app``.
"""

from __future__ import annotations

import hmac
import os
from contextlib import asynccontextmanager
from typing import TYPE_CHECKING

from fastapi import FastAPI, HTTPException, Request

from fracm.admin import AdminPrincipal, admin_router
from fracm.clients import ClientService
from fracm.config import AuthorizationServerSettings, FhirEndpointSettings, RegistrationSettings
from fracm.db import create_engine, session_provider
from fracm.discovery import discovery_router
from fracm.registration import RegistrationService, registration_router
from fracm.scopes import parse_scopes

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator

BASE = os.environ.get("FRACM_PUBLIC_URL", "http://localhost:8000")
DATABASE_URL = os.environ["FRACM_DATABASE_URL"]
ADMIN_TOKEN = os.environ.get("FRACM_DEMO_ADMIN_TOKEN")
if not ADMIN_TOKEN:
    msg = "set FRACM_DEMO_ADMIN_TOKEN; the demo refuses to run an unprotected admin API"
    raise RuntimeError(msg)

# docs: start settings
settings = AuthorizationServerSettings(
    token_endpoint=f"{BASE}/token",
    authorization_endpoint=f"{BASE}/authorize",
    registration_endpoint=f"{BASE}/register",
    capabilities=frozenset(
        {
            "launch-standalone",
            "client-public",
            "client-confidential-symmetric",
            "context-standalone-patient",
            "permission-patient",
            "permission-v2",
        }
    ),
    registration=RegistrationSettings(enabled=True),
    allow_http_loopback=True,  # local demo only; the IG requires TLS
    endpoints=(
        FhirEndpointSettings(
            base_url=f"{BASE}/fhir", scopes_supported=parse_scopes("launch/patient patient/*.rs")
        ),
    ),
)
# docs: end settings

# docs: start services
engine = create_engine(DATABASE_URL)
clients = ClientService(settings=settings, sessions=session_provider(engine))
registration = RegistrationService(clients)
# docs: end services


# docs: start admin-authorizer
async def authorize(request: Request) -> AdminPrincipal:
    """Accept only the demo admin token (constant-time comparison)."""
    presented = request.headers.get("authorization", "").removeprefix("Bearer ")
    if not hmac.compare_digest(presented.encode(), str(ADMIN_TOKEN).encode()):
        raise HTTPException(status_code=401, detail="unauthorized")
    return AdminPrincipal(id="demo-admin")


# docs: end admin-authorizer


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncGenerator[None]:
    """Dispose of the connection pool on shutdown."""
    yield
    await engine.dispose()


# docs: start app
app = FastAPI(title="fracm minimal server", lifespan=lifespan)
app.include_router(discovery_router(settings))
app.include_router(admin_router(clients, registration, authorize=authorize), prefix="/admin")
app.include_router(registration_router(registration))
# docs: end app
