"""Hatch build hook: compile gettext catalogues (``.po`` → ``.mo``) into the wheel.

The compiled ``.mo`` files are git-ignored, so they are force-included in the build.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from babel.messages.mofile import write_mo
from babel.messages.pofile import read_po
from hatchling.builders.hooks.plugin.interface import BuildHookInterface

LOCALES = Path("src") / "fracm" / "ui" / "locales"


def compile_catalogs(root: Path) -> list[Path]:
    """Compile every gettext catalogue under ``root`` and return the ``.mo`` paths."""
    compiled: list[Path] = []
    for po_path in sorted((root / LOCALES).glob("*/LC_MESSAGES/*.po")):
        with po_path.open("rb") as handle:
            catalog = read_po(handle)
        mo_path = po_path.with_suffix(".mo")
        with mo_path.open("wb") as handle:
            write_mo(handle, catalog)
        compiled.append(mo_path)
    return compiled


class CustomBuildHook(BuildHookInterface):  # type: ignore[type-arg]
    """Compile catalogues before the wheel is assembled."""

    PLUGIN_NAME = "custom"

    def initialize(self, version: str, build_data: dict[str, Any]) -> None:
        """Compile the catalogues and force-include the results."""
        root = Path(self.root)
        for mo_path in compile_catalogs(root):
            build_data["force_include"][str(mo_path)] = str(mo_path.relative_to(root / "src"))
