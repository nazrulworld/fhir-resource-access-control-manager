"""Errors of the resource-server registry."""

from __future__ import annotations

from typing import Literal, TypeAlias

from fracm.errors import FracmError

__all__ = [
    "ResourceServerAuthenticationError",
    "ResourceServerConflict",
    "ResourceServerNotFound",
    "ResourceServerValidationCode",
    "ResourceServerValidationError",
]

ResourceServerValidationCode: TypeAlias = Literal[
    "invalid-name", "empty-fhir-base-urls", "unknown-fhir-base-url", "invalid-grace"
]


class ResourceServerNotFound(FracmError):
    """No resource server has this id."""

    def __init__(self, rs_id: str) -> None:
        super().__init__(f"resource server {rs_id!r} does not exist")
        self.rs_id = rs_id


class ResourceServerValidationError(FracmError, ValueError):
    """A registration or update is invalid."""

    def __init__(self, code: ResourceServerValidationCode, message: str) -> None:
        super().__init__(message)
        self.code: ResourceServerValidationCode = code


class ResourceServerConflict(FracmError):
    """The resource server changed since it was read (optimistic concurrency)."""

    def __init__(self, rs_id: str) -> None:
        super().__init__(f"resource server {rs_id!r} changed; reload and retry")
        self.rs_id = rs_id


class ResourceServerAuthenticationError(FracmError):
    """The caller is not an active resource server with a valid credential.

    The message never says why, so callers cannot probe credentials (RFC 7662 §4).
    """

    def __init__(self) -> None:
        super().__init__("resource server authentication failed")
