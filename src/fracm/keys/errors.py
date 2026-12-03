"""Key provider errors."""

from __future__ import annotations

from fracm.errors import FracmError

__all__ = ["KeyProviderError"]


class KeyProviderError(FracmError):
    """The key provider cannot produce, decrypt or load keys. The server must fail closed."""
