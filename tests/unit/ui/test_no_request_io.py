"""Constitution V: after startup, rendering a page never touches the file system."""

from __future__ import annotations

import builtins
import io
import os
from typing import TYPE_CHECKING, NoReturn

from fracm.config import UiSettings
from fracm.ui import UiRuntime

if TYPE_CHECKING:
    import pytest

PAGES = {"error.html": {"message": "m", "error": "e"}, "base.html": {}}


def _forbidden(*_args: object, **_kwargs: object) -> NoReturn:
    msg = "file-system access while rendering"
    raise AssertionError(msg)


def test_rendering_does_no_file_io(monkeypatch: pytest.MonkeyPatch) -> None:
    runtime = UiRuntime.load(UiSettings(locales=("en", "x_test")))
    for name in (builtins, io):
        monkeypatch.setattr(name, "open", _forbidden)
    monkeypatch.setattr(os, "stat", _forbidden)
    monkeypatch.setattr(os.path, "getmtime", _forbidden)
    for locale in ("en", "x_test"):
        for page, context in PAGES.items():
            assert runtime.render(page, locale, static_url="/s", **context)
