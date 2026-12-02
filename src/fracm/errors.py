"""The common exception base for fracm."""

from __future__ import annotations

__all__ = ["FracmError"]


class FracmError(Exception):
    """Base class of every exception raised by fracm.

    Catch this to handle any fracm error. Subclasses may also derive from a built-in exception,
    such as ``ValueError``, where that matches their meaning.
    """
