"""The ``fracm-settings`` directive (docs/_ext/fracm_settings.py, US3 scenario 3)."""

from __future__ import annotations

import dataclasses
from datetime import timedelta
from typing import TYPE_CHECKING, Literal

import pytest
from fracm_settings import describe_type, settings_fields
from pydantic import BaseModel, Field, SecretStr

from tests.support.sphinx_build import build_project

if TYPE_CHECKING:
    from pathlib import Path

EXT = ("fracm_settings",)


class Inner(BaseModel):
    """Nested settings."""

    flag: bool = False
    """A flag."""


class Sample(BaseModel):
    """Sample settings.

    Attributes:
        name: The name, documented in the
            class docstring over two lines.
    """

    name: str
    lifetime: int = Field(default=60, ge=10, le=300)
    """Lifetime in seconds."""
    secret: SecretStr = SecretStr("hidden")
    """A secret."""
    inner: Inner = Field(default_factory=Inner)
    """Nested settings."""
    tags: frozenset[str] = frozenset()
    """Tags."""
    labels: dict[str, str] = Field(default_factory=dict)
    """Labels."""
    alg: Literal["RS256"] = "RS256"
    """Algorithm."""
    grace: timedelta | None = None
    """Grace period."""
    big: tuple[int, ...] = tuple(range(40))
    """A long default."""
    undocumented: int = 1


@dataclasses.dataclass(frozen=True)
class Plain:
    """A dataclass.

    Attributes:
        size: The size.

        mode: Overridden by the attribute docstring.

    Note:
        Sections after Attributes are not field descriptions.
    """

    size: int
    names: list[str] = dataclasses.field(default_factory=list[str])
    """Names."""
    mode: str = "fast"
    """Mode."""


def test_pydantic_fields() -> None:
    rows = {row.name: row for row in settings_fields(Sample)}
    assert list(rows) == [
        "name",
        "lifetime",
        "secret",
        "inner",
        "tags",
        "labels",
        "alg",
        "grace",
        "big",
        "undocumented",
    ]
    assert rows["name"].default == "required"
    assert rows["name"].description == "The name, documented in the class docstring over two lines."
    assert rows["lifetime"].type_text == "int (≥ 10, ≤ 300)"
    assert rows["lifetime"].default == "60"
    assert rows["secret"].default == "(secret)"
    assert rows["inner"].default == "Inner(…)" or rows["inner"].default.startswith("Inner(")
    assert rows["tags"].default == "frozenset()"
    assert rows["labels"].default == "{}"
    assert rows["alg"].type_text == "Literal['RS256']"
    assert rows["grace"].type_text == "timedelta | None"
    assert rows["big"].default == "tuple(…)"
    assert rows["undocumented"].description == ""


def test_dataclass_fields() -> None:
    rows = {row.name: row for row in settings_fields(Plain)}
    assert rows["size"].default == "required"
    assert rows["size"].description == "The size."
    assert rows["names"].default == "[]"
    assert rows["names"].type_text == "list[str]"
    assert rows["mode"].default == "'fast'"


def test_other_classes_are_rejected() -> None:
    with pytest.raises(TypeError, match="neither a Pydantic model nor a dataclass"):
        settings_fields(int)


@pytest.mark.parametrize(
    ("annotation", "text"),
    [
        (None, "None"),
        (type(None), "None"),
        (int | None, "int | None"),
        (dict[str, int], "dict[str, int]"),
        (tuple[str, ...], "tuple[str, ...]"),
        (Literal["a", "b"], "Literal['a', 'b']"),
        ("Forward", "Forward"),
    ],
)
def test_describe_type(annotation: object, text: str) -> None:
    assert describe_type(annotation) == text


def test_directive_renders_a_table_and_links_fracm_types(tmp_path: Path) -> None:
    result = build_project(
        tmp_path,
        {"index": "# Settings\n\n```{fracm-settings} fracm.config.AppStateSettings\n```\n"},
        extensions=EXT,
    )
    html = result.html()
    assert "fracm-settings" in html
    for column in ("Field", "Type", "Default", "Description"):
        assert f'<th class="head"><p>{column}</p></th>' in html
    assert "retention_grace" in html
    assert result.warnings == ""


def test_directive_links_nested_settings(tmp_path: Path) -> None:
    result = build_project(
        tmp_path,
        {"index": "# S\n\n```{fracm-settings} fracm.config.GuardSettings\n```\n"},
        extensions=EXT,
        conf={"nitpicky": False},
    )
    assert "GuardEndpoint" in result.html()
    assert " → " in result.html()


def test_undocumented_field_and_bad_path_warn(tmp_path: Path) -> None:
    pages = {
        "index": (
            "# S\n\n```{fracm-settings} tests.unit.docs.test_settings_directive.Sample\n```\n\n"
            "```{fracm-settings} fracm.config.Missing\n```\n\n"
            "```{fracm-settings} fracm.nowhere.Thing\n```\n"
        )
    }
    result = build_project(tmp_path, pages, extensions=EXT, conf={"nitpicky": False})
    assert "settings field tests.unit.docs.test_settings_directive.Sample.undocumented" in (
        result.warnings
    )
    assert "fracm-settings cannot document fracm.config.Missing" in result.warnings
    assert "fracm-settings cannot document fracm.nowhere.Thing" in result.warnings
