"""Errors of the authorization and token endpoints (RFC 6749 §4.1.2.1, §5.2)."""

from __future__ import annotations

from fracm.errors import FracmError

__all__ = ["AuthorizationError", "InvalidClient", "TokenEndpointError"]


class AuthorizationError(FracmError):
    """An ``/authorize`` failure.

    Attributes:
        error: The OAuth error code, e.g. ``invalid_request``.
        description: A human-readable description (never containing secrets).
        redirectable: Whether the error may be sent to the client's redirect URI. It is False
            when the client or redirect URI could not be trusted (no open redirector).
        redirect_uri: The validated redirect URI, for redirectable errors.
        state: The request ``state`` to echo, if any.
        status: The HTTP status of the error page, for errors that are not redirected.
    """

    def __init__(
        self,
        error: str,
        description: str,
        *,
        redirectable: bool,
        redirect_uri: str | None = None,
        state: str | None = None,
        status: int = 400,
    ) -> None:
        super().__init__(f"{error}: {description}")
        self.error = error
        self.description = description
        self.redirectable = redirectable and redirect_uri is not None
        self.redirect_uri = redirect_uri
        self.state = state
        self.status = status


class TokenEndpointError(FracmError):
    """A ``/token`` failure, sent as a JSON error with ``status``."""

    def __init__(self, error: str, description: str, *, status: int = 400) -> None:
        super().__init__(f"{error}: {description}")
        self.error = error
        self.description = description
        self.status = status


class InvalidClient(TokenEndpointError):
    """Client authentication failed (HTTP 401, ``invalid_client``).

    Attributes:
        basic: Whether HTTP Basic was attempted; the response then carries
            ``WWW-Authenticate: Basic`` (RFC 6749 §5.2).
    """

    def __init__(
        self, description: str = "client authentication failed", *, basic: bool = False
    ) -> None:
        super().__init__("invalid_client", description, status=401)
        self.basic = basic
