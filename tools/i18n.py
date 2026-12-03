"""Regenerate (or check) the UI translation catalogues.

Messages are extracted from ``src/fracm/ui/templates`` and from ``N_("...")`` markers in
``src/fracm``. Two catalogues are written:

- ``en``: the source language (empty translations, so the message ids are shown);
- ``x_test``: a pseudo-locale wrapping every message as ``⟦…⟧`` (SC-011), which reveals
  untranslated text in tests.

Usage: ``python tools/i18n.py`` to write, ``python tools/i18n.py --check`` to verify.
"""

from __future__ import annotations

import ast
import io
import sys
from pathlib import Path

from babel.messages.catalog import Catalog
from babel.messages.extract import extract
from babel.messages.pofile import write_po
from jinja2.ext import babel_extract

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "fracm"
TEMPLATES = SRC / "ui" / "templates"
LOCALES = SRC / "ui" / "locales"


def _python_messages() -> set[str]:
    found: set[str] = set()
    for path in SRC.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "N_"
                and node.args
                and isinstance(node.args[0], ast.Constant)
                and isinstance(node.args[0].value, str)
            ):
                found.add(node.args[0].value)
    return found


def messages() -> list[str]:
    """Return every translatable message id, sorted."""
    found = _python_messages()
    for path in sorted(TEMPLATES.rglob("*.html")):
        with path.open("rb") as handle:
            for item in extract(
                babel_extract,  # type: ignore[arg-type]
                handle,
                options={"extensions": "jinja2.ext.i18n", "trimmed": "true"},
            ):
                message = item[1]
                found.add(message if isinstance(message, str) else message[0])
    return sorted(found)


def render(locale: str, ids: list[str]) -> bytes:
    """Return the ``.po`` file content for ``locale``."""
    catalog = Catalog(locale=None, project="fracm", charset="utf-8")
    for message_id in ids:
        catalog.add(message_id, f"⟦{message_id}⟧" if locale == "x_test" else "")
    buffer = io.BytesIO()
    write_po(buffer, catalog, omit_header=True, width=0)
    header = (
        'msgid ""\nmsgstr ""\n"Content-Type: text/plain; charset=UTF-8\\n"\n'
        f'"Language: {locale}\\n"\n\n'
    )
    return header.encode() + buffer.getvalue()


def main(argv: list[str]) -> int:
    """Write the catalogues, or with ``--check`` report whether they are current."""
    ids = messages()
    stale: list[str] = []
    for locale in ("en", "x_test"):
        path = LOCALES / locale / "LC_MESSAGES" / "fracm.po"
        content = render(locale, ids)
        if "--check" in argv:
            if not path.exists() or path.read_bytes() != content:
                stale.append(locale)
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
    if stale:
        print(f"stale catalogues: {stale}; run python tools/i18n.py")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
