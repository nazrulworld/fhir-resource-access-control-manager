"""Shared fixtures for resource-server guard tests (feature 005)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, cast
from uuid import uuid4

from fracm.config import GuardEndpoint, GuardSettings
from fracm.context import LaunchContext
from fracm.guard import EnforcementCapabilities, Guard, GuardMiddleware, InProcessValidator
from fracm.guard.testing import ReferenceFhirServer
from fracm.guard.types import request_path
from fracm.scopes import parse_scopes
from fracm.storage import InMemorySessionProvider
from fracm.tokens import GrantContext, RedeemedCode, TokenInspector, TokenService
from tests.support.authz import KEYS
from tests.support.clients import (
    AUTH,
    R4,
    R5,
    FakeClock,
    backend_draft,
    make_service,
    public_draft,
    registry_settings,
)

if TYPE_CHECKING:
    from pydantic import JsonValue

    from fracm.clients import ClientService
    from fracm.fhir import FhirVersion
    from fracm.guard import TokenValidator
    from fracm.guard.types import Message, Receive, Scope, Send

APP_SCOPE = (
    "launch launch/patient patient/*.cruds user/*.cruds openid fhirUser offline_access "
    "patient/Observation.rs?category=laboratory"
)


def guard_settings(**overrides: object) -> GuardSettings:
    """Return guard settings for the R4 test endpoint, validating in process."""
    data: dict[str, object] = {
        "issuer": AUTH,
        "endpoints": (GuardEndpoint(base_url=R4),),
        "validation": "in-process",
    }
    data.update(overrides)
    return GuardSettings.model_validate(data)


def endpoint(version: FhirVersion | None = None) -> GuardEndpoint:
    """Return the R4 (default) or R5 test endpoint."""
    from fracm.fhir import FhirVersion  # noqa: PLC0415

    if version is FhirVersion.R5:
        return GuardEndpoint(base_url=R5, fhir_version=FhirVersion.R5)
    return GuardEndpoint(base_url=R4)


@dataclass
class TokenFactory:
    """Issues real fracm access tokens for guard tests."""

    clock: FakeClock = field(default_factory=FakeClock)
    sessions: InMemorySessionProvider = field(default_factory=InMemorySessionProvider)
    tokens: TokenService = field(init=False)
    inspector: TokenInspector = field(init=False)
    clients: ClientService = field(init=False)

    def __post_init__(self) -> None:
        settings = registry_settings()
        self.tokens = TokenService(
            settings=settings, keys=KEYS, sessions=self.sessions, clock=self.clock
        )
        self.inspector = TokenInspector(
            settings=settings, keys=KEYS, sessions=self.sessions, clock=self.clock
        )
        self.clients = make_service(settings, sessions=self.sessions, clock=self.clock)

    async def register(self) -> TokenFactory:
        """Register the clients ``app`` (public), ``other`` (public) and ``svc`` (backend)."""
        for client_id in ("app", "other"):
            draft = public_draft(client_id=client_id, scope=APP_SCOPE, allowed_audiences=())
            await self.clients.create(draft, actor=None)
        await self.clients.create(
            backend_draft(client_id="svc", scope="system/*.rs", allowed_audiences=()), actor=None
        )
        return self

    async def user(
        self,
        scope: str,
        *,
        patient: str | None = None,
        encounter: str | None = None,
        fhir_user: str | None = None,
        fhir_context: tuple[dict[str, str], ...] = (),
        client_id: str = "app",
        user_id: str = "alice",
        aud: str = R4,
    ) -> str:
        """Issue an access token for a user-facing grant."""
        client = await self.clients.get(client_id)
        launch = LaunchContext.model_validate(
            {"patient": patient, "encounter": encounter, "fhirContext": list(fhir_context)}
        )
        code = RedeemedCode(
            code_id=uuid4(),
            client_id=client_id,
            user_id=user_id,
            session_id=uuid4(),
            aud=aud,
            scopes=parse_scopes(scope),
            context=GrantContext(launch, fhir_user=fhir_user),
            auth_time=self.clock.now(),
        )
        return (await self.tokens.issue_for_code(code, client=client)).access_token

    async def backend(self, scope: str = "system/*.rs", *, aud: str = R4) -> str:
        """Issue a backend-service (client credentials) token for client ``svc``."""
        client = await self.clients.get("svc")
        return (
            await self.tokens.issue_for_client(client, aud=aud, scopes=parse_scopes(scope))
        ).access_token


async def token_factory() -> TokenFactory:
    """Return a factory with its clients registered."""
    return await TokenFactory().register()


# --- a guarded ASGI application (T017) -------------------------------------------------------

LAB_CODE = "http://terminology.hl7.org/CodeSystem/observation-category"

SEED: tuple[dict[str, JsonValue], ...] = (
    {"resourceType": "Patient", "id": "p1"},
    {"resourceType": "Patient", "id": "p2"},
    {"resourceType": "Practitioner", "id": "dr"},
    {"resourceType": "Medication", "id": "med1"},
    {"resourceType": "Encounter", "id": "e1", "subject": {"reference": "Patient/p1"}},
    {
        "resourceType": "Observation",
        "id": "o1",
        "subject": {"reference": "Patient/p1"},
        "category": [{"coding": [{"system": LAB_CODE, "code": "laboratory"}]}],
        "performer": [{"reference": "Practitioner/dr"}],
    },
    {
        "resourceType": "Observation",
        "id": "o2",
        "subject": {"reference": "Patient/p1"},
        "category": [{"coding": [{"system": LAB_CODE, "code": "vital-signs"}]}],
    },
    {
        "resourceType": "Observation",
        "id": "o3",
        "subject": {"reference": "Patient/p2"},
        "category": [{"coding": [{"system": LAB_CODE, "code": "laboratory"}]}],
    },
)
"""Two patients, Observations in two categories, a Practitioner, a Medication, an Encounter."""


class GuardedApp:
    """``GuardMiddleware`` over one reference server per endpoint; records what they receive.

    Paths outside every endpoint go to a plain ASGI app answering 200 ``outside``.
    """

    def __init__(self, guard: Guard, capabilities: EnforcementCapabilities) -> None:
        self.servers = {
            e.base_url: ReferenceFhirServer(endpoint=e) for e in guard.settings.endpoints
        }
        for server in self.servers.values():
            server.seed(SEED)
        self.received: list[Scope] = []
        self.bodies: dict[int, bytes] = {}
        self.guard = guard
        self.middleware = GuardMiddleware(self._downstream, guard=guard, capabilities=capabilities)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        await self.middleware(scope, receive, send)

    async def _downstream(self, scope: Scope, receive: Receive, send: Send) -> None:
        endpoint = self.guard.endpoint_for(request_path(scope))
        if endpoint is None:
            await send({"type": "http.response.start", "status": 200, "headers": []})
            await send({"type": "http.response.body", "body": b"outside"})
            return
        body = b""
        while True:
            message = await receive()
            body += cast("bytes", message.get("body", b""))
            if not message.get("more_body"):
                break
        self.received.append(scope)
        self.bodies[id(scope)] = body
        sent = False

        async def replay() -> Message:
            nonlocal sent
            if sent:
                return {"type": "http.disconnect"}
            sent = True
            return {"type": "http.request", "body": body, "more_body": False}

        await self.servers[endpoint.base_url](scope, replay, send)


def guarded_app(
    factory: TokenFactory,
    *,
    settings: GuardSettings | None = None,
    capabilities: EnforcementCapabilities | None = None,
    validator: TokenValidator | None = None,
    **guard_options: Any,
) -> GuardedApp:
    """Return the guard (in-process validation by default) in front of reference servers."""
    chosen = settings or guard_settings()
    guard = Guard(
        settings=chosen,
        validator=validator or InProcessValidator(factory.inspector, clock=factory.clock),
        clock=factory.clock,
        **guard_options,
    )
    return GuardedApp(
        guard,
        capabilities or EnforcementCapabilities(patient_membership=True, search_constraints=True),
    )
