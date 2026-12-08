"""tools/examples_bundle.py: the downloadable examples bundle of a release (feature 009)."""

from __future__ import annotations

import tomllib
import zipfile
from typing import TYPE_CHECKING

import pytest
from tools import examples_bundle as eb

from tests.unit.tools.conftest import Call, FakeRunner, Result

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from pathlib import Path

DIST = "fhir-resource-access-control-manager"


def lock_text(version: str) -> str:
    return f'version = 1\n\n[[package]]\nname = "{DIST}"\nversion = "{version}"\n'


def fake_lock(version: str) -> FakeRunner:
    def lock(call: Call) -> Result:
        (call.cwd / "uv.lock").write_text(lock_text(version))
        return Result()

    return FakeRunner({("uv", "lock"): lock})


# --------------------------------------------------------------------------- part 1: functions


def test_discover_imports(examples_dir: Path) -> None:
    paths = eb.example_files(examples_dir)
    assert [p.name for p in paths] == ["brands_server.py", "client.py", "server.py"]
    found = eb.discover_imports(paths)
    assert {"fastapi", "fracm", "httpx", "os", "json", "typing", "__future__"} <= found
    assert eb.third_party(found) == {"fastapi", "fracm", "httpx"}


def test_relative_imports_are_ignored(tmp_path: Path) -> None:
    path = tmp_path / "x.py"
    path.write_text("from . import y\nfrom .z import w\nimport a.b\n")
    assert eb.imports_of(path) == {"a"}


def test_distributions_for() -> None:
    assert eb.distributions_for({"fracm", "fastapi", "httpx", "uvicorn"}) == [
        DIST,
        "fastapi",
        "httpx",
        "uvicorn",
    ]
    with pytest.raises(eb.BundleError, match="add requests to the examples dependency table"):
        eb.distributions_for({"requests"})


def test_layout_problems(tmp_path: Path) -> None:
    (tmp_path / "a.py").write_text("import b\n")
    (tmp_path / "b.py").write_text("from examples.a import x\n")
    (tmp_path / "c.py").write_text("import os\n")
    problems = eb.layout_problems(eb.example_files(tmp_path))
    assert problems == [
        "a.py imports another example (b); examples must stand alone",
        "b.py imports another example (examples); examples must stand alone",
    ]


def test_render_pyproject() -> None:
    text = eb.render_pyproject("0.3.0", [DIST, "fastapi", "httpx", "uvicorn"])
    data = tomllib.loads(text)
    project = data["project"]
    assert project["name"] == "fracm-examples"
    assert project["version"] == "0.3.0"
    assert project["requires-python"] == ">=3.11"
    assert project["dependencies"] == [
        "fastapi",
        f"{DIST}==0.3.0",
        "httpx",
        "uvicorn[standard]",
    ]
    assert data["tool"]["uv"] == {"package": False}
    assert "build-system" not in data


def test_render_readme(examples_dir: Path) -> None:
    text = eb.render_readme("0.3.0", eb.example_files(examples_dir))
    assert text.startswith("# fracm examples 0.3.0\n")
    assert "uv sync --locked" in text
    assert "## server.py" in text
    assert "docker run -d -p 5432:5432 postgres:17" in text
    assert "uv run uvicorn server:app --port 8000" in text
    assert "examples.server" not in text
    # Without a "Run it::" block: a generated line and the variables the example reads.
    assert "uv run python client.py" in text
    assert "Set: `FRACM_DEMO_ADMIN_TOKEN`, `FRACM_MASTER_KEY`, `FRACM_PUBLIC_URL`" in text
    assert "uv run uvicorn brands_server:app --port 8000" in text


def test_run_block_rewrites_repository_paths() -> None:
    source = '''"""Doc.

Start the server first, then. Run it::

    export X=1
    uv run python examples/client.py

    uv run uvicorn examples.client:app

Afterwards.
"""
'''
    assert eb.run_block(source) == (
        "export X=1\nuv run python client.py\n\nuv run uvicorn client:app"
    )
    assert eb.run_intro(source) == "Start the server first, then."
    assert eb.run_block('"""No block."""') is None
    assert eb.run_block("x = 1") is None
    assert eb.run_intro("x = 1") is None
    assert eb.run_intro('"""Doc.\n\nRun it::\n\n    uv run x\n"""') is None


def test_readme_keeps_the_lead_in(tmp_path: Path) -> None:
    path = tmp_path / "client.py"
    path.write_text(
        '"""Client.\n\nStart ``examples/server.py`` first. Run it::\n\n'
        '    uv run python examples/client.py\n"""\n'
    )
    text = eb.render_readme("0.3.0", [path])
    assert "Start ``server.py`` first." in text


def test_generated_run_line_for_an_app_without_block(tmp_path: Path) -> None:
    path = tmp_path / "api.py"
    path.write_text("from fastapi import FastAPI\napp = FastAPI()\n")
    assert "uv run uvicorn api:app --port 8000" in eb.render_readme("0.3.0", [path])


def test_write_zip_is_deterministic(examples_dir: Path, tmp_path: Path) -> None:
    folder = tmp_path / "out" / "fracm-examples-0.3.0"
    eb.assemble(examples_dir, folder, "0.3.0")
    one = eb.write_zip(folder, tmp_path / "one.zip").read_bytes()
    (folder / "server.py").touch()
    two = eb.write_zip(folder, tmp_path / "two.zip").read_bytes()
    assert one == two
    with zipfile.ZipFile(tmp_path / "one.zip") as archive:
        names = archive.namelist()
        assert names == sorted(names)
        assert all(n.startswith("fracm-examples-0.3.0/") for n in names)
        assert not any("__pycache__" in n or n.endswith(".pyc") for n in names)
        assert {i.date_time for i in archive.infolist()} == {(1980, 1, 1, 0, 0, 0)}


# --------------------------------------------------------------------------- part 2: build


def test_build(examples_dir: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    runner = fake_lock("0.3.0")
    out = tmp_path / "dist-examples"
    argv = ["build", "--version", "0.3.0", "--examples", str(examples_dir), "--out", str(out)]
    assert eb.main(argv, runner=runner) == 0
    folder = out / "fracm-examples-0.3.0"
    assert [c.command for c in runner.calls] == [("uv", "lock")]
    assert runner.calls[0].cwd == folder
    env = runner.calls[0].env
    assert env is not None
    assert "UV_FIND_LINKS" not in env
    assert "VIRTUAL_ENV" not in env
    zip_path = out / "fracm-examples-0.3.0.zip"
    assert capsys.readouterr().out.strip() == str(zip_path)
    with zipfile.ZipFile(zip_path) as archive:
        names = set(archive.namelist())
    prefix = "fracm-examples-0.3.0/"
    assert {
        prefix + n
        for n in (
            "brands_server.py",
            "client.py",
            "server.py",
            "pyproject.toml",
            "uv.lock",
            "README.md",
        )
    } == names
    assert not (examples_dir / "pyproject.toml").exists()


def test_build_replaces_a_previous_folder(examples_dir: Path, tmp_path: Path) -> None:
    out = tmp_path / "o"
    stale = out / "fracm-examples-0.3.0" / "stale.py"
    stale.parent.mkdir(parents=True)
    stale.write_text("")
    argv = ["build", "--version", "0.3.0", "--examples", str(examples_dir), "--out", str(out)]
    assert eb.main(argv, runner=fake_lock("0.3.0")) == 0
    assert not stale.exists()


@pytest.mark.parametrize(
    ("runner", "code", "message"),
    [
        (
            fake_lock("0.2.9"),
            1,
            "uv.lock does not pin fhir-resource-access-control-manager to 0.3.0",
        ),
        (
            FakeRunner({("uv", "lock"): lambda c: Result(1, "", "no solution found")}),
            1,
            "no solution found",
        ),
    ],
)
def test_build_failures(
    examples_dir: Path,
    tmp_path: Path,
    runner: FakeRunner,
    code: int,
    message: str,
    capsys: pytest.CaptureFixture[str],
) -> None:
    argv = ["build", "--version", "0.3.0", "--examples", str(examples_dir), "--out", str(tmp_path)]
    assert eb.main(argv, runner=runner) == code
    assert message in capsys.readouterr().err


def test_build_rejects_bad_versions_and_layouts(
    examples_dir: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    argv = ["build", "--version", "0.3", "--examples", str(examples_dir), "--out", str(tmp_path)]
    assert eb.main(argv, runner=FakeRunner()) == 2
    assert "not a release version" in capsys.readouterr().err
    (examples_dir / "bad.py").write_text("import requests\n")
    argv = ["build", "--version", "0.3.0", "--examples", str(examples_dir), "--out", str(tmp_path)]
    assert eb.main(argv, runner=FakeRunner()) == 1
    assert "add requests" in capsys.readouterr().err
    (examples_dir / "bad.py").write_text("import client\n")
    assert eb.main(argv, runner=FakeRunner()) == 1
    assert "bad.py imports another example (client)" in capsys.readouterr().err


# --------------------------------------------------------------------------- part 3: check

DEV = "0.4.0.dev3+g1234abc"
WHEEL = f"fhir_resource_access_control_manager-{DEV}-py3-none-any.whl"


class FakeProcess:
    def __init__(self) -> None:
        self.terminated = False
        self.waited: float | None = None

    def terminate(self) -> None:
        self.terminated = True

    def wait(self, timeout: float | None = None) -> int:
        self.waited = timeout
        return 0


class Harness:
    """Fakes for ``check``: uv commands, the example server and its probe, and the clock."""

    def __init__(
        self, *, lock_version: str = DEV, answers: list[tuple[int, bytes]] | None = None
    ) -> None:
        self.process = FakeProcess()
        self.started: list[tuple[tuple[str, ...], dict[str, str]]] = []
        self.answers = (
            answers if answers is not None else [(0, b""), (200, b'{"resourceType":"Bundle"}')]
        )
        self.now = 0.0

        def lock(call: Call) -> Result:
            (call.cwd / "uv.lock").write_text(lock_text(lock_version))
            return Result()

        self.runner = FakeRunner(
            {
                ("uv", "lock"): lock,
                ("uv", "sync"): lambda c: Result(),
                ("uv", "run"): lambda c: Result(),
            }
        )

    def start(self, command: Sequence[str], cwd: Path, env: Mapping[str, str]) -> FakeProcess:
        del cwd
        self.started.append((tuple(command), dict(env)))
        return self.process

    def probe(self, url: str) -> tuple[int, bytes]:
        assert url.endswith("/brands/good-health.json")
        return self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]

    def clock(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds

    def main(self, argv: list[str]) -> int:
        return eb.main(
            argv,
            runner=self.runner,
            start=self.start,
            probe=self.probe,
            clock=self.clock,
            sleep=self.sleep,
        )


def _wheel(tmp_path: Path, name: str = WHEEL) -> Path:
    folder = tmp_path / "dist"
    folder.mkdir()
    wheel = folder / name
    wheel.write_bytes(b"")
    return wheel


def test_check(examples_dir: Path, tmp_path: Path) -> None:
    before = sorted(p.name for p in examples_dir.iterdir())
    h = Harness()
    wheel = _wheel(tmp_path)
    assert h.main(["check", "--wheel", str(wheel), "--examples", str(examples_dir)]) == 0
    commands = [c.command for c in h.runner.calls]
    assert commands == [
        ("uv", "lock"),
        ("uv", "sync", "--locked"),
        ("uv", "run", "python", "-c", "import fastapi, fracm, httpx"),
    ]
    for call in h.runner.calls:
        assert call.env is not None
        assert call.env["UV_FIND_LINKS"] == str(wheel.parent.resolve())
        assert call.cwd.name == f"fracm-examples-{DEV}"
        assert not call.cwd.is_relative_to(examples_dir)
    command, env = h.started[0]
    assert command[:4] == ("uv", "run", "uvicorn", "brands_server:app")
    assert env["FRACM_PUBLIC_URL"].startswith("http://localhost:")
    assert h.process.terminated
    assert h.process.waited == 10
    assert sorted(p.name for p in examples_dir.iterdir()) == before


def test_check_smoke_failure_still_stops_the_server(
    examples_dir: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    h = Harness(answers=[(200, b"{}")])
    argv = ["check", "--wheel", str(_wheel(tmp_path)), "--examples", str(examples_dir)]
    assert h.main(argv) == 1
    assert "did not serve /brands/good-health.json within 30 s" in capsys.readouterr().err
    assert h.process.terminated


@pytest.mark.parametrize("failing", [("uv", "lock"), ("uv", "sync"), ("uv", "run")])
def test_check_command_failures(
    examples_dir: Path, tmp_path: Path, failing: tuple[str, ...], capsys: pytest.CaptureFixture[str]
) -> None:
    h = Harness()
    h.runner.handlers[failing] = lambda c: Result(1, "", "boom")
    argv = ["check", "--wheel", str(_wheel(tmp_path)), "--examples", str(examples_dir)]
    assert h.main(argv) == 1
    assert "boom" in capsys.readouterr().err
    assert h.started == []


def test_check_lock_pin_and_inputs(
    examples_dir: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    wheel = _wheel(tmp_path)
    argv = ["check", "--wheel", str(wheel), "--examples", str(examples_dir)]
    assert Harness(lock_version="0.0.1").main(argv) == 1
    assert f"does not pin {DIST}" in capsys.readouterr().err
    bad = tmp_path / "other.whl"
    assert Harness().main(["check", "--wheel", str(bad), "--examples", str(examples_dir)]) == 2
    assert "is not a fracm wheel" in capsys.readouterr().err
    (examples_dir / "x.py").write_text("import requests\n")
    assert Harness().main(argv) == 1
    assert "add requests" in capsys.readouterr().err
    (examples_dir / "x.py").unlink()
    (examples_dir / "brands_server.py").unlink()
    assert Harness().main(argv) == 1
    assert "brands_server.py is missing" in capsys.readouterr().err


def test_real_helpers(tmp_path: Path) -> None:
    import sys  # noqa: PLC0415

    result = eb.run_command([sys.executable, "-c", "print('hi')"], tmp_path, None)
    assert (result.returncode, result.stdout.strip()) == (0, "hi")
    process = eb.start_process([sys.executable, "-c", "import time; time.sleep(30)"], tmp_path, {})
    process.terminate()
    assert isinstance(process.wait(10), int)
    port = eb.free_port()
    assert eb.http_probe(f"http://127.0.0.1:{port}/x") == (0, b"")
    env = eb.uv_env(X="1")
    assert env["X"] == "1"
    assert "VIRTUAL_ENV" not in env


def test_http_probe_statuses(monkeypatch: pytest.MonkeyPatch) -> None:
    import io  # noqa: PLC0415
    import urllib.error  # noqa: PLC0415

    def not_found(url: str, timeout: float) -> io.BytesIO:
        del url, timeout
        raise urllib.error.HTTPError("http://x", 404, "Not Found", None, io.BytesIO(b""))  # type: ignore[arg-type]

    monkeypatch.setattr("urllib.request.urlopen", not_found)
    assert eb.http_probe("http://x") == (404, b"")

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
    assert eb.http_probe("http://x") == (200, b"ok")
