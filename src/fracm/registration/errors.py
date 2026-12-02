"""Dynamic client registration errors (RFC 7591 §3.2.2, RFC 7592, RFC 6750 §3.1)."""

from __future__ import annotations

from enum import StrEnum

from fracm.clients.validation import REDIRECT_CODES, ClientValidationError
from fracm.errors import FracmError

__all__ = [
    "RegistrationError",
    "RegistrationErrorCode",
    "UnknownProfileError",
    "from_validation_error",
]


class RegistrationErrorCode(StrEnum):
    """OAuth error codes returned by the registration endpoints."""

    INVALID_REDIRECT_URI = "invalid_redirect_uri"
    INVALID_CLIENT_METADATA = "invalid_client_metadata"
    INVALID_SOFTWARE_STATEMENT = "invalid_software_statement"
    UNAPPROVED_SOFTWARE_STATEMENT = "unapproved_software_statement"
    INVALID_TOKEN = "invalid_token"


class RegistrationError(FracmError):
    """A registration or client-configuration request was rejected.

    Attributes:
        code: The OAuth error code.
        description: A human-readable ``error_description``. It never contains secrets.
    """

    def __init__(self, code: RegistrationErrorCode, description: str) -> None:
        super().__init__(f"{code}: {description}")
        self.code = code
        self.description = description

    @property
    def status(self) -> int:
        """Return the HTTP status: 401 for ``invalid_token``, otherwise 400."""
        return 401 if self.code is RegistrationErrorCode.INVALID_TOKEN else 400


class UnknownProfileError(FracmError, ValueError):
    """An initial access token was requested for a policy profile that does not exist."""


def from_validation_error(exc: ClientValidationError) -> RegistrationError:
    """Map client validation issues to the RFC 7591 error code.

    Redirect URI problems become ``invalid_redirect_uri``; everything else becomes
    ``invalid_client_metadata``.
    """
    redirect = any(i.code in REDIRECT_CODES for i in exc.issues)
    code = (
        RegistrationErrorCode.INVALID_REDIRECT_URI
        if redirect
        else RegistrationErrorCode.INVALID_CLIENT_METADATA
    )
    description = "; ".join(f"{i.field}: {i.message}" for i in exc.issues)
    return RegistrationError(code, description)
