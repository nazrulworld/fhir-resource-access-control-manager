"""API checks of docs/_ext/fracm_apicheck.py (FR-009, SC-002)."""

from __future__ import annotations

import sys
import types
from typing import TYPE_CHECKING

import pytest
from docutils import nodes
from fracm_apicheck import api_index, constant_doc, missing_api_entries

from tests.support.sphinx_build import build_project

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    from docutils.nodes import Element


@pytest.fixture
def fake_packages() -> Iterator[None]:
    """``fakepkg`` defines ``A`` and ``helper``; ``fakepkg.extra`` re-exports ``A``."""

    class A:
        """A class."""

    A.__module__ = "fakepkg._impl"
    A.__qualname__ = "A"

    def helper() -> None:
        """A function."""

    helper.__module__ = "fakepkg._impl"

    class Boom(Exception):
        """An error."""

    Boom.__module__ = "fakepkg._impl"

    main = types.ModuleType("fakepkg")
    main.__all__ = ["A", "Boom", "LIMIT", "helper"]  # type: ignore[attr-defined]
    main.A = A  # type: ignore[attr-defined]
    main.Boom = Boom  # type: ignore[attr-defined]
    main.LIMIT = 3  # type: ignore[attr-defined]
    main.helper = helper  # type: ignore[attr-defined]
    main._c = 1  # type: ignore[attr-defined]
    extra = types.ModuleType("fakepkg.extra")
    extra.__all__ = ["A", "Shared"]  # type: ignore[attr-defined]
    extra.A = A  # type: ignore[attr-defined]

    class Shared:
        """Defined outside every listed package."""

    Shared.__module__ = "elsewhere"
    extra.Shared = Shared  # type: ignore[attr-defined]
    sys.modules["fakepkg"] = main
    sys.modules["fakepkg.extra"] = extra
    yield
    del sys.modules["fakepkg"], sys.modules["fakepkg.extra"]


@pytest.mark.usefixtures("fake_packages")
def test_api_index_documents_each_object_once() -> None:
    index = api_index(["fakepkg", "fakepkg.extra"])
    entries = {e.name: e for e in index.entries["fakepkg"]}
    assert {name: e.kind for name, e in entries.items()} == {
        "A": "class",
        "Boom": "exception",
        "LIMIT": "data",
        "helper": "function",
    }
    assert not any(e.reexport for e in entries.values())
    extra = {e.name: e for e in index.entries["fakepkg.extra"]}
    assert extra["A"].reexport
    assert extra["A"].owner == "fakepkg.A"
    assert not extra["Shared"].reexport
    assert index.canonical["fakepkg._impl.A"] == "fakepkg.A"
    assert index.aliases["fakepkg.extra.A"] == "fakepkg.A"
    assert "fakepkg._c" not in index.aliases


@pytest.mark.usefixtures("fake_packages")
def test_missing_entries() -> None:
    index = api_index(["fakepkg", "fakepkg.extra"])
    documented = ["fakepkg.A", "fakepkg.Boom", "fakepkg.helper", "fakepkg.extra.Shared"]
    assert missing_api_entries(index, documented) == ["fakepkg.LIMIT"]
    assert missing_api_entries(index, [*documented, "fakepkg.LIMIT"]) == []


def test_constant_doc_reads_the_defining_module() -> None:
    assert constant_doc("fracm.discovery.WELL_KNOWN_PATH") == [
        "Path of the SMART configuration document, relative to each FHIR base URL."
    ]
    assert constant_doc("fracm.errors.FracmError") == []


API_CONF: dict[str, object] = {
    "fracm_api_packages": ["fracm.discovery"],
    "autosummary_generate": False,
    "nitpicky": True,
}


def test_api_build_reports_coverage_and_resolves_references(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[str] = []

    def inventory(app: object, env: object, node: Element, contnode: Element) -> Element | None:
        del app, env
        asked.append(node["reftarget"])
        if node["reftarget"] == "uuid.UUID":
            return None  # not in the inventory: the reference stays unresolved
        link = nodes.reference("", "", refuri=f"https://inventory.test/{node['reftarget']}")
        link += contnode
        return link

    monkeypatch.setattr("fracm_apicheck.intersphinx.missing_reference", inventory)
    page = (
        "# API\n\n"
        "```{eval-rst}\n"
        ".. automodule:: fracm.discovery\n   :no-members:\n\n"
        ".. autodata:: fracm.discovery.WELL_KNOWN_PATH\n"
        ".. autofunction:: fracm.discovery.build_smart_configuration\n"
        ".. autofunction:: fracm.discovery.discovery_router\n"
        "```\n\n"
        "See {py:func}`fracm.discovery.document.build_smart_configuration` and "
        "{py:class}`datetime` and {py:class}`UUID`.\n"
    )
    result = build_project(
        tmp_path,
        {"index": page},
        extensions=("fracm_apicheck",),
        conf={**API_CONF, "nitpicky": False},
    )
    assert "api coverage: 3/3 public names documented" in result.status
    html = result.html()
    assert 'href="#fracm.discovery.build_smart_configuration"' in html
    assert 'href="https://inventory.test/datetime.datetime"' in html
    assert "uuid.UUID" in asked
    assert "inventory.test/uuid" not in html
    assert "datetime.datetime" in asked


def test_api_build_warns_about_gaps(tmp_path: Path) -> None:
    page = (
        "# API\n\n```{eval-rst}\n.. autodata:: fracm.discovery.WELL_KNOWN_PATH\n```\n\n"
        "{py:class}`fracm.nowhere.Thing` and {py:class}`Unknown`, "
        "{py:func}`fracm.discovery.router.discovery_router` and {ref}`nowhere`.\n"
    )
    result = build_project(tmp_path, {"index": page}, extensions=("fracm_apicheck",), conf=API_CONF)
    assert "fracm.discovery.discovery_router is exported in __all__ but has no reference" in (
        result.warnings
    )
    assert "api coverage: 1/3 public names documented" in result.status
    assert "fracm.nowhere.Thing" in result.warnings
    assert "Unknown" in result.warnings
    assert "fracm.discovery.discovery_router" in result.warnings
    assert "undefined label: 'nowhere'" in result.warnings


def test_internal_types_on_api_pages_become_text(tmp_path: Path) -> None:
    page = "# API\n\n{py:class}`fracm.scopes.parser._Internal` and {py:class}`Unknown`.\n"
    result = build_project(
        tmp_path,
        {"reference/api/_autosummary/fracm.x": page, "index": "# Home\n"},
        extensions=("fracm_apicheck",),
        conf={**API_CONF, "fracm_api_packages": []},
    )
    assert "reference target not found" not in result.warnings


def test_docstring_checks(tmp_path: Path) -> None:
    page = (
        "# API\n\n```{eval-rst}\n"
        ".. autodata:: fracm.clients.REDIRECT_CODES\n"
        ".. autodata:: tests.unit.docs.test_apicheck_api.UNDOCUMENTED\n"
        ".. autofunction:: tests.unit.docs.test_apicheck_api.no_docstring\n"
        ".. autodata:: tests.unit.docs.test_apicheck_api.ALIAS\n"
        ".. autodata:: tests.unit.docs.test_apicheck_api.DOCUMENTED\n"
        ".. autoclass:: tests.unit.docs.test_apicheck_api.Documented\n"
        "   :members:\n   :special-members: __init__\n"
        "```\n"
    )
    result = build_project(
        tmp_path, {"index": page}, extensions=("fracm_apicheck",), conf={"nitpicky": False}
    )
    assert "public object tests.unit.docs.test_apicheck_api.no_docstring has no docstring" in (
        result.warnings
    )
    assert "public constant tests.unit.docs.test_apicheck_api.UNDOCUMENTED has no #: doc" in (
        result.warnings
    )
    assert "ALIAS" not in result.warnings
    assert "REDIRECT_CODES" not in result.warnings
    assert "test_apicheck_api.DOCUMENTED" not in result.warnings
    assert "__init__" not in result.warnings
    assert "Its own words." in result.html()


UNDOCUMENTED = frozenset({1})
DOCUMENTED = frozenset({2})
"""Its own words."""


class Documented:
    """A class whose ``__init__`` has no docstring of its own."""

    def __init__(self) -> None:
        pass


ALIAS = int | str


def no_docstring() -> None:
    pass
