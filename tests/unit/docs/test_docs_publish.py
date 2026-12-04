"""tools/docs_publish.py: version folders, manifest and redirects on gh-pages (FR-003, FR-020)."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest
from tools.docs_publish import BUILD_INFO, Build, main, parse_version, publish

if TYPE_CHECKING:
    from pathlib import Path

BASE = "https://example.test/fracm/"


@pytest.fixture
def html_dir(tmp_path: Path) -> Path:
    built = tmp_path / "html"
    (built / "guides").mkdir(parents=True)
    (built / "index.html").write_text("<p>home</p>", encoding="utf-8")
    (built / "guides" / "guard.html").write_text("<p>guard</p>", encoding="utf-8")
    (built / "_static").mkdir()
    (built / "_static" / "x.css").write_text("", encoding="utf-8")
    return built


@pytest.fixture
def site(tmp_path: Path) -> Path:
    folder = tmp_path / "site"
    folder.mkdir()
    return folder


def manifest(site: Path) -> list[dict[str, object]]:
    data: list[dict[str, object]] = json.loads((site / "versions.json").read_text("utf-8"))
    return data


def info(site: Path, label: str) -> dict[str, str]:
    data: dict[str, str] = json.loads((site / label / BUILD_INFO).read_text("utf-8"))
    return data


def test_dev_only(site: Path, html_dir: Path) -> None:
    assert publish(site, html_dir, Build("dev", "0.5.0.dev3", "main", "a" * 40), BASE)
    assert (site / "dev" / "guides" / "guard.html").read_text("utf-8") == "<p>guard</p>"
    assert info(site, "dev") == {
        "label": "dev",
        "release": "0.5.0.dev3",
        "ref": "main",
        "sha": "a" * 40,
    }
    assert manifest(site) == [{"name": "dev", "version": "dev", "url": f"{BASE}dev/"}]
    assert 'url=dev/"' in (site / "index.html").read_text("utf-8")
    assert not (site / "stable").exists()
    assert (site / ".nojekyll").is_file()


def test_release_lines_stable_and_redirects(site: Path, html_dir: Path) -> None:
    publish(site, html_dir, Build("dev", "0.6.0.dev1", "main", "d" * 40), BASE)
    publish(site, html_dir, Build("0.3", "0.3.4", "v0.3.4", "c" * 40), BASE)
    publish(site, html_dir, Build("0.10", "0.10.0", "v0.10.0", "b" * 40), BASE)
    assert [entry["name"] for entry in manifest(site)] == ["0.10 (stable)", "dev", "0.3"]
    assert [entry.get("preferred") for entry in manifest(site)] == [True, None, None]
    assert manifest(site)[0]["url"] == f"{BASE}0.10/"
    home = (site / "index.html").read_text("utf-8")
    assert 'url=stable/"' in home
    assert f'rel="canonical" href="{BASE}0.10/"' in home
    guard = (site / "stable" / "guides" / "guard.html").read_text("utf-8")
    assert 'url=../../0.10/guides/guard.html"' in guard
    assert f'href="{BASE}0.10/guides/guard.html"' in guard
    assert 'url=../0.10/index.html"' in (site / "stable" / "index.html").read_text("utf-8")
    assert (site / "0.3" / "index.html").is_file()
    assert (site / "dev" / "index.html").is_file()


def test_patch_releases_replace_their_line_but_never_downgrade(
    site: Path, html_dir: Path, tmp_path: Path
) -> None:
    publish(site, html_dir, Build("0.4", "0.4.2", "v0.4.2", "a" * 40), BASE)
    newer = tmp_path / "newer"
    newer.mkdir()
    (newer / "index.html").write_text("<p>0.4.3</p>", encoding="utf-8")
    assert publish(site, newer, Build("0.4", "0.4.3", "v0.4.3", "b" * 40), BASE)
    assert info(site, "0.4")["release"] == "0.4.3"
    assert not (site / "0.4" / "guides").exists()
    assert not publish(site, html_dir, Build("0.4", "0.4.1", "v0.4.1", "c" * 40), BASE)
    assert info(site, "0.4")["release"] == "0.4.3"
    assert publish(site, newer, Build("0.4", "0.4.3", "v0.4.3", "d" * 40), BASE)  # re-run


@pytest.mark.parametrize(
    ("build", "problem"),
    [
        (Build("latest", "0.4.2", "v0.4.2", "a"), "label must be 'dev' or MAJOR.MINOR"),
        (Build("0.4.2", "0.4.2", "v0.4.2", "a"), "label must be 'dev' or MAJOR.MINOR"),
        (Build("0.5", "0.4.2", "v0.4.2", "a"), "is not in line '0.5'"),
    ],
)
def test_invalid_builds(site: Path, html_dir: Path, build: Build, problem: str) -> None:
    with pytest.raises(ValueError, match=problem):
        publish(site, html_dir, build, BASE)
    assert list(site.iterdir()) == []


def test_unrelated_folders_are_ignored_and_kept(site: Path, html_dir: Path) -> None:
    (site / "assets").mkdir()
    (site / "0.9").mkdir()  # no build info: not a published version
    publish(site, html_dir, Build("1.0", "1.0.0", "v1.0.0", "a" * 40), BASE)
    assert [entry["name"] for entry in manifest(site)] == ["1.0 (stable)"]
    assert (site / "assets").is_dir()


@pytest.mark.parametrize(
    ("release", "parsed"),
    [("0.4.2", (0, 4, 2)), ("1.10.0.dev3+g12", (1, 10, 0)), ("garbage", (0, 0, 0))],
)
def test_parse_version(release: str, parsed: tuple[int, int, int]) -> None:
    assert parse_version(release) == parsed


def test_command_line(site: Path, html_dir: Path, capsys: pytest.CaptureFixture[str]) -> None:
    args = ["--site", str(site), "--html", str(html_dir), "--ref", "v0.4.2", "--sha", "a" * 40]
    assert main([*args, "--label", "0.4", "--release", "0.4.2", "--base-url", BASE[:-1]]) == 0
    assert "published 0.4" in capsys.readouterr().out
    assert manifest(site)[0]["url"] == f"{BASE}0.4/"
    assert main([*args, "--label", "0.4", "--release", "0.4.1", "--base-url", BASE]) == 0
    assert "skipped" in capsys.readouterr().out
    assert main([*args, "--label", "four", "--release", "0.4.2", "--base-url", BASE]) == 2
    assert "label must be" in capsys.readouterr().err
