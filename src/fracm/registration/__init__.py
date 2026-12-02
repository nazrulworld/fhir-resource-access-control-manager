"""Dynamic client registration (RFC 7591) and client configuration (RFC 7592)."""

from fracm.registration.errors import (
    RegistrationError,
    RegistrationErrorCode,
    UnknownProfileError,
    from_validation_error,
)
from fracm.registration.policy import apply_profile, strictest
from fracm.registration.router import RegistrationGuard, registration_router
from fracm.registration.service import (
    IssuedInitialAccessToken,
    RegistrationResult,
    RegistrationService,
)

__all__ = [
    "IssuedInitialAccessToken",
    "RegistrationError",
    "RegistrationErrorCode",
    "RegistrationGuard",
    "RegistrationResult",
    "RegistrationService",
    "UnknownProfileError",
    "apply_profile",
    "from_validation_error",
    "registration_router",
    "strictest",
]
