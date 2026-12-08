"""tools/release_checks.py: tag, PyPI and distribution checks of a release (feature 009)."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest
from tools import release_checks

from tests.unit.tools.conftest import FakeFetcher

if TYPE_CHECKING:
    from pathlib import Path

JSON_URL = "https://pypi.org/pypi/fhir-resource-access-control-manager/0.3.0/json"
SIMPLE = "https://pypi.org/simple/"
PAGE = "https://pypi.org/simple/fhir-resource-access-control-manager/"


def run(argv: list[str], fetcher: FakeFetcher | None = None, **kwargs: object) -> int:
    return release_checks.main(argv, fetch=fetcher or FakeFetcher(), **kwargs)  # type: ignore[arg-type]


def test_tag_version(capsys: pytest.CaptureFixture[str]) -> None:
    assert run(["tag-version", "v0.3.0"]) == 0
    assert capsys.readouterr().out == "0.3.0\n"


@pytest.mark.parametrize("tag", ["v0.3", "0.3.0", "v0.3.0-rc1", "v01.2.3", "v0.3.0.dev1"])
def test_invalid_tags(tag: str, capsys: pytest.CaptureFixture[str]) -> None:
    assert run(["tag-version", tag]) == 2
    assert "not a release tag" in capsys.readouterr().err


def test_invalid_version_argument(capsys: pytest.CaptureFixture[str]) -> None:
    assert run(["pypi-absent", "0.3"]) == 2
    assert "not a release version" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("command", "status", "code", "message"),
    [
        ("pypi-absent", 404, 0, ""),
        ("pypi-absent", 200, 1, "0.3.0 is already on PyPI"),
        ("pypi-absent", 503, 1, "HTTP 503"),
        ("pypi-present", 200, 0, ""),
        ("pypi-present", 404, 1, "0.3.0 is not on PyPI; run the full release"),
        ("pypi-present", 500, 1, "HTTP 500"),
    ],
)
def test_pypi_presence(
    command: str, status: int, code: int, message: str, capsys: pytest.CaptureFixture[str]
) -> None:
    fetcher = FakeFetcher({JSON_URL: [(status, b"{}")]})
    assert run([command, "0.3.0"], fetcher) == code
    assert message in capsys.readouterr().err
    assert fetcher.calls[0][1]["User-Agent"] == "fracm-release-checks"


def _dist(tmp_path: Path, *names: str) -> Path:
    folder = tmp_path / "dist"
    folder.mkdir()
    for name in names:
        (folder / name).write_bytes(b"x")
    return folder


SDIST = "fhir_resource_access_control_manager-0.3.0.tar.gz"
WHEEL = "fhir_resource_access_control_manager-0.3.0-py3-none-any.whl"


def test_dist_version(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert run(["dist-version", str(_dist(tmp_path, SDIST, WHEEL, ".gitignore")), "0.3.0"]) == 0
    assert capsys.readouterr().err == ""


@pytest.mark.parametrize(
    ("names", "message"),
    [
        ((SDIST,), WHEEL),
        (
            (
                "fhir_resource_access_control_manager-0.3.1.dev2.tar.gz",
                "fhir_resource_access_control_manager-0.3.1.dev2-py3-none-any.whl",
            ),
            "fhir_resource_access_control_manager-0.3.1.dev2.tar.gz",
        ),
        ((SDIST, WHEEL, "extra.txt"), "extra.txt"),
    ],
)
def test_dist_version_mismatch(
    tmp_path: Path, names: tuple[str, ...], message: str, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run(["dist-version", str(_dist(tmp_path, *names)), "0.3.0"]) == 1
    assert message in capsys.readouterr().err


class Clock:
    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def _page(*versions: str) -> bytes:
    files = [{"filename": f"fhir_resource_access_control_manager-{v}.tar.gz"} for v in versions]
    return json.dumps({"files": files}).encode()


def test_wait_index_until_listed(capsys: pytest.CaptureFixture[str]) -> None:
    clock = Clock()
    fetcher = FakeFetcher(
        {PAGE: [(404, b""), (200, _page("0.2.0")), (200, _page("0.2.0", "0.3.0"))]}
    )
    argv = ["wait-index", SIMPLE, "0.3.0", "--timeout", "600", "--interval", "20"]
    assert run(argv, fetcher, clock=clock, sleep=clock.sleep) == 0
    assert clock.sleeps == [20, 20]
    assert fetcher.calls[0][1]["Accept"] == "application/vnd.pypi.simple.v1+json"
    assert "0.3.0 is on" in capsys.readouterr().out


def test_wait_index_reads_the_versions_key() -> None:
    fetcher = FakeFetcher(
        {PAGE: [(200, json.dumps({"versions": ["0.3.0"], "files": []}).encode())]}
    )
    clock = Clock()
    assert run(["wait-index", SIMPLE, "0.3.0"], fetcher, clock=clock, sleep=clock.sleep) == 0


def test_wait_index_times_out(capsys: pytest.CaptureFixture[str]) -> None:
    clock = Clock()
    fetcher = FakeFetcher({PAGE: [(200, _page("0.2.0"))]})
    argv = ["wait-index", SIMPLE, "0.3.0", "--timeout", "60", "--interval", "20"]
    assert run(argv, fetcher, clock=clock, sleep=clock.sleep) == 1
    assert "0.3.0 not visible on https://pypi.org/simple/ after 60 s" in capsys.readouterr().err


def test_default_fetch_reports_http_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    import io  # noqa: PLC0415
    import urllib.error  # noqa: PLC0415

    def opener(request: object, timeout: float) -> io.BytesIO:
        del request, timeout
        raise urllib.error.HTTPError("https://x", 404, "Not Found", None, io.BytesIO(b"gone"))  # type: ignore[arg-type]

    monkeypatch.setattr("urllib.request.urlopen", opener)
    assert release_checks.http_get("https://x", {}) == (404, b"gone")

    class Response(io.BytesIO):
        status = 200

        def __enter__(self) -> Response:
            return self

        def __exit__(self, *args: object) -> None:
            del args

    def ok(request: object, timeout: float) -> Response:
        del request, timeout
        return Response(b"ok")

    monkeypatch.setattr("urllib.request.urlopen", ok)
    assert release_checks.http_get("https://x", {"A": "b"}) == (200, b"ok")


def test_download_dist(tmp_path: Path) -> None:
    import hashlib  # noqa: PLC0415

    files = [
        {
            "filename": SDIST,
            "url": "https://files/a",
            "digests": {"sha256": hashlib.sha256(b"a").hexdigest()},
        },
        {
            "filename": WHEEL,
            "url": "https://files/b",
            "digests": {"sha256": hashlib.sha256(b"b").hexdigest()},
        },
    ]
    fetcher = FakeFetcher(
        {
            JSON_URL: [(200, json.dumps({"urls": files}).encode())],
            "https://files/a": [(200, b"a")],
            "https://files/b": [(200, b"b")],
        }
    )
    target = tmp_path / "dist"
    assert run(["download-dist", "0.3.0", str(target)], fetcher) == 0
    assert (target / SDIST).read_bytes() == b"a"
    assert (target / WHEEL).read_bytes() == b"b"


@pytest.mark.parametrize(
    ("answers", "message"),
    [
        ({JSON_URL: [(404, b"")]}, "HTTP 404"),
        ({JSON_URL: [(200, b'{"urls": []}')]}, "no files"),
        (
            {
                JSON_URL: [
                    (
                        200,
                        json.dumps(
                            {
                                "urls": [
                                    {
                                        "filename": SDIST,
                                        "url": "https://files/a",
                                        "digests": {"sha256": "0"},
                                    }
                                ]
                            }
                        ).encode(),
                    )
                ],
                "https://files/a": [(200, b"tampered")],
            },
            f"could not download {SDIST} intact",
        ),
    ],
)
def test_download_dist_failures(
    tmp_path: Path,
    answers: dict[str, list[tuple[int, bytes]]],
    message: str,
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert run(["download-dist", "0.3.0", str(tmp_path / "dist")], FakeFetcher(answers)) == 1
    assert message in capsys.readouterr().err
