"""The experimental notice and the ``spec`` role (docs/_ext/fracm_notices.py, FR-008)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from tests.support.sphinx_build import build_project

if TYPE_CHECKING:
    from pathlib import Path

EXT = ("fracm_notices",)
TEXT = (
    "This feature is experimental in SMART App Launch v2.2.0; its API may change in minor releases."
)


def test_directive_renders_the_standard_notice_with_content(tmp_path: Path) -> None:
    result = build_project(
        tmp_path,
        {"index": "# Page\n\n```{experimental}\nOnly App State.\n```\n"},
        extensions=EXT,
    )
    html = result.html()
    assert "fracm-experimental" in html
    assert TEXT in html
    assert "Only App State." in html
    assert result.warnings == ""


def test_directive_without_content(tmp_path: Path) -> None:
    result = build_project(
        tmp_path, {"index": "# Page\n\n```{experimental}\n```\n"}, extensions=EXT
    )
    assert TEXT in result.html()


def test_front_matter_inserts_notice_under_the_title(tmp_path: Path) -> None:
    page = "---\nfracm_status: experimental\n---\n# App State\n\nBody text.\n"
    html = build_project(tmp_path, {"index": page}, extensions=EXT).html()
    assert html.index("App State") < html.index(TEXT) < html.index("Body text.")


def test_stable_pages_get_no_notice(tmp_path: Path) -> None:
    page = "---\nfracm_status: stable\n---\n# Scopes\n"
    result = build_project(tmp_path, {"index": page, "other": "# Other\n"}, extensions=EXT)
    assert TEXT not in result.html()
    assert TEXT not in result.html("other")


def test_unknown_status_warns(tmp_path: Path) -> None:
    page = "---\nfracm_status: beta\n---\n# Page\n"
    result = build_project(tmp_path, {"index": page}, extensions=EXT)
    assert "fracm_status must be one of ['experimental', 'stable'], not 'beta'" in result.warnings
    assert TEXT not in result.html()


def test_experimental_page_without_title_warns(tmp_path: Path) -> None:
    page = "---\nfracm_status: experimental\n---\nNo heading here.\n"
    result = build_project(tmp_path, {"index": page}, extensions=EXT)
    assert "experimental page has no title" in result.warnings


def test_spec_role_links_to_the_smart_guide(tmp_path: Path) -> None:
    page = (
        "# Page\n\nSee {spec}`app-launch.html#step-1-register` and "
        "{spec}`scopes-and-launch-context.html`.\n"
    )
    html = build_project(tmp_path, {"index": page}, extensions=EXT).html()
    assert (
        'href="https://hl7.org/fhir/smart-app-launch/STU2.2/app-launch.html#step-1-register"'
        in html
    )
    assert "SMART app-launch §step-1-register" in html
    assert "SMART scopes-and-launch-context<" in html
