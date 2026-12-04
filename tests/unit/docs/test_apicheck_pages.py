# pyright: reportPrivateUsage=false
"""Page checks of docs/_ext/fracm_apicheck.py (FR-004, FR-007, FR-012, FR-022)."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from fracm_apicheck import GUIDE_SECTIONS, check_guide_sections

from tests.support.sphinx_build import build_project

if TYPE_CHECKING:
    from pathlib import Path

EXT = ("fracm_apicheck",)
META = '---\nmyst:\n  html_meta:\n    description: "A page."\n---\n'
GUIDE = META + "# Guide\n\n" + "".join(f"## {title}\n\nText.\n\n" for title in GUIDE_SECTIONS)


def test_clean_page_has_no_warnings(tmp_path: Path) -> None:
    result = build_project(tmp_path, {"index": META + "# Page\n"}, extensions=EXT)
    assert result.warnings == ""
    assert "fragments: 0 []" in result.status


def test_missing_description_warns(tmp_path: Path) -> None:
    result = build_project(tmp_path, {"index": "# Page\n"}, extensions=EXT)
    assert "page has no html_meta.description front matter" in result.warnings


def test_long_description_warns(tmp_path: Path) -> None:
    page = f'---\nmyst:\n  html_meta:\n    description: "{"x" * 161}"\n---\n# Page\n'
    result = build_project(tmp_path, {"index": page}, extensions=EXT)
    assert "html_meta.description is 161 characters; the limit is 160" in result.warnings


def test_other_meta_is_not_a_description(tmp_path: Path) -> None:
    page = '---\nmyst:\n  html_meta:\n    keywords: "smart"\n---\n# Page\n'
    result = build_project(tmp_path, {"index": page}, extensions=EXT)
    assert "page has no html_meta.description" in result.warnings


def test_bare_python_fence_warns(tmp_path: Path) -> None:
    page = META + "# Page\n\n```python\nx = 1\n```\n\n```console\n$ ls\n```\n"
    result = build_project(tmp_path, {"index": page}, extensions=EXT)
    assert result.warnings.count("Python code must be a doctest") == 1


def test_allowed_python_blocks(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "example.py").write_text("x = 1\n", encoding="utf-8")
    page = (
        META
        + "# Page\n\n"
        + "```{doctest}\n>>> 1 + 1\n2\n```\n\n"
        + "```{literalinclude} example.py\n:language: python\n```\n\n"
        + "```{code-block} python\n:class: fragment\n:caption: Needs a server\n\ny = 2\n```\n"
    )
    result = build_project(tmp_path, {"index": page}, extensions=(*EXT, "sphinx.ext.doctest"))
    assert result.warnings == ""
    assert "fragments: 1 ['index:" in result.status


def test_fragment_needs_a_caption(tmp_path: Path) -> None:
    page = META + "# Page\n\n```{code-block} python\n:class: fragment\n\ny = 2\n```\n"
    result = build_project(tmp_path, {"index": page}, extensions=EXT)
    assert "Python code must be a doctest" in result.warnings


def test_guide_skeleton_is_enforced(tmp_path: Path) -> None:
    broken = GUIDE.replace("## Security considerations\n\nText.\n\n", "")
    result = build_project(
        tmp_path,
        {
            "index": META + "# Home\n",
            "guides/index": META + "# Guides\n## Anything\n",
            "guides/good": GUIDE,
            "guides/bad": broken,
        },
        extensions=EXT,
    )
    assert "guides/bad" in result.warnings
    assert "guides/good" not in result.warnings
    assert "guides/index" not in result.warnings


def test_purge_keeps_other_pages_fragments(tmp_path: Path) -> None:
    fragment = "```{code-block} python\n:class: fragment\n:caption: why\n\ny = 2\n```\n"
    result = build_project(
        tmp_path,
        {"index": META + "# A\n\n" + fragment, "other": META + "# B\n\n" + fragment},
        extensions=EXT,
    )
    assert "fragments: 2" in result.status
    env = result.app.env
    result.app.emit("env-purge-doc", env, "index")
    assert [f.split(":")[0] for f in env.fracm_apicheck.fragments] == ["other"]  # type: ignore[attr-defined]


@pytest.mark.parametrize(
    ("titles", "problem"),
    [
        (list(GUIDE_SECTIONS), None),
        ([*GUIDE_SECTIONS, "Next steps"], None),
        (["Purpose", "Troubleshooting", *GUIDE_SECTIONS[1:]], None),
        (list(GUIDE_SECTIONS[:-1]), "in this order"),
        ([GUIDE_SECTIONS[1], GUIDE_SECTIONS[0], *GUIDE_SECTIONS[2:]], "in this order"),
        ([*GUIDE_SECTIONS, "Extras"], "unexpected guide sections ['Extras']"),
    ],
)
def test_check_guide_sections(titles: list[str], problem: str | None) -> None:
    result = check_guide_sections(titles)
    if problem is None:
        assert result is None
    else:
        assert result is not None
        assert problem in result


def test_parallel_reads_merge_fragments(tmp_path: Path) -> None:
    from fracm_apicheck import _merge, _state  # noqa: PLC0415 - private helpers under test

    result = build_project(tmp_path, {"index": META + "# A\n"}, extensions=EXT)
    env = result.app.env

    class Other:
        fracm_apicheck = type(_state(env))(fragments=["other:1"])

    _merge(result.app, env, [], Other())  # type: ignore[arg-type]
    assert _state(env).fragments == ["other:1"]


def test_failed_build_reports_nothing(tmp_path: Path) -> None:
    from fracm_apicheck import _report  # noqa: PLC0415 - private helper under test

    result = build_project(tmp_path, {"index": META + "# A\n"}, extensions=EXT)
    _report(result.app, RuntimeError("boom"))  # returns without logging
