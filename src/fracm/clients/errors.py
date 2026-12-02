"""Client registry errors."""

from __future__ import annotations

from fracm.errors import FracmError

__all__ = [
    "ClientConflictError",
    "ClientNotFound",
    "ClientUnavailable",
    "DuplicateClientError",
    "InvalidCursorError",
]


class ClientNotFound(FracmError, LookupError):
    """No client with this identifier exists (administrative lookups)."""

    def __init__(self, client_id: str) -> None:
        super().__init__(f"client {client_id!r} not found")
        self.client_id = client_id


class ClientUnavailable(FracmError):
    """The client cannot be used (FR-018).

    The same error is raised whether the client is unknown, disabled or deleted, so callers
    outside the registry cannot tell these cases apart.
    """

    def __init__(self) -> None:
        super().__init__("client unavailable")


class ClientConflictError(FracmError):
    """A concurrent update changed the client first (FR-017)."""

    def __init__(self, client_id: str, expected_version: int) -> None:
        super().__init__(f"client {client_id!r} is not at version {expected_version}")
        self.client_id = client_id
        self.expected_version = expected_version


class DuplicateClientError(FracmError):
    """A client with this identifier already exists."""

    def __init__(self, client_id: str) -> None:
        super().__init__(f"client {client_id!r} already exists")
        self.client_id = client_id


class InvalidCursorError(FracmError, ValueError):
    """A pagination cursor could not be decoded."""
