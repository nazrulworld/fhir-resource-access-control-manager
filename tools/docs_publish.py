"""Publish one documentation build into a checkout of the ``gh-pages`` branch.

Each build lives in its own folder: ``dev/`` for the main branch, ``MAJOR.MINOR/`` for a
release line (a later patch release replaces the earlier build of its line). After copying the
build, the script regenerates the files that tie the versions together:

* ``versions.json``: the version-switcher manifest of pydata-sphinx-theme;
* ``stable/``: one redirect page per page of the newest release line;
* ``index.html``: a redirect to ``stable/`` (or ``dev/`` before the first release);
* ``.nojekyll``, so GitHub Pages serves folders starting with an underscore.

Usage::

    python tools/docs_publish.py --site <gh-pages checkout> --html docs/_build/html \
        --label 0.4 --release 0.4.2 --ref v0.4.2 --sha <commit> --base-url <public url>

Exit codes: 0 when published or skipped (an older patch never replaces a newer one), 2 for
invalid arguments.
"""

from __future__ import annotations

import argparse
import html
import json
import re
import shutil
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from collections.abc import Sequence

__all__ = [
    "BUILD_INFO",
    "Build",
    "SiteVersion",
    "main",
    "parse_version",
    "publish",
    "site_versions",
    "write_shared_files",
]

DEV: Final = "dev"
STABLE: Final = "stable"
BUILD_INFO: Final = "_build_info.json"
_LINE: Final = re.compile(r"^(\d+)\.(\d+)$")
_RELEASE: Final = re.compile(r"^(\d+)\.(\d+)\.(\d+)")


@dataclass(frozen=True)
class Build:
    """One documentation build to publish.

    Attributes:
        label: ``dev`` or a release line ``MAJOR.MINOR``.
        release: The full version the build documents, for example ``0.4.2``.
        ref: The git ref it was built from (``main`` or ``v0.4.2``).
        sha: The commit it was built from.
    """

    label: str
    release: str
    ref: str
    sha: str


@dataclass(frozen=True)
class SiteVersion:
    """A version folder present on the site."""

    label: str
    release: str


def parse_version(release: str) -> tuple[int, int, int]:
    """Return ``(major, minor, patch)`` of a release such as ``0.4.2`` (dev suffixes ignored)."""
    match = _RELEASE.match(release)
    if match is None:
        return (0, 0, 0)
    major, minor, patch = match.groups()
    return (int(major), int(minor), int(patch))


def _line_key(label: str) -> tuple[int, int]:
    match = _LINE.match(label)
    assert match is not None  # only called for release lines  # noqa: S101
    return (int(match.group(1)), int(match.group(2)))


def site_versions(site: Path) -> list[SiteVersion]:
    """Return the published versions: release lines newest first, then ``dev`` if present."""
    found: list[SiteVersion] = []
    for folder in site.iterdir():
        info = folder / BUILD_INFO
        if folder.is_dir() and (folder.name == DEV or _LINE.match(folder.name)) and info.is_file():
            release = str(json.loads(info.read_text(encoding="utf-8"))["release"])
            found.append(SiteVersion(folder.name, release))
    lines = sorted((v for v in found if v.label != DEV), key=lambda v: _line_key(v.label))
    dev = [v for v in found if v.label == DEV]
    return [*reversed(lines), *dev]


def _manifest(versions: Sequence[SiteVersion], base_url: str) -> list[dict[str, object]]:
    entries: list[dict[str, object]] = []
    stable = next((v for v in versions if v.label != DEV), None)
    if stable is not None:
        entries.append(
            {
                "name": f"{stable.label} (stable)",
                "version": stable.label,
                "url": f"{base_url}{stable.label}/",
                "preferred": True,
            }
        )
    entries.extend(
        {"name": v.label, "version": v.label, "url": f"{base_url}{v.label}/"}
        for v in versions
        if v.label == DEV
    )
    entries.extend(
        {"name": v.label, "version": v.label, "url": f"{base_url}{v.label}/"}
        for v in versions
        if v.label != DEV and v is not stable
    )
    return entries


def _redirect(target: str, canonical: str) -> str:
    target = html.escape(target, quote=True)
    canonical = html.escape(canonical, quote=True)
    return (
        '<!doctype html>\n<html lang="en"><head><meta charset="utf-8">\n'
        f'<title>Redirecting</title>\n<link rel="canonical" href="{canonical}">\n'
        f'<meta http-equiv="refresh" content="0; url={target}">\n'
        f'</head><body><p><a href="{target}">Continue to the documentation</a>.</p></body></html>\n'
    )


def write_shared_files(site: Path, base_url: str) -> None:
    """Regenerate ``versions.json``, ``stable/``, ``index.html`` and ``.nojekyll``."""
    versions = site_versions(site)
    (site / "versions.json").write_text(
        json.dumps(_manifest(versions, base_url), indent=2) + "\n", encoding="utf-8"
    )
    (site / ".nojekyll").write_text("", encoding="utf-8")
    stable = next((v for v in versions if v.label != DEV), None)
    shutil.rmtree(site / STABLE, ignore_errors=True)
    if stable is None:
        (site / "index.html").write_text(_redirect(f"{DEV}/", f"{base_url}{DEV}/"), "utf-8")
        return
    (site / "index.html").write_text(_redirect(f"{STABLE}/", f"{base_url}{stable.label}/"), "utf-8")
    source = site / stable.label
    for page in source.rglob("*.html"):
        relative = page.relative_to(source)
        depth = len(relative.parts) - 1
        target = "../" * (depth + 1) + f"{stable.label}/{relative.as_posix()}"
        out = site / STABLE / relative
        out.parent.mkdir(parents=True, exist_ok=True)
        canonical = f"{base_url}{stable.label}/{relative.as_posix()}"
        out.write_text(_redirect(target, canonical), encoding="utf-8")


def publish(site: Path, html_dir: Path, build: Build, base_url: str) -> bool:
    """Copy a build into its version folder and regenerate the shared files.

    Args:
        site: A checkout of the ``gh-pages`` branch.
        html_dir: The built HTML.
        build: What was built.
        base_url: Public URL of the site root, ending in ``/``.

    Returns:
        False when an equal or newer patch of the same release line is already published, in
        which case nothing changes.

    Raises:
        ValueError: If the label is neither ``dev`` nor ``MAJOR.MINOR``, or does not match the
            release.
    """
    if build.label != DEV:
        if not _LINE.match(build.label):
            msg = f"label must be 'dev' or MAJOR.MINOR, not {build.label!r}"
            raise ValueError(msg)
        if ".".join(str(n) for n in parse_version(build.release)[:2]) != build.label:
            msg = f"release {build.release!r} is not in line {build.label!r}"
            raise ValueError(msg)
    target = site / build.label
    info = target / BUILD_INFO
    if build.label != DEV and info.is_file():
        published = str(json.loads(info.read_text(encoding="utf-8"))["release"])
        if parse_version(published) > parse_version(build.release):
            return False
    with tempfile.TemporaryDirectory(dir=site) as scratch:
        staged = Path(scratch) / build.label
        shutil.copytree(html_dir, staged)
        (staged / BUILD_INFO).write_text(
            json.dumps(
                {"label": build.label, "release": build.release, "ref": build.ref, "sha": build.sha}
            )
            + "\n",
            encoding="utf-8",
        )
        shutil.rmtree(target, ignore_errors=True)
        staged.rename(target)
    write_shared_files(site, base_url)
    return True


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command line and return the exit code."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n", 1)[0])
    parser.add_argument("--site", type=Path, required=True)
    parser.add_argument("--html", type=Path, required=True)
    parser.add_argument("--label", required=True)
    parser.add_argument("--release", required=True)
    parser.add_argument("--ref", required=True)
    parser.add_argument("--sha", required=True)
    parser.add_argument("--base-url", required=True)
    args = parser.parse_args(argv)
    base_url = str(args.base_url).rstrip("/") + "/"
    build = Build(label=args.label, release=args.release, ref=args.ref, sha=args.sha)
    try:
        published = publish(args.site, args.html, build, base_url)
    except ValueError as exc:
        print(f"docs_publish: {exc}", file=sys.stderr)
        return 2
    outcome = "published" if published else "skipped (newer build present)"
    print(f"docs_publish: {outcome} {build.label}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
