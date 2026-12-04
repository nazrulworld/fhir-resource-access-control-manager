"""The README is a short overview whose links reach the documentation (FR-013, SC-007)."""

from __future__ import annotations

import re
import tomllib
from typing import TYPE_CHECKING

import pytest

from tests.docs.conftest import ROOT

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.docs
SITE = "https://nazrulworld.github.io/fhir-resource-access-control-manager/stable/"
README = (ROOT / "README.md").read_text(encoding="utf-8")


def test_readme_is_short() -> None:
    assert len(README.splitlines()) <= 150


def test_readme_links_into_the_documentation_resolve(built_html: Path) -> None:
    links = re.findall(re.escape(SITE) + r"([^)>\s#]*)", README)
    assert len(links) >= 15
    missing = [link for link in links if not (built_html / (link or "index.html")).is_file()]
    assert not missing


def test_package_metadata_links_to_the_documentation(built_html: Path) -> None:
    urls = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["urls"]
    assert urls["Documentation"] == SITE
    assert (built_html / urls["Changelog"].removeprefix(SITE)).is_file()
