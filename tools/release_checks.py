"""Checks the release workflow runs before and after publishing (feature 009, research R3-R7).

Usage::

    python tools/release_checks.py tag-version v0.3.0          # prints 0.3.0
    python tools/release_checks.py pypi-absent 0.3.0           # the version is new on PyPI
    python tools/release_checks.py pypi-present 0.3.0          # the version is on PyPI
    python tools/release_checks.py dist-version dist 0.3.0     # one sdist and one wheel of 0.3.0
    python tools/release_checks.py wait-index https://pypi.org/simple/ 0.3.0 --timeout 600
    python tools/release_checks.py download-dist 0.3.0 dist   # the published files (re-runs)

Exit codes: 0 success, 1 a check failed, 2 invalid arguments. Requests send a generic
``User-Agent``; nothing about the maintainer is sent.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

    Fetch = Callable[[str, Mapping[str, str]], tuple[int, bytes]]

DISTRIBUTION: Final = "fhir-resource-access-control-manager"
FILE_PREFIX: Final = "fhir_resource_access_control_manager"
USER_AGENT: Final = "fracm-release-checks"
RELEASE_VERSION: Final = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")
SIMPLE_JSON: Final = "application/vnd.pypi.simple.v1+json"


def http_get(url: str, headers: Mapping[str, str]) -> tuple[int, bytes]:
    """GET ``url``; return ``(status, body)``, HTTP errors included (30 s timeout)."""
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, **headers})  # noqa: S310 - https URLs only
    try:
        with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310
            return int(response.status), response.read()
    except urllib.error.HTTPError as error:
        try:
            return error.code, error.read()
        finally:
            error.close()


def _headers(**extra: str) -> dict[str, str]:
    return {"User-Agent": USER_AGENT, **extra}


def tag_version(tag: str) -> str | None:
    """Return the version of a ``vMAJOR.MINOR.PATCH`` tag, or None."""
    version = tag.removeprefix("v")
    return version if tag.startswith("v") and RELEASE_VERSION.match(version) else None


def pypi_status(version: str, fetch: Fetch) -> int:
    """Return the HTTP status of the version's PyPI JSON page (200 present, 404 absent)."""
    status, _ = fetch(f"https://pypi.org/pypi/{DISTRIBUTION}/{version}/json", _headers())
    return status


def dist_problems(folder: Path, version: str) -> list[str]:
    """Return problems with ``folder``: it must hold exactly the sdist and wheel of ``version``.

    Hidden files are ignored.
    """
    expected = {
        f"{FILE_PREFIX}-{version}.tar.gz",
        f"{FILE_PREFIX}-{version}-py3-none-any.whl",
    }
    # ``uv build`` also writes a ``.gitignore`` into the folder; hidden files are not published.
    found = {p.name for p in folder.iterdir() if p.is_file() and not p.name.startswith(".")}
    problems = [f"missing {name}" for name in sorted(expected - found)]
    problems += [f"unexpected {name}" for name in sorted(found - expected)]
    return problems


def index_lists(index: str, version: str, fetch: Fetch) -> bool:
    """Return whether the PEP 691 JSON simple page of the index lists ``version``."""
    url = f"{index.rstrip('/')}/{DISTRIBUTION}/"
    status, body = fetch(url, _headers(Accept=SIMPLE_JSON))
    if status != 200:
        return False
    page = json.loads(body)
    if version in page.get("versions", []):
        return True
    names = (str(f.get("filename", "")) for f in page.get("files", []))
    return any(
        n.startswith((f"{FILE_PREFIX}-{version}-", f"{FILE_PREFIX}-{version}.")) for n in names
    )


def download_dist(version: str, folder: Path, fetch: Fetch) -> list[str]:
    """Download the published sdist and wheel of ``version`` into ``folder``.

    Each file's SHA-256 is checked against PyPI's digest. Returns the problems found.
    """
    status, body = fetch(f"https://pypi.org/pypi/{DISTRIBUTION}/{version}/json", _headers())
    if status != 200:
        return [f"PyPI answered HTTP {status} for {version}"]
    files = json.loads(body).get("urls", [])
    if not files:
        return [f"PyPI lists no files for {version}"]
    folder.mkdir(parents=True, exist_ok=True)
    problems: list[str] = []
    for item in files:
        name = Path(str(item["filename"])).name
        status, data = fetch(str(item["url"]), _headers())
        if status != 200 or hashlib.sha256(data).hexdigest() != item["digests"]["sha256"]:
            problems.append(f"could not download {name} intact")
            continue
        (folder / name).write_bytes(data)
    return problems


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Checks of a fracm release.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("tag-version").add_argument("tag")
    for name in ("pypi-absent", "pypi-present"):
        commands.add_parser(name).add_argument("version")
    dist = commands.add_parser("dist-version")
    dist.add_argument("folder", type=Path)
    dist.add_argument("version")
    download = commands.add_parser("download-dist")
    download.add_argument("version")
    download.add_argument("folder", type=Path)
    wait = commands.add_parser("wait-index")
    wait.add_argument("index")
    wait.add_argument("version")
    wait.add_argument("--timeout", type=float, default=600)
    wait.add_argument("--interval", type=float, default=20)
    return parser


def main(
    argv: Sequence[str] | None = None,
    *,
    fetch: Fetch = http_get,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> int:
    """Run the command line; see the module docstring."""
    args = _parser().parse_args(argv)
    if args.command == "tag-version":
        version = tag_version(args.tag)
        if version is None:
            print(f"{args.tag!r} is not a release tag (vMAJOR.MINOR.PATCH)", file=sys.stderr)
            return 2
        print(version)
        return 0
    version = str(args.version)
    if not RELEASE_VERSION.match(version):
        print(f"{version!r} is not a release version (MAJOR.MINOR.PATCH)", file=sys.stderr)
        return 2
    if args.command == "dist-version":
        problems = dist_problems(args.folder, version)
        for problem in problems:
            print(problem, file=sys.stderr)
        return 1 if problems else 0
    if args.command == "download-dist":
        problems = download_dist(version, args.folder, fetch)
        for problem in problems:
            print(problem, file=sys.stderr)
        return 1 if problems else 0
    if args.command == "wait-index":
        return _wait(args.index, version, args.timeout, args.interval, fetch, clock, sleep)
    return _presence(args.command, version, fetch)


def _presence(command: str, version: str, fetch: Fetch) -> int:
    status = pypi_status(version, fetch)
    present, absent = status == 200, status == 404
    if not (present or absent):
        print(f"PyPI answered HTTP {status} for {version}", file=sys.stderr)
        return 1
    if command == "pypi-absent" and present:
        print(f"{version} is already on PyPI; versions cannot be re-released", file=sys.stderr)
        return 1
    if command == "pypi-present" and absent:
        print(f"{version} is not on PyPI; run the full release", file=sys.stderr)
        return 1
    return 0


def _wait(
    index: str,
    version: str,
    timeout: float,
    interval: float,
    fetch: Fetch,
    clock: Callable[[], float],
    sleep: Callable[[float], None],
) -> int:
    deadline = clock() + timeout
    while not index_lists(index, version, fetch):
        if clock() + interval > deadline:
            print(f"{version} not visible on {index} after {timeout:g} s", file=sys.stderr)
            return 1
        sleep(interval)
    print(f"{version} is on {index}")
    return 0


if __name__ == "__main__":  # pragma: no cover - exercised through main() in tests
    raise SystemExit(main())
