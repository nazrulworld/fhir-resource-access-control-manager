"""Fakes and a harness for authorization-flow tests."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any

from fracm.authz import (
    AuthenticatedUser,
    AuthorizationEvent,
    AuthorizationService,
    EncounterSummary,
    FormField,
    LoginFailure,
    PatientSummary,
    RequestContext,
)
from fracm.authz.pkce import s256
from fracm.keys import StaticKeyProvider
from fracm.storage import InMemorySessionProvider
from fracm.tokens import TokenService
from tests.support.clients import AUTH, R4, REDIRECT, FakeClock, make_service, public_draft
from tests.support.clients import registry_settings as _registry_settings
from tests.support.keys import rsa_key

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from fracm.authz import AuthorizationStep
    from fracm.clients import ClientService
    from fracm.config import AuthorizationServerSettings
    from fracm.storage import SessionProvider

VERIFIER = "v" * 43
CHALLENGE = s256(VERIFIER)
PASSWORD = "correct horse"


def authz_settings(**overrides: object) -> AuthorizationServerSettings:
    """Return server settings for authorization tests."""
    return _registry_settings(**overrides)


@dataclass
class FakeAuthenticator:
    """Users sign in with ``PASSWORD``."""

    clock: FakeClock
    users: dict[str, AuthenticatedUser] = field(default_factory=dict[str, AuthenticatedUser])

    def add(self, user_id: str, **kwargs: object) -> None:
        self.users[user_id] = AuthenticatedUser(
            user_id,
            self.clock.now(),
            user_id.title(),
            **kwargs,  # type: ignore[arg-type]
        )

    def login_form_fields(
        self, *, login_hint: str | None, current_user: AuthenticatedUser | None
    ) -> Sequence[FormField]:
        del current_user
        return (
            FormField("username", "Username", value=login_hint),
            FormField("password", "Password", type="password"),
        )

    async def authenticate(
        self, form: Mapping[str, str], *, request: RequestContext
    ) -> AuthenticatedUser | LoginFailure:
        del request
        user = self.users.get(form.get("username", ""))
        if user is None or form.get("password") != PASSWORD:
            return LoginFailure()
        return replace(user, auth_time=self.clock.now(), amr=("pwd",))

    async def lookup(self, user_id: str) -> AuthenticatedUser | None:
        return self.users.get(user_id)


@dataclass
class FakeDirectory:
    """Patients and encounters per user."""

    patients: dict[str, list[PatientSummary]] = field(
        default_factory=dict[str, list[PatientSummary]]
    )
    encounter_map: dict[str, list[EncounterSummary]] = field(
        default_factory=dict[str, list[EncounterSummary]]
    )

    async def fhir_user(self, user: AuthenticatedUser, *, aud: str) -> str | None:
        del aud
        return f"Practitioner/{user.id}"

    async def search_patients(
        self, user: AuthenticatedUser, query: str | None, *, aud: str
    ) -> Sequence[PatientSummary]:
        del aud
        found = self.patients.get(user.id, [])
        if query:
            found = [p for p in found if query.lower() in p.display_name.lower()]
        return found

    async def can_access_patient(
        self, user: AuthenticatedUser, patient_id: str, *, aud: str
    ) -> bool:
        del aud
        return any(p.id == patient_id for p in self.patients.get(user.id, []))

    async def encounters(
        self, user: AuthenticatedUser, patient_id: str, *, aud: str
    ) -> Sequence[EncounterSummary]:
        del user, aud
        return self.encounter_map.get(patient_id, [])


@dataclass
class Recorder:
    """Records authorization events."""

    events: list[AuthorizationEvent] = field(default_factory=list[AuthorizationEvent])

    async def on_event(self, event: AuthorizationEvent) -> None:
        self.events.append(event)


@dataclass
class Jar:
    """A browser cookie jar driven by :class:`~fracm.authz.CookieUpdate` lists."""

    cookies: dict[str, str] = field(default_factory=dict[str, str])

    def apply(self, step: object) -> None:
        for update in getattr(step, "cookies", ()):
            if update.value is None:
                self.cookies.pop(update.name, None)
            else:
                self.cookies[update.name] = update.value

    def request(self) -> RequestContext:
        return RequestContext(base_url=AUTH, cookies=dict(self.cookies))


@dataclass
class Harness:
    """Everything an authorization-flow test needs."""

    authz: AuthorizationService
    tokens: TokenService
    clients: ClientService
    storage: SessionProvider
    clock: FakeClock
    authenticator: FakeAuthenticator
    directory: FakeDirectory
    recorder: Recorder
    jar: Jar = field(default_factory=Jar)

    async def step(self, step: AuthorizationStep) -> AuthorizationStep:
        self.jar.apply(step)
        return step


KEYS = StaticKeyProvider(dict(rsa_key().as_dict(private=True)))


async def make_harness(
    *,
    storage: SessionProvider | None = None,
    settings: AuthorizationServerSettings | None = None,
    scope: str = "launch launch/patient launch/encounter patient/*.rs openid fhirUser "
    "offline_access online_access",
    **service_options: Any,
) -> Harness:
    """Build an authorization service with one public client ``app`` and user ``alice``."""
    clock = FakeClock()
    chosen = settings or authz_settings()
    sessions = storage or InMemorySessionProvider()
    clients = make_service(chosen, sessions=sessions, clock=clock)
    await clients.create(public_draft(client_id="app", scope=scope), actor=None)
    authenticator = FakeAuthenticator(clock)
    authenticator.add("alice")
    directory = FakeDirectory()
    recorder = Recorder()
    tokens = TokenService(settings=chosen, keys=KEYS, sessions=sessions, clock=clock)
    authz = AuthorizationService(
        settings=chosen,
        clients=clients,
        sessions=sessions,
        tokens=tokens,
        authenticator=authenticator,
        directory=directory,
        events=[recorder],
        clock=clock,
        **service_options,
    )
    return Harness(authz, tokens, clients, sessions, clock, authenticator, directory, recorder)


def authorize_params(**overrides: str | None) -> list[tuple[str, str]]:
    """Return valid ``/authorize`` parameters for client ``app``."""
    values: dict[str, str | None] = {
        "response_type": "code",
        "client_id": "app",
        "redirect_uri": REDIRECT,
        "state": "s-1",
        "aud": R4,
        "scope": "launch/patient patient/*.rs openid fhirUser",
        "code_challenge": CHALLENGE,
        "code_challenge_method": "S256",
        "nonce": "n-1",
    }
    values.update(overrides)
    return [(k, v) for k, v in values.items() if v is not None]
