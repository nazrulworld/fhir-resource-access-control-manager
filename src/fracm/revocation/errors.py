"""Errors of administrative grant revocation."""

from __future__ import annotations

from fracm.errors import FracmError

__all__ = ["GrantNotFound", "InvalidGrantFilter"]


class InvalidGrantFilter(FracmError, ValueError):
    """A revocation filter is not one of the allowed combinations (FR-018a).

    Allowed: ``grant_id`` alone, ``user_id`` (optionally with ``client_id``), or ``client_id``.
    """


class GrantNotFound(FracmError):
    """A ``grant_id`` is malformed or names no grant."""

    def __init__(self) -> None:
        super().__init__("no grant has this id")
