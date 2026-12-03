"""Shared helpers for client registry tests."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from fracm.clients import (
    Argon2idHasher,
    ClientDraft,
    ClientEvent,
    ClientService,
    ClientType,
    InMemorySessionProvider,
    SessionProvider,
)
from fracm.config import AuthorizationServerSettings, FhirEndpointSettings, RegistrationSettings
from fracm.fhir import FhirVersion

AUTH = "https://auth.example.org"
R4 = "https://ehr.example.org/r4"
R5 = "https://ehr.example.org/r5"
REDIRECT = "https://app.example.org/callback"


def registry_settings(**overrides: object) -> AuthorizationServerSettings:
    """Return settings enabling every client type, backend services and registration."""
    data: dict[str, object] = {
        "issuer": AUTH,
        "jwks_uri": f"{AUTH}/jwks",
        "authorization_endpoint": f"{AUTH}/authorize",
        "token_endpoint": f"{AUTH}/token",
        "registration_endpoint": f"{AUTH}/register",
        "backend_services_enabled": True,
        "capabilities": frozenset(
            {
                "launch-standalone",
                "launch-ehr",
                "client-public",
                "client-confidential-symmetric",
                "client-confidential-asymmetric",
                "sso-openid-connect",
                "permission-offline",
                "permission-patient",
                "permission-user",
            }
        ),
        "registration": RegistrationSettings(enabled=True),
        "endpoints": (
            FhirEndpointSettings(base_url=R4),
            FhirEndpointSettings(base_url=R5, fhir_version=FhirVersion.R5),
        ),
    }
    data.update(overrides)
    return AuthorizationServerSettings.model_validate(data)


@dataclass
class FakeClock:
    """A controllable clock."""

    current: datetime = field(default_factory=lambda: datetime(2026, 12, 2, 12, 0, tzinfo=UTC))

    def now(self) -> datetime:
        return self.current

    def advance(self, **kwargs: float) -> None:
        self.current += timedelta(**kwargs)


@dataclass
class RecordingListener:
    """Records lifecycle events."""

    events: list[ClientEvent] = field(default_factory=list[ClientEvent])

    async def on_event(self, event: ClientEvent) -> None:
        self.events.append(event)


FAST_HASHER = Argon2idHasher(memory_cost=1024, iterations=1, lanes=1)
"""A cheap Argon2id configuration so that tests run quickly."""


def make_service(
    settings: AuthorizationServerSettings | None = None,
    *,
    sessions: SessionProvider | None = None,
    listener: RecordingListener | None = None,
    clock: FakeClock | None = None,
) -> ClientService:
    return ClientService(
        settings=settings or registry_settings(),
        sessions=sessions or InMemorySessionProvider(),
        events=[listener] if listener else (),
        hasher=FAST_HASHER,
        clock=clock or FakeClock(),
    )


def public_draft(**overrides: object) -> ClientDraft:
    data: dict[str, object] = {
        "client_type": ClientType.PUBLIC,
        "redirect_uris": (REDIRECT,),
        "scope": "launch/patient patient/*.rs openid fhirUser",
        "client_name": "Demo app",
    }
    data.update(overrides)
    return ClientDraft(**data)  # type: ignore[arg-type]


def backend_draft(**overrides: object) -> ClientDraft:
    """Return a backend-service client (``private_key_jwt``) for the R4 endpoint.

    Its inline JWK Set holds :func:`tests.support.keys.rsa_key` ``"backend-rsa"`` and
    :func:`tests.support.keys.ec_key` ``"backend-ec"``.
    """
    from tests.support.keys import ec_key, public_jwks, rsa_key  # noqa: PLC0415

    data: dict[str, object] = {
        "client_type": ClientType.CONFIDENTIAL_ASYMMETRIC,
        "grant_types": ("client_credentials",),
        "redirect_uris": (),
        "scope": "system/Observation.rs system/Patient.rs",
        "allowed_audiences": (R4,),
        "jwks": public_jwks(rsa_key("backend-rsa"), ec_key("backend-ec")),
        "client_name": "Analytics",
    }
    data.update(overrides)
    return ClientDraft(**data)  # type: ignore[arg-type]
