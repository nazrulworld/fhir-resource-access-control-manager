"""What :class:`~fracm.authz.AuthorizationService` asks the web layer to do next.

Every service method returns one :data:`AuthorizationStep`. The router turns it into an HTTP
response; the service never sees HTTP.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Literal, TypeAlias

from fracm.i18n import N_

if TYPE_CHECKING:
    from fracm.authz.hooks import AuthenticatedUser, FormField, PatientSummary
    from fracm.clients.model import Client
    from fracm.scopes import ScopeSet

__all__ = [
    "AuthorizationStep",
    "ConsentView",
    "CookieUpdate",
    "ErrorPage",
    "Interact",
    "LoginView",
    "PatientView",
    "Redirect",
]


@dataclass(frozen=True, slots=True)
class CookieUpdate:
    """Set (``value`` given) or clear (``value`` None) a cookie."""

    name: str
    value: str | None
    max_age: int | None = None


def _no_cookies() -> tuple[CookieUpdate, ...]:
    return ()


@dataclass(frozen=True, slots=True)
class Redirect:
    """Send the browser to the client (``code`` or ``error``)."""

    url: str
    cookies: tuple[CookieUpdate, ...] = field(default_factory=_no_cookies)


DEFAULT_ERROR_MESSAGE = N_(
    "The application sent a request that cannot be accepted. "
    "Please return to the application and try again."
)


@dataclass(frozen=True, slots=True)
class ErrorPage:
    """Show an error page; the client could not be trusted with a redirect.

    Attributes:
        error: The OAuth error code.
        description: The technical description (shown as a detail, in English).
        status: The HTTP status.
        message: The translatable message for the user.
    """

    error: str
    description: str
    status: int = 400
    cookies: tuple[CookieUpdate, ...] = field(default_factory=_no_cookies)
    message: str = DEFAULT_ERROR_MESSAGE


@dataclass(frozen=True, slots=True)
class Interact:
    """Send the browser to a UI step of transaction ``tx``."""

    page: Literal["login", "patient", "consent"]
    tx: str
    cookies: tuple[CookieUpdate, ...] = field(default_factory=_no_cookies)


AuthorizationStep: TypeAlias = Redirect | ErrorPage | Interact


@dataclass(frozen=True, slots=True)
class LoginView:
    """The data of the sign-in page."""

    tx: str
    client: Client
    fields: tuple[FormField, ...]
    current_user: AuthenticatedUser | None = None
    error: str | None = None
    ui_locales: str | None = None


@dataclass(frozen=True, slots=True)
class PatientView:
    """The data of the patient picker."""

    tx: str
    client: Client
    patients: tuple[PatientSummary, ...]
    query: str | None = None
    error: str | None = None
    ui_locales: str | None = None


@dataclass(frozen=True, slots=True)
class ConsentView:
    """The data of the consent page."""

    tx: str
    client: Client
    user: AuthenticatedUser
    scopes: ScopeSet
    patient_id: str | None = None
    no_data_access: bool = False
    ui_locales: str | None = None
