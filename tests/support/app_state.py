"""Shared fixtures for App State tests (feature 006, T010)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Final

from fracm.appstate import (
    AppStateService,
    InMemoryAppStateStore,
    StateCodeTrust,
    TrustContext,
)
from fracm.config import AppStateSettings
from fracm.guard import InProcessValidator
from tests.support.clients import R4, R5, public_draft
from tests.support.guard import TokenFactory

if TYPE_CHECKING:
    from collections.abc import Sequence

    from fracm.appstate import AppStateEventListener, AppStateStore
    from fracm.guard import TokenValidator

APP_STATE_URL: Final = "https://ehr.example.org/appstate"
A: Final = "https://a.example.org"
B: Final = "https://b.example.org"
A_KEYS: Final = f"{A}/state|keys"
A_PREFS: Final = f"{A}|display-preferences"
A_CONFIG: Final = f"{A}|hospital-config"
B_KEYS: Final = f"{B}/state|keys"
PATIENT_A: Final = f"{R4}/Patient/a"
PATIENT_C: Final = f"{R4}/Patient/c"
DOCTOR: Final = f"{R4}/Practitioner/b"
APP_SCOPE: Final = (
    "launch/patient patient/Basic.cruds user/Basic.cruds openid fhirUser "
    "patient/Basic.s?code=https://a.example.org/state|keys"
)


def app_state_settings(**overrides: object) -> AppStateSettings:
    """Return enabled App State settings at :data:`APP_STATE_URL` for the R4 and R5 bases."""
    data: dict[str, object] = {"enabled": True, "url": APP_STATE_URL, "fhir_base_urls": (R4, R5)}
    data.update(overrides)
    return AppStateSettings.model_validate(data)


@dataclass
class AppStateWorld:
    """Clients ``app-a``, ``app-b`` and ``admin-app`` plus a token factory and a store."""

    tokens: TokenFactory = field(default_factory=TokenFactory)
    store: AppStateStore = field(default_factory=InMemoryAppStateStore)

    async def register(self) -> AppStateWorld:
        """Register the three apps (origins a, b and a with explicit global trust)."""
        await self.tokens.register()
        clients = self.tokens.clients
        for client_id, origin, trust in (
            ("app-a", A, ()),
            ("app-b", B, ()),
            (
                "admin-app",
                "https://admin.example.org",
                (StateCodeTrust(A, None, "hospital-config", frozenset({TrustContext.GLOBAL})),),
            ),
        ):
            draft = public_draft(
                client_id=client_id,
                redirect_uris=(f"{origin}/cb",),
                scope=APP_SCOPE,
                allowed_audiences=(),
                app_state_trust=trust,
            )
            await clients.create(draft, actor=None)
        return self

    def service(
        self,
        *,
        settings: AppStateSettings | None = None,
        validator: TokenValidator | None = None,
        events: Sequence[AppStateEventListener] = (),
    ) -> AppStateService:
        """Return an App State service over this world's store and clients."""
        return AppStateService(
            settings=settings or app_state_settings(),
            store=self.store,
            validator=validator
            or InProcessValidator(self.tokens.inspector, clock=self.tokens.clock),
            clients=self.tokens.clients,
            events=events,
            clock=self.tokens.clock,
        )

    async def token(
        self,
        scope: str = APP_SCOPE,
        *,
        client_id: str = "app-a",
        patient: str | None = "a",
        fhir_user: str | None = "Practitioner/b",
        aud: str = R4,
    ) -> str:
        """Issue a token for ``client_id``."""
        return await self.tokens.user(
            scope, patient=patient, fhir_user=fhir_user, client_id=client_id, aud=aud
        )


async def app_state_world() -> AppStateWorld:
    """Return a world with its clients registered."""
    return await AppStateWorld().register()
