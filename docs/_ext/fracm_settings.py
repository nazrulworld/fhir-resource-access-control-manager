"""The ``fracm-settings`` directive: a table of every field of a settings object.

Usage in a MyST page::

    ```{fracm-settings} fracm.config.TokenSettings
    ```

Each row shows the field name, its type (with validation bounds), its default and its
description. Descriptions come from the attribute docstring under the field or from the
``Attributes:`` section of the class docstring; a field with neither is a build warning, so the
settings reference can never silently lose a description (US3 scenario 3). Pydantic models and
dataclasses are supported. Types that are themselves fracm classes link to their API entry.
"""

from __future__ import annotations

import dataclasses
import importlib
import inspect
import re
import types
import typing
from typing import TYPE_CHECKING, Any, ClassVar, Final, Literal, cast

from docutils import nodes
from fracm_tables import Cell, table
from pydantic import BaseModel, SecretStr
from pydantic_core import PydanticUndefined
from sphinx import addnodes
from sphinx.pycode import ModuleAnalyzer
from sphinx.util import logging
from sphinx.util.docutils import SphinxDirective

if TYPE_CHECKING:
    from collections.abc import Callable

    from pydantic.fields import FieldInfo
    from sphinx.application import Sphinx
    from sphinx.util.typing import ExtensionMetadata

__all__ = ["SettingsDirective", "SettingsField", "describe_type", "settings_fields", "setup"]

logger = logging.getLogger(__name__)

REQUIRED: Final = "required"
SECRET: Final = "(secret)"
_BOUNDS: Final = (("ge", "≥"), ("gt", ">"), ("le", "≤"), ("lt", "<"), ("max_length", "length ≤"))


@dataclasses.dataclass(frozen=True)
class SettingsField:
    """One row of a settings table.

    Attributes:
        name: Field name.
        annotation: The field's type.
        type_text: Readable type, including validation bounds.
        default: Readable default, ``required`` or ``(secret)``.
        description: Description text, empty when the field is undocumented.
    """

    name: str
    annotation: object
    type_text: str
    default: str
    description: str


def describe_type(annotation: object) -> str:
    """Render a type annotation the way a reader would write it.

    Args:
        annotation: A class, generic alias, union, ``Literal`` or ``None``.

    Returns:
        For example ``frozenset[str] | None`` or ``Literal['RS256']``.
    """
    if annotation is None or annotation is type(None):
        return "None"
    origin = typing.get_origin(annotation)
    args = typing.get_args(annotation)
    if origin is Literal:
        return f"Literal[{', '.join(repr(a) for a in args)}]"
    if origin in {typing.Union, types.UnionType}:
        return " | ".join(describe_type(a) for a in args)
    if origin is not None:
        name = getattr(origin, "__name__", str(origin))
        if not args:  # pragma: no cover - bare generics are not used in settings
            return name
        inner = ", ".join("..." if a is Ellipsis else describe_type(a) for a in args)
        return f"{name}[{inner}]"
    if isinstance(annotation, type):
        return annotation.__name__
    return str(annotation).replace("typing.", "")


def _bounds(info: FieldInfo) -> str:
    found: list[str] = []
    for meta in info.metadata:
        for attribute, symbol in _BOUNDS:
            value = getattr(meta, attribute, None)
            if value is not None:
                found.append(f"{symbol} {value}")
    return f" ({', '.join(found)})" if found else ""


def _default_text(value: object) -> str:
    if isinstance(value, SecretStr):
        return SECRET
    text = repr(value)
    return text if len(text) <= 80 else f"{type(value).__name__}(…)"


def _attributes_section(cls: type) -> dict[str, str]:
    """Parse the Google-style ``Attributes:`` section of a class docstring."""
    doc = inspect.getdoc(cls) or ""
    found: dict[str, str] = {}
    lines = doc.splitlines()
    try:
        start = lines.index("Attributes:") + 1
    except ValueError:
        return found
    current: str | None = None
    for line in lines[start:]:
        if line and not line.startswith(" "):
            break
        match = re.match(r"^ {4}(\w+)(?: \([^)]*\))?: (.*)$", line)
        if match:
            name: str = match.group(1)
            found[name] = match.group(2).strip()
            current = name
        elif current is not None and line.strip():
            found[current] += " " + line.strip()
    return found


def _attribute_docs(cls: type) -> dict[str, str]:
    """Attribute docstrings (the string literal under a field) of ``cls`` and its bases."""
    found: dict[str, str] = {}
    for klass in reversed(cls.__mro__):
        if klass.__module__ in {"builtins", "pydantic.main"}:
            continue
        analyzer = ModuleAnalyzer.for_module(klass.__module__)
        for (scope, name), lines in analyzer.find_attr_docs().items():
            if scope == klass.__qualname__:
                found[name] = " ".join(line.strip() for line in lines if line.strip())
    return found


def settings_fields(cls: type) -> list[SettingsField]:
    """Describe every field of a Pydantic model or dataclass.

    Args:
        cls: The settings class.

    Returns:
        One entry per field, in declaration order.

    Raises:
        TypeError: If ``cls`` is neither a Pydantic model nor a dataclass.
    """
    descriptions = {**_attributes_section(cls), **_attribute_docs(cls)}
    rows: list[SettingsField] = []
    if issubclass(cls, BaseModel):
        for name, info in cls.model_fields.items():
            if info.default is not PydanticUndefined:
                default = _default_text(info.default)
            elif info.default_factory is not None:
                factory = cast("Callable[[], object]", info.default_factory)
                default = _default_text(factory())
            else:
                default = REQUIRED
            annotation = info.annotation
            rows.append(
                SettingsField(
                    name=name,
                    annotation=annotation,
                    type_text=describe_type(annotation) + _bounds(info),
                    default=default,
                    description=descriptions.get(name, ""),
                )
            )
        return rows
    plain: type[object] = cast("Any", cls)  # keeps pyright from narrowing to type[Unknown]
    if getattr(plain, "__dataclass_fields__", None) is not None:
        return _dataclass_fields(plain, descriptions)
    msg = f"{cls!r} is neither a Pydantic model nor a dataclass"
    raise TypeError(msg)


def _dataclass_fields(cls: type[object], descriptions: dict[str, str]) -> list[SettingsField]:
    hints: dict[str, object] = typing.get_type_hints(cls)
    items = cast("tuple[dataclasses.Field[object], ...]", dataclasses.fields(cast("Any", cls)))
    rows: list[SettingsField] = []
    for item in items:
        if item.default is not dataclasses.MISSING:
            default = _default_text(item.default)
        elif item.default_factory is not dataclasses.MISSING:
            default = _default_text(item.default_factory())
        else:
            default = REQUIRED
        hint = hints[item.name]
        rows.append(
            SettingsField(
                name=item.name,
                annotation=hint,
                type_text=describe_type(hint),
                default=default,
                description=descriptions.get(item.name, ""),
            )
        )
    return rows


def _fracm_classes(annotation: object) -> list[type]:
    if isinstance(annotation, type):
        return [annotation] if annotation.__module__.startswith("fracm.") else []
    return [c for arg in typing.get_args(annotation) for c in _fracm_classes(arg)]


class SettingsDirective(SphinxDirective):
    """Render the settings table of the class named by the directive argument."""

    required_arguments: ClassVar[int] = 1
    has_content: ClassVar[bool] = False

    def run(self) -> list[nodes.Node]:
        """Import the class and build its table."""
        path = self.arguments[0]
        module_name, _, class_name = path.rpartition(".")
        try:
            cls = getattr(importlib.import_module(module_name), class_name)
            fields = settings_fields(cls)
        except (ImportError, AttributeError, ValueError, TypeError) as exc:
            logger.warning(
                "fracm-settings cannot document %s: %s", path, exc, location=self.get_location()
            )
            return []
        rows: list[list[Cell]] = []
        for item in fields:
            if not item.description:
                logger.warning(
                    "settings field %s.%s has no description",
                    path,
                    item.name,
                    location=self.get_location(),
                )
            rows.append(
                [
                    nodes.literal(text=item.name),
                    self._type_cell(item),
                    nodes.literal(text=item.default),
                    item.description,
                ]
            )
        return [table(("Field", "Type", "Default", "Description"), rows, classes="fracm-settings")]

    def _type_cell(self, item: SettingsField) -> nodes.Node:
        cell = nodes.inline()
        cell += nodes.literal(text=item.type_text)
        for target in _fracm_classes(item.annotation):
            # The defining path; fracm_apicheck maps it to the public entry.
            ref = addnodes.pending_xref(
                "",
                refdomain="py",
                reftype="class",
                reftarget=f"{target.__module__}.{target.__qualname__}",
                refexplicit=True,
                refdoc=self.env.docname,
            )
            ref += nodes.literal(text=target.__name__)
            cell += nodes.Text(" → ")
            cell += ref
        return cell


def setup(app: Sphinx) -> ExtensionMetadata:
    """Register the ``fracm-settings`` directive."""
    app.add_directive("fracm-settings", SettingsDirective)
    return {"version": "1", "parallel_read_safe": True, "parallel_write_safe": True}
