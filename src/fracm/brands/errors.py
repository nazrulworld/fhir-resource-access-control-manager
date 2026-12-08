"""Errors of user-access brands (SMART App Launch v2.2.0 brands.html; feature 008).

Messages never contain brand values (names, URLs, identifiers, addresses). Issues carry a rule
``code`` and a JSON-pointer ``path`` only, and entity ids stay in attributes.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from fracm.errors import FracmError

if TYPE_CHECKING:
    from collections.abc import Sequence

    from fracm.brands.model import BrandIssue

__all__ = [
    "BrandAlreadyExists",
    "BrandDataError",
    "BrandError",
    "BrandIfMatchRequired",
    "BrandNotFound",
    "BrandPublicationError",
    "BrandStoreConflict",
    "BrandValidationError",
    "BrandVersionConflict",
    "BundleNotEmpty",
]


def _codes(issues: Sequence[BrandIssue]) -> str:
    return ", ".join(sorted({i.code for i in issues})) or "none"


class BrandError(FracmError):
    """Base class of the user-access brand errors."""


class _IssuesError(BrandError):
    def __init__(self, summary: str, issues: Sequence[BrandIssue]) -> None:
        super().__init__(f"{summary} ({len(issues)} issue(s): {_codes(issues)})")
        self.issues = tuple(issues)


class BrandDataError(_IssuesError):
    """Brand JSON (admin body, seed or stored document) is malformed.

    Attributes:
        issues: The problems, each with a code and a JSON pointer.
    """

    def __init__(self, issues: Sequence[BrandIssue]) -> None:
        super().__init__("brand data is malformed", issues)


class BrandValidationError(_IssuesError):
    """A change would break a brands.html rule or profile invariant (FR-028).

    Attributes:
        issues: The rule errors of the data as it would be after the change.
    """

    def __init__(self, issues: Sequence[BrandIssue]) -> None:
        super().__init__("the change breaks brand rules", issues)


class BrandPublicationError(_IssuesError):
    """No valid brand publication is available (invalid stored data, FR-028).

    Attributes:
        issues: The rule errors that blocked the last publication, if any.
    """

    def __init__(self, issues: Sequence[BrandIssue] = ()) -> None:
        super().__init__("no valid brand publication is available", issues)


class _EntityError(BrandError):
    def __init__(self, summary: str, kind: str, entity_id: str) -> None:
        super().__init__(f"{kind} {summary}")
        self.kind = kind
        self.id = entity_id


class BrandNotFound(_EntityError):
    """The bundle, brand, endpoint or link does not exist.

    Attributes:
        kind: ``bundle``, ``brand``, ``endpoint`` or ``link``.
        id: The entity id (for a link, its FHIR base URL).
    """

    def __init__(self, kind: str, entity_id: str) -> None:
        super().__init__("not found", kind, entity_id)


class BrandAlreadyExists(_EntityError):
    """A create named an id that already exists."""

    def __init__(self, kind: str, entity_id: str) -> None:
        super().__init__("already exists", kind, entity_id)


class BrandVersionConflict(_EntityError):
    """The entity is not at the expected version (optimistic concurrency)."""

    def __init__(self, kind: str, entity_id: str) -> None:
        super().__init__("changed since it was read", kind, entity_id)


class BrandIfMatchRequired(_EntityError):
    """A replace of an existing entity was sent without its expected version."""

    def __init__(self, kind: str, entity_id: str) -> None:
        super().__init__("exists; send its version to replace it", kind, entity_id)


class BrandStoreConflict(BrandError):
    """The store revision moved between reading and committing (research R5)."""

    def __init__(self) -> None:
        super().__init__("the brand store changed concurrently")


class BundleNotEmpty(BrandError):
    """A bundle still has brands, endpoints or discovery links and cannot be deleted.

    Attributes:
        bundle_id: The bundle.
    """

    def __init__(self, bundle_id: str) -> None:
        super().__init__("the brand bundle is not empty")
        self.bundle_id = bundle_id
