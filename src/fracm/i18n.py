"""Marking translatable text outside templates.

``N_("...")`` returns its argument unchanged; ``tools/i18n.py`` collects the marked strings
into the UI catalogues, and the UI translates them when rendering.
"""

from __future__ import annotations

__all__ = ["N_"]


def N_(message: str) -> str:
    """Mark ``message`` for translation and return it unchanged."""
    return message
