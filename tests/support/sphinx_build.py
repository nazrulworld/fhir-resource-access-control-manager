"""Build tiny Sphinx projects in a temporary directory to test the documentation extensions."""

from __future__ import annotations

import sys
from dataclasses import dataclass
from io import StringIO
from pathlib import Path
from typing import TYPE_CHECKING

from sphinx.testing.util import SphinxTestApp
from sphinx.util.console import strip_colors

if TYPE_CHECKING:
    from collections.abc import Mapping

EXT_DIR = Path(__file__).resolve().parents[2] / "docs" / "_ext"


@dataclass(frozen=True)
class BuildResult:
    """Outcome of :func:`build_project`."""

    app: SphinxTestApp
    out: Path
    status: str
    warnings: str

    def html(self, docname: str = "index") -> str:
        """Return the rendered HTML of one page."""
        return (self.out / f"{docname}.html").read_text(encoding="utf-8")


def build_project(
    root: Path,
    pages: Mapping[str, str],
    *,
    extensions: tuple[str, ...],
    conf: Mapping[str, object] | None = None,
    builder: str = "html",
) -> BuildResult:
    """Write ``pages`` (docname → MyST source) under ``root`` and build them.

    The project always loads ``myst_parser`` and uses the ``basic`` theme. Extensions are imported
    from ``docs/_ext``; Sphinx's global registries are reset afterwards so builds do not leak into
    each other.
    """
    if str(EXT_DIR) not in sys.path:
        sys.path.insert(0, str(EXT_DIR))
    src = root / "src"
    for docname, text in pages.items():
        path = src / f"{docname}.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    (src / "conf.py").write_text("", encoding="utf-8")
    overrides: dict[str, object] = {
        "extensions": ["myst_parser", *extensions],
        "html_theme": "basic",
        "myst_enable_extensions": ["colon_fence"],
        "suppress_warnings": ["toc.not_included"],
        **(conf or {}),
    }
    status, warning = StringIO(), StringIO()
    app = SphinxTestApp(
        builder,
        srcdir=src,
        builddir=root / "build",
        freshenv=True,
        confoverrides=overrides,
        status=status,
        warning=warning,
    )
    try:
        app.build()
    finally:
        app.cleanup()
    return BuildResult(
        app=app,
        out=Path(app.outdir),
        status=strip_colors(status.getvalue()),
        warnings=strip_colors(warning.getvalue()),
    )
