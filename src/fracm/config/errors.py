"""Configuration errors."""

from __future__ import annotations

from fracm.errors import FracmError

__all__ = ["ConfigurationError"]


class ConfigurationError(FracmError):
    """The server configuration is inconsistent (FR-007).

    All problems are reported together. This error is deliberately not a ``ValueError``, because
    Pydantic would wrap a ``ValueError`` raised during validation into its own
    ``ValidationError`` and the list of problems would be lost.

    Attributes:
        problems: One human-readable message per problem, in a stable order.
    """

    def __init__(self, problems: tuple[str, ...]) -> None:
        super().__init__("invalid configuration:\n- " + "\n- ".join(problems))
        self.problems = problems
