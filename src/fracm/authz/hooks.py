"""Integrator hooks for the authorization flow (Constitution II), with safe defaults.

fracm never authenticates users or reads clinical data itself. It asks these Protocols:

- :class:`UserAuthenticator` signs users in;
- :class:`UserDirectory` resolves ``fhirUser``, patients and encounters;
- :class:`ConsentPolicy` decides whether to ask for consent;
- :class:`ScopePolicy` narrows what a user may grant;
- :class:`LaunchAuthorizer` decides whether a signed-in user may use an EHR launch.
"""

from __future__ import annotations

import secrets
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, Literal, Protocol
from urllib.parse import urlsplit

import anyio.to_thread

from fracm.clients.secrets import Argon2idHasher
from fracm.config import ConfigurationError
from fracm.i18n import N_
from fracm.storage.ports import SystemClock

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from datetime import date, datetime

    from fracm.authz.request_context import RequestContext
    from fracm.clients.model import Client
    from fracm.config import AuthorizationServerSettings
    from fracm.context import LaunchContext
    from fracm.scopes import ScopeSet
    from fracm.storage.ports import Clock

__all__ = [
    "AuthenticatedUser",
    "ConsentDecision",
    "ConsentOutcome",
    "ConsentPolicy",
    "DevUser",
    "DevUserAuthenticator",
    "EncounterSummary",
    "FormField",
    "IdentityScopePolicy",
    "LaunchAuthorizer",
    "LoginFailure",
    "PatientSummary",
    "SameUserLaunchAuthorizer",
    "ScopePolicy",
    "UserAuthenticator",
    "UserDirectory",
]

_LOOPBACK = frozenset({"localhost", "127.0.0.1", "::1"})


@dataclass(frozen=True, slots=True)
class AuthenticatedUser:
    """A signed-in user.

    Attributes:
        id: A stable identifier; it becomes the token ``sub``.
        auth_time: When the user authenticated.
        display_name: Shown in the UI.
        amr: Authentication methods (RFC 8176), e.g. ``("pwd",)``.
        is_patient_of: The user's own Patient id, when the user is a patient.
        fhir_user: The ``fhirUser`` reference (``Practitioner/1``); otherwise the
            :class:`UserDirectory` is asked.
    """

    id: str
    auth_time: datetime
    display_name: str
    amr: tuple[str, ...] = ()
    is_patient_of: str | None = None
    fhir_user: str | None = None


@dataclass(frozen=True, slots=True)
class FormField:
    """One input of the sign-in form. ``label`` is a translatable message id."""

    name: str
    label: str
    type: Literal["text", "password", "email"] = "text"
    autocomplete: str | None = None
    required: bool = True
    value: str | None = None


@dataclass(frozen=True, slots=True)
class LoginFailure:
    """A failed sign-in. ``message`` is a translatable message id; never says which field."""

    message: str = N_("The sign-in details are not correct.")


@dataclass(frozen=True, slots=True)
class PatientSummary:
    """A patient offered by the patient picker."""

    id: str
    display_name: str
    birth_date: date | None = None
    identifier: str | None = None


@dataclass(frozen=True, slots=True)
class EncounterSummary:
    """An encounter offered when ``launch/encounter`` is requested."""

    id: str
    display: str


class ConsentOutcome(StrEnum):
    """What the consent policy decided."""

    ASK = "ask"
    APPROVE = "approve"
    DENY = "deny"


@dataclass(frozen=True, slots=True)
class ConsentDecision:
    """A consent decision, optionally granting fewer scopes than requested."""

    outcome: ConsentOutcome
    scope_override: ScopeSet | None = None


class UserAuthenticator(Protocol):
    """Signs users in. fracm renders the form; the integrator checks the credentials."""

    def login_form_fields(
        self, *, login_hint: str | None, current_user: AuthenticatedUser | None
    ) -> Sequence[FormField]:
        """Return the fields of the sign-in form (no I/O)."""
        ...

    async def authenticate(
        self, form: Mapping[str, str], *, request: RequestContext
    ) -> AuthenticatedUser | LoginFailure:
        """Check submitted credentials."""
        ...

    async def lookup(self, user_id: str) -> AuthenticatedUser | None:
        """Return a known user (for an existing session), or None if gone or disabled."""
        ...


class UserDirectory(Protocol):
    """Resolves the user's FHIR identity and the patients and encounters they may select."""

    async def fhir_user(self, user: AuthenticatedUser, *, aud: str) -> str | None:
        """Return the ``fhirUser`` reference of the user at this FHIR endpoint."""
        ...

    async def search_patients(
        self, user: AuthenticatedUser, query: str | None, *, aud: str
    ) -> Sequence[PatientSummary]:
        """Return the patients the user may select, filtered by ``query``."""
        ...

    async def can_access_patient(
        self, user: AuthenticatedUser, patient_id: str, *, aud: str
    ) -> bool:
        """Return whether the user may act for this patient."""
        ...

    async def encounters(
        self, user: AuthenticatedUser, patient_id: str, *, aud: str
    ) -> Sequence[EncounterSummary]:
        """Return the encounters the user may select for the patient."""
        ...


class ConsentPolicy(Protocol):
    """Decides whether the user must be asked to approve the scopes."""

    async def decide(
        self,
        *,
        user: AuthenticatedUser,
        client: Client,
        scopes: ScopeSet,
        remembered: ScopeSet | None,
    ) -> ConsentDecision:
        """Return the decision. ``remembered`` is the user's earlier approval, if any."""
        ...


class ScopePolicy(Protocol):
    """Narrows the scopes a user may grant (FR-006)."""

    async def allowed(
        self, *, user: AuthenticatedUser, client: Client, requested: ScopeSet
    ) -> ScopeSet:
        """Return the most the user may grant. The result is intersected with the request."""
        ...


class LaunchAuthorizer(Protocol):
    """Decides whether a signed-in user may use an EHR launch (a launch never authenticates)."""

    async def authorize(
        self,
        *,
        user: AuthenticatedUser,
        client_id: str,
        launch_user_id: str | None,
        context: LaunchContext,
    ) -> bool:
        """Return whether ``user`` may complete this launch."""
        ...


class IdentityScopePolicy:
    """A :class:`ScopePolicy` that narrows nothing."""

    async def allowed(
        self, *, user: AuthenticatedUser, client: Client, requested: ScopeSet
    ) -> ScopeSet:
        """Return ``requested`` unchanged."""
        del user, client
        return requested


class SameUserLaunchAuthorizer:
    """The default :class:`LaunchAuthorizer`: a launch bound to a user is usable only by them."""

    async def authorize(
        self,
        *,
        user: AuthenticatedUser,
        client_id: str,
        launch_user_id: str | None,
        context: LaunchContext,
    ) -> bool:
        """Allow unbound launches and launches bound to this user."""
        del client_id, context
        return launch_user_id is None or launch_user_id == user.id


@dataclass(frozen=True, slots=True)
class DevUser:
    """A development account for :class:`DevUserAuthenticator`."""

    password: str
    display_name: str
    is_patient_of: str | None = None
    fhir_user: str | None = None


@dataclass(frozen=True, slots=True)
class _DevAccount:
    verifier: str
    display_name: str
    is_patient_of: str | None
    fhir_user: str | None


class DevUserAuthenticator:
    """A username and password authenticator for development and demos only.

    It refuses to start unless ``UiSettings.allow_insecure_dev_authenticator`` is set **and**
    the issuer is a loopback address. Build it with :meth:`create`, which hashes the passwords
    with Argon2id in a worker thread.
    """

    def __init__(
        self,
        settings: AuthorizationServerSettings,
        accounts: Mapping[str, _DevAccount],
        *,
        hasher: Argon2idHasher,
        clock: Clock | None = None,
    ) -> None:
        host = urlsplit(settings.issuer or "").hostname or ""
        if not settings.ui.allow_insecure_dev_authenticator or host not in _LOOPBACK:
            msg = (
                "DevUserAuthenticator needs ui.allow_insecure_dev_authenticator and a "
                "loopback issuer; never use it in production"
            )
            raise ConfigurationError((msg,))
        self._accounts = dict(accounts)
        self._hasher = hasher
        self._clock = clock or SystemClock()
        self._dummy = hasher.hash(secrets.token_urlsafe(16))

    @classmethod
    async def create(
        cls,
        settings: AuthorizationServerSettings,
        users: Mapping[str, DevUser],
        *,
        hasher: Argon2idHasher | None = None,
        clock: Clock | None = None,
    ) -> DevUserAuthenticator:
        """Hash the passwords (in a worker thread) and build the authenticator."""
        chosen = hasher or Argon2idHasher()

        def build() -> DevUserAuthenticator:
            accounts = {
                name: _DevAccount(
                    chosen.hash(user.password),
                    user.display_name,
                    user.is_patient_of,
                    user.fhir_user,
                )
                for name, user in users.items()
            }
            return cls(settings, accounts, hasher=chosen, clock=clock)

        return await anyio.to_thread.run_sync(build)

    def login_form_fields(
        self, *, login_hint: str | None, current_user: AuthenticatedUser | None
    ) -> Sequence[FormField]:
        """Return username and password fields, pre-filling the username from the hint."""
        del current_user
        return (
            FormField("username", N_("Username"), autocomplete="username", value=login_hint),
            FormField("password", N_("Password"), type="password", autocomplete="current-password"),
        )

    async def authenticate(
        self, form: Mapping[str, str], *, request: RequestContext
    ) -> AuthenticatedUser | LoginFailure:
        """Verify the password; unknown users cost the same time as wrong passwords."""
        del request
        username = form.get("username", "")
        account = self._accounts.get(username)
        verifier = self._dummy if account is None else account.verifier
        password = form.get("password", "")
        ok = await anyio.to_thread.run_sync(self._hasher.verify, password, verifier)
        if account is None or not ok:
            return LoginFailure()
        return self._user(username, account, amr=("pwd",))

    async def lookup(self, user_id: str) -> AuthenticatedUser | None:
        """Return the account as a user (``auth_time`` is now; sessions keep the real one)."""
        account = self._accounts.get(user_id)
        return None if account is None else self._user(user_id, account, amr=())

    def _user(
        self, user_id: str, account: _DevAccount, *, amr: tuple[str, ...]
    ) -> AuthenticatedUser:
        return AuthenticatedUser(
            id=user_id,
            auth_time=self._clock.now(),
            display_name=account.display_name,
            amr=amr,
            is_patient_of=account.is_patient_of,
            fhir_user=account.fhir_user,
        )
