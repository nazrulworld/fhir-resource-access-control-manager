from __future__ import annotations

from fracm.errors import FracmError
from fracm.scopes import ScopeError


def test_scope_error_is_fracm_error_and_value_error() -> None:
    assert issubclass(ScopeError, FracmError)
    assert issubclass(ScopeError, ValueError)
