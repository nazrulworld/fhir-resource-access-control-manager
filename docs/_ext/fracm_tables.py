"""Build docutils tables for the fracm documentation directives."""

from __future__ import annotations

from typing import TYPE_CHECKING, TypeAlias

from docutils import nodes

if TYPE_CHECKING:
    from collections.abc import Sequence

__all__ = ["Cell", "table"]

Cell: TypeAlias = str | nodes.Node
"""A table cell: plain text, or an inline node such as a literal or a cross-reference."""


def table(
    headers: Sequence[str], rows: Sequence[Sequence[Cell]], *, classes: str
) -> nodes.container:
    """Return a horizontally scrollable table.

    Args:
        headers: Column titles.
        rows: Cells per row; each row has one cell per header.
        classes: CSS class added to the table.

    Returns:
        A container (class ``fracm-table-wrap``) holding the table.
    """
    group = nodes.tgroup(cols=len(headers))
    group.extend(nodes.colspec(colwidth=1) for _ in headers)
    head = nodes.thead()
    head += _row(headers)
    group += head
    body = nodes.tbody()
    body.extend(_row(row) for row in rows)
    group += body
    wrapper = nodes.container(classes=["fracm-table-wrap"])
    wrapper += nodes.table("", group, classes=[classes])
    return wrapper


def _row(cells: Sequence[Cell]) -> nodes.row:
    row = nodes.row()
    for cell in cells:
        entry = nodes.entry()
        paragraph = nodes.paragraph()
        paragraph += nodes.Text(cell) if isinstance(cell, str) else cell
        entry += paragraph
        row += entry
    return row
