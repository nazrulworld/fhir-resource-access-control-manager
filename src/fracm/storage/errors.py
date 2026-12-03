"""Errors raised by storage backends.

They are re-exported unchanged (same class objects) from :mod:`fracm.clients.errors`.
"""

from __future__ import annotations

from fracm.errors import FracmError

__all__ = ["ClientConflictError", "DuplicateClientError", "ResourceServerVersionConflict"]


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


class ResourceServerVersionConflict(FracmError):
    """A concurrent update changed the resource server first, or it no longer exists."""

    def __init__(self, rs_id: str, expected_version: int) -> None:
        super().__init__(f"resource server {rs_id!r} is not at version {expected_version}")
        self.rs_id = rs_id
        self.expected_version = expected_version
