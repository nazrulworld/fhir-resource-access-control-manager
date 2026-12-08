r"""A runnable SMART authorization server built with fracm (features 003 and 004 demo).

Run it::

    docker run -d --name fracm-pg -e POSTGRES_PASSWORD=fracm -p 5432:5432 postgres:17
    export FRACM_DATABASE_URL=postgresql+asyncpg://postgres:fracm@localhost:5432/postgres
    export FRACM_DEMO_ADMIN_TOKEN=change-me
    export FRACM_MASTER_KEY=$(openssl rand -base64 32)
    export FRACM_DEMO_USERS='{"alice": {"password": "wonderland", "name": "Dr Alice",
        "fhirUser": "Practitioner/1", "patients": {"p1": "Ann Smith", "p2": "Bob Jones"}}}'
    uv run python -m fracm.db upgrade
    uv run uvicorn examples.smart_server:app --port 8000

Then register a public client through ``POST /admin/clients`` and point a SMART app at
``http://localhost:8000/fhir``. The sign-in page accepts the demo users.

Backend services, introspection and revocation are enabled too:

- register a backend service with ``POST /admin/clients`` (``grant_types:
  ["client_credentials"]``, a ``system/`` scope and a ``jwks``) and request tokens at ``/token``;
- register the FHIR server that will introspect with ``POST /admin/resource-servers``
  (``{"name": "FHIR", "fhir_base_urls": ["http://localhost:8000/fhir"]}``). The response holds
  its credential, shown only once; the FHIR server sends it to ``/introspect`` as
  ``Authorization: Bearer <credential>``;
- clients revoke tokens at ``/revoke``; ``POST /admin/grants/revoke`` revokes in bulk.

``/fhir`` itself is a small in-memory FHIR server (the guard's reference server, demo data for
patients ``p1`` and ``p2``) protected by the resource-server guard: try
``GET /fhir/Observation`` with a patient token and only that patient's data comes back.

SMART App State (experimental) is served at ``/appstate`` and advertised as an associated
endpoint of ``/fhir``. An app whose redirect URIs share one origin may store state under codes
of that origin, for example ``POST /appstate/Basic`` with ``code`` system
``https://app.example.org/state`` and subject ``http://localhost:8000/fhir/Patient/p1``.

**Development only**: the demo authenticator, the static admin token and plain HTTP on
localhost are refused or unsafe in production.

From a release download (``fracm-examples-X.Y.Z.zip``), run ``uv sync --locked`` in
the unpacked folder, then the same commands with ``smart_server:app`` instead of
``examples.smart_server:app``.
"""

from __future__ import annotations

import hmac
import json
import os
from contextlib import asynccontextmanager
from typing import TYPE_CHECKING, Any

from fastapi import FastAPI, HTTPException, Request
from pydantic import SecretStr

from fracm.admin import AdminPrincipal, admin_router
from fracm.authz import (
    AuthenticatedUser,
    DevUser,
    DevUserAuthenticator,
    EncounterSummary,
    FormField,
    LoginFailure,
    PatientSummary,
    RequestContext,
)
from fracm.config import (
    AppStateSettings,
    AuthorizationServerSettings,
    FhirEndpointSettings,
    GuardEndpoint,
    KeySettings,
    RegistrationSettings,
    UiSettings,
)
from fracm.db import SqlAppStateStore, create_engine, session_provider
from fracm.guard import GuardMiddleware
from fracm.guard.testing import ReferenceFhirServer
from fracm.keys import DatabaseKeyProvider
from fracm.registration import RegistrationService, registration_router
from fracm.server import smart_server

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, Mapping, Sequence

BASE = os.environ.get("FRACM_PUBLIC_URL", "http://localhost:8000")
DATABASE_URL = os.environ["FRACM_DATABASE_URL"]
ADMIN_TOKEN = os.environ.get("FRACM_DEMO_ADMIN_TOKEN")
MASTER_KEY = os.environ.get("FRACM_MASTER_KEY")
if not ADMIN_TOKEN or not MASTER_KEY:
    msg = "set FRACM_DEMO_ADMIN_TOKEN and FRACM_MASTER_KEY; the demo refuses to run without them"
    raise RuntimeError(msg)
USERS: dict[str, dict[str, Any]] = json.loads(os.environ.get("FRACM_DEMO_USERS", "{}"))

# docs: start settings
settings = AuthorizationServerSettings(
    issuer=BASE,
    jwks_uri=f"{BASE}/jwks",
    authorization_endpoint=f"{BASE}/authorize",
    token_endpoint=f"{BASE}/token",
    registration_endpoint=f"{BASE}/register",
    introspection_endpoint=f"{BASE}/introspect",
    revocation_endpoint=f"{BASE}/revoke",
    backend_services_enabled=True,
    capabilities=frozenset(
        {
            "launch-standalone",
            "launch-ehr",
            "client-public",
            "client-confidential-symmetric",
            "client-confidential-asymmetric",
            "context-standalone-patient",
            "context-ehr-patient",
            "sso-openid-connect",
            "permission-offline",
            "permission-patient",
            "permission-user",
            "permission-v2",
        }
    ),
    registration=RegistrationSettings(enabled=True),
    allow_http_loopback=True,  # local demo only; the IG requires TLS
    endpoints=(FhirEndpointSettings(base_url=f"{BASE}/fhir"),),
    keys=KeySettings(master_keys={"demo": SecretStr(MASTER_KEY)}, active_master_key_id="demo"),
    ui=UiSettings(product_name="fracm demo", allow_insecure_dev_authenticator=True),
    app_state=AppStateSettings(enabled=True, url=f"{BASE}/appstate"),  # experimental
)
# docs: end settings


# docs: start directory
class DemoDirectory:
    """Patients and FHIR identities from ``FRACM_DEMO_USERS`` (an in-memory UserDirectory)."""

    def _patients(self, user: AuthenticatedUser) -> list[PatientSummary]:
        listed: dict[str, str] = USERS.get(user.id, {}).get("patients", {})
        return [PatientSummary(pid, name) for pid, name in sorted(listed.items())]

    async def fhir_user(self, user: AuthenticatedUser, *, aud: str) -> str | None:
        """Return the configured ``fhirUser``."""
        del aud
        return USERS.get(user.id, {}).get("fhirUser")

    async def search_patients(
        self, user: AuthenticatedUser, query: str | None, *, aud: str
    ) -> Sequence[PatientSummary]:
        """Return the user's patients, filtered by name."""
        del aud
        found = self._patients(user)
        return [p for p in found if not query or query.lower() in p.display_name.lower()]

    async def can_access_patient(
        self, user: AuthenticatedUser, patient_id: str, *, aud: str
    ) -> bool:
        """Allow only the user's own patients."""
        del aud
        return any(p.id == patient_id for p in self._patients(user))

    async def encounters(
        self, user: AuthenticatedUser, patient_id: str, *, aud: str
    ) -> Sequence[EncounterSummary]:
        """The demo has no encounters."""
        del user, patient_id, aud
        return ()


# docs: end directory


class DemoAuthenticator:
    """Delegates to a :class:`DevUserAuthenticator` built at startup (password hashing is async)."""

    inner: DevUserAuthenticator | None = None

    def _ready(self) -> DevUserAuthenticator:
        if self.inner is None:  # pragma: no cover - only before startup
            msg = "the demo authenticator is not started"
            raise RuntimeError(msg)
        return self.inner

    def login_form_fields(
        self, *, login_hint: str | None, current_user: AuthenticatedUser | None
    ) -> Sequence[FormField]:
        """Username and password."""
        return self._ready().login_form_fields(login_hint=login_hint, current_user=current_user)

    async def authenticate(
        self, form: Mapping[str, str], *, request: RequestContext
    ) -> AuthenticatedUser | LoginFailure:
        """Check the demo password."""
        return await self._ready().authenticate(form, request=request)

    async def lookup(self, user_id: str) -> AuthenticatedUser | None:
        """Return a demo user."""
        return await self._ready().lookup(user_id)


# docs: start server
engine = create_engine(DATABASE_URL)
sessions = session_provider(engine)
authenticator = DemoAuthenticator()
assert settings.keys is not None  # noqa: S101
server = smart_server(
    settings=settings,
    sessions=sessions,
    keys=DatabaseKeyProvider(settings=settings.keys, sessions=sessions, tokens=settings.tokens),
    authenticator=authenticator,
    directory=DemoDirectory(),
    app_state_store=SqlAppStateStore(engine),
)
registration = RegistrationService(server.clients)
# docs: end server


async def authorize(request: Request) -> AdminPrincipal:
    """Accept only the demo admin token (constant-time comparison)."""
    presented = request.headers.get("authorization", "").removeprefix("Bearer ")
    if not hmac.compare_digest(presented.encode(), str(ADMIN_TOKEN).encode()):
        raise HTTPException(status_code=401, detail="unauthorized")
    return AdminPrincipal(id="demo-admin")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
    """Hash the demo passwords, load the UI and keys, rotate keys periodically, then clean up."""
    authenticator.inner = await DevUserAuthenticator.create(
        settings,
        {
            name: DevUser(
                password=str(user["password"]),
                display_name=str(user.get("name", name)),
                fhir_user=user.get("fhirUser"),
            )
            for name, user in USERS.items()
        },
    )
    async with server.lifespan(app):
        yield
    await engine.dispose()


# docs: start app
app = FastAPI(title="fracm SMART server", lifespan=lifespan)
for router in server.routers:
    app.include_router(router)
app.include_router(
    admin_router(
        server.clients,
        registration,
        authorize=authorize,
        resource_servers=server.resource_servers,
        grants=server.grants,
    ),
    prefix="/admin",
)
app.include_router(registration_router(registration))
# docs: end app

# The resource-server guard (feature 005) in front of a demo FHIR server under /fhir. Discovery
# (/fhir/.well-known/smart-configuration) stays public; everything else needs a valid token.
# docs: start guard
fhir_server = ReferenceFhirServer(endpoint=GuardEndpoint(base_url=f"{BASE}/fhir"))
fhir_server.seed(
    [
        {"resourceType": "Patient", "id": "p1"},
        {"resourceType": "Patient", "id": "p2"},
        {"resourceType": "Observation", "id": "obs-p1", "subject": {"reference": "Patient/p1"}},
        {"resourceType": "Observation", "id": "obs-p2", "subject": {"reference": "Patient/p2"}},
    ]
)
app.mount("/fhir", fhir_server)
app.add_middleware(GuardMiddleware, guard=server.guard(), capabilities=fhir_server.capabilities)
# docs: end guard
