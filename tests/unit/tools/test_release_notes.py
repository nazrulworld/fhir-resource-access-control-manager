"""tools/release_notes.py: changelog sections, release notes and checksums (feature 009)."""

from __future__ import annotations

import hashlib
from typing import TYPE_CHECKING

import pytest
from tools import release_notes

if TYPE_CHECKING:
    from pathlib import Path

CHANGELOG = """# Changelog

## [Unreleased]

### Added

- Not yet released.

## [0.3.0] - 2026-12-10

### Added

- Brands.

## [0.2.0]

- Older.
"""


@pytest.fixture
def changelog(tmp_path: Path) -> Path:
    path = tmp_path / "CHANGELOG.md"
    path.write_text(CHANGELOG)
    return path


def test_section() -> None:
    assert release_notes.section(CHANGELOG, "0.3.0") == "### Added\n\n- Brands."
    assert release_notes.section(CHANGELOG, "0.2.0") == "- Older."
    assert release_notes.section(CHANGELOG, "0.4.0") is None
    assert release_notes.section(CHANGELOG, "Unreleased") is None


def test_check(changelog: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert release_notes.main(["0.3.0", "--check", "--changelog", str(changelog)]) == 0
    assert capsys.readouterr().out == ""
    assert release_notes.main(["0.4.0", "--check", "--changelog", str(changelog)]) == 1
    assert "CHANGELOG.md has no section for 0.4.0" in capsys.readouterr().err


@pytest.mark.parametrize("version", ["0.3", "v0.3.0", "0.3.0rc1", "01.2.3", "0.3.0.dev1"])
def test_invalid_versions(version: str, capsys: pytest.CaptureFixture[str]) -> None:
    assert release_notes.main([version, "--check"]) == 2
    assert "not a release version" in capsys.readouterr().err


def test_notes_assets_and_sums(
    changelog: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    b = tmp_path / "b.whl"
    a = tmp_path / "a.tar.gz"
    b.write_bytes(b"wheel")
    a.write_bytes(b"sdist")
    sums = tmp_path / "SHA256SUMS"
    argv = ["0.3.0", "--changelog", str(changelog), "--assets", str(b), str(a), "--sums", str(sums)]
    assert release_notes.main(argv) == 0
    out = capsys.readouterr().out
    da, db = hashlib.sha256(b"sdist").hexdigest(), hashlib.sha256(b"wheel").hexdigest()
    assert out.startswith("### Added\n\n- Brands.\n")
    assert "PyPI: https://pypi.org/project/fhir-resource-access-control-manager/0.3.0/" in out
    assert out.index("a.tar.gz") < out.index("b.whl")
    assert f"| `a.tar.gz` | `{da}` |" in out
    assert sums.read_text() == f"{da}  a.tar.gz\n{db}  b.whl\n"


def test_notes_without_assets(changelog: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert release_notes.main(["0.3.0", "--changelog", str(changelog)]) == 0
    assert "## Files" not in capsys.readouterr().out


def test_missing_asset(changelog: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    argv = ["0.3.0", "--changelog", str(changelog), "--assets", str(tmp_path / "nope.whl")]
    assert release_notes.main(argv) == 1
    assert "nope.whl" in capsys.readouterr().err
