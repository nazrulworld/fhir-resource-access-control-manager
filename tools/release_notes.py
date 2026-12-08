"""Release notes from ``CHANGELOG.md``, with the attachments' checksums (feature 009).

The release workflow checks that the changelog has a section for the version before anything
is published, and builds the GitHub release notes from that section.

Usage::

    python tools/release_notes.py 0.3.0 --check
    python tools/release_notes.py 0.3.0 --assets dist/* dist-examples/*.zip --sums SHA256SUMS

Exit codes: 0 success, 1 a check failed (no section, missing asset), 2 invalid arguments.
"""

from __future__ import annotations

import argparse
import hashlib
import re
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from collections.abc import Sequence

ROOT: Final = Path(__file__).resolve().parent.parent
DISTRIBUTION: Final = "fhir-resource-access-control-manager"
RELEASE_VERSION: Final = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")


def section(changelog: str, version: str) -> str | None:
    """Return the body of the ``## [version]`` section (Keep a Changelog), or None."""
    heading = re.compile(rf"^## \[{re.escape(version)}\](?: - .*)?$", re.MULTILINE)
    match = heading.search(changelog)
    if match is None or version == "Unreleased":
        return None
    following = re.compile(r"^## \[", re.MULTILINE).search(changelog, match.end())
    end = following.start() if following else len(changelog)
    return changelog[match.end() : end].strip()


def sha256(path: Path) -> str:
    """Return the hex SHA-256 of a file."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 16), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Release notes from CHANGELOG.md.")
    parser.add_argument("version", help="the release version, for example 0.3.0")
    parser.add_argument("--changelog", type=Path, default=ROOT / "CHANGELOG.md")
    parser.add_argument("--check", action="store_true", help="only check the section exists")
    parser.add_argument("--assets", type=Path, nargs="+", default=[], help="files to list")
    parser.add_argument("--sums", type=Path, help="also write a SHA256SUMS file here")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command line; see the module docstring."""
    args = _parser().parse_args(argv)
    version: str = args.version
    if not RELEASE_VERSION.match(version):
        print(f"{version!r} is not a release version (MAJOR.MINOR.PATCH)", file=sys.stderr)
        return 2
    changelog: Path = args.changelog
    body = section(changelog.read_text(encoding="utf-8"), version)
    if body is None:
        print(f"CHANGELOG.md has no section for {version}", file=sys.stderr)
        return 1
    if args.check:
        return 0
    assets: list[Path] = sorted(args.assets, key=lambda p: p.name)
    missing = [str(p) for p in assets if not p.is_file()]
    if missing:
        print(f"missing release assets: {', '.join(missing)}", file=sys.stderr)
        return 1
    lines = [body, "", f"PyPI: https://pypi.org/project/{DISTRIBUTION}/{version}/"]
    sums = [(sha256(p), p.name) for p in assets]
    if sums:
        lines += ["", "## Files", "", "| File | SHA-256 |", "|---|---|"]
        lines += [f"| `{name}` | `{digest}` |" for digest, name in sums]
    print("\n".join(lines))
    if args.sums is not None:
        args.sums.write_text("".join(f"{d}  {n}\n" for d, n in sums), encoding="utf-8")
    return 0


if __name__ == "__main__":  # pragma: no cover - exercised through main() in tests
    raise SystemExit(main())
