"""Build or check the downloadable examples bundle of a release (feature 009, research R8).

The bundle is ``fracm-examples-X.Y.Z.zip``: every ``examples/*.py``, a ``pyproject.toml``
pinning ``fhir-resource-access-control-manager==X.Y.Z``, a ``uv.lock`` generated just before
zipping, and a README. Nothing is written into ``examples/`` and nothing is committed.

Usage::

    python tools/examples_bundle.py build --version 0.3.0 --out dist-examples
    python tools/examples_bundle.py check --wheel dist/fhir_resource_access_control_manager-*.whl

``build`` locks against PyPI (the release must be published). ``check`` is the CI mode: it locks
against the local wheel in a temporary folder, installs with ``uv sync --locked``, imports every
third-party module the examples use and starts the brands example; it publishes nothing.

Exit codes: 0 success, 1 a check failed, 2 invalid arguments.
"""

from __future__ import annotations

import argparse
import ast
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import textwrap
import time
import tomllib
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from typing import TYPE_CHECKING, Final, Protocol, TypeAlias

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping, Sequence

ROOT: Final = Path(__file__).resolve().parent.parent
DISTRIBUTION: Final = "fhir-resource-access-control-manager"
SERVER: Final = "uvicorn[standard]"
RELEASE_VERSION: Final = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")
WHEEL_NAME: Final = re.compile(r"^fhir_resource_access_control_manager-([^-]+)-py3-none-any\.whl$")
SMOKE_EXAMPLE: Final = "brands_server"
SMOKE_PATH: Final = "/brands/good-health.json"
SMOKE_SECONDS: Final = 30

MODULE_DISTRIBUTIONS: Final = {
    "fracm": DISTRIBUTION,
    "asyncpg": "asyncpg",
    "fastapi": "fastapi",
    "httpx": "httpx",
    "jinja2": "jinja2",
    "joserfc": "joserfc",
    "pydantic": "pydantic",
    "sqlalchemy": "sqlalchemy",
    "starlette": "starlette",
    "uvicorn": "uvicorn",
}
"""Third-party modules the examples may import, and the distribution providing each."""


class BundleError(Exception):
    """The examples cannot be bundled (the message says why)."""


class Completed(Protocol):
    """The result of a command (read-only, like :class:`subprocess.CompletedProcess`)."""

    @property
    def returncode(self) -> int:
        """The exit status."""
        ...

    @property
    def stdout(self) -> str:
        """Captured standard output."""
        ...

    @property
    def stderr(self) -> str:
        """Captured standard error."""
        ...


class Process(Protocol):
    """A started background process."""

    def terminate(self) -> None:
        """Ask the process to stop."""

    def wait(self, timeout: float | None = None) -> int:
        """Wait for the process to end."""
        ...


if TYPE_CHECKING:
    Runner: TypeAlias = Callable[[Sequence[str], Path, Mapping[str, str] | None], Completed]


def run_command(command: Sequence[str], cwd: Path, env: Mapping[str, str] | None) -> Completed:
    """Run ``command`` in ``cwd`` and capture its output."""
    return subprocess.run(
        list(command),
        cwd=cwd,
        env=None if env is None else dict(env),
        capture_output=True,
        text=True,
        check=False,
    )


def start_process(command: Sequence[str], cwd: Path, env: Mapping[str, str]) -> Process:
    """Start ``command`` in the background."""
    return subprocess.Popen(
        list(command), cwd=cwd, env=dict(env), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )


def http_probe(url: str) -> tuple[int, bytes]:
    """GET ``url``; return ``(status, body)``, or ``(0, b"")`` when nothing answers."""
    try:
        with urllib.request.urlopen(url, timeout=5) as response:  # noqa: S310 - localhost only
            return int(response.status), response.read()
    except urllib.error.HTTPError as error:
        try:
            return error.code, b""
        finally:
            error.close()
    except OSError:
        return 0, b""


def free_port() -> int:
    """Return a TCP port that is free on localhost."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


# --------------------------------------------------------------------------- analysis


def example_files(folder: Path) -> list[Path]:
    """Return the example modules of ``folder``, sorted by name (caches excluded)."""
    return sorted(p for p in folder.glob("*.py") if p.is_file())


def imports_of(path: Path) -> set[str]:
    """Return the top-level modules ``path`` imports, anywhere in the file (absolute only)."""
    names: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            names.add(node.module.split(".")[0])
    return names


def discover_imports(paths: Iterable[Path]) -> set[str]:
    """Return every top-level module the examples import."""
    return set[str]().union(*(imports_of(p) for p in paths))


def third_party(modules: Iterable[str]) -> set[str]:
    """Drop standard-library modules."""
    return {m for m in modules if m not in sys.stdlib_module_names and m != "__future__"}


def layout_problems(paths: Sequence[Path]) -> list[str]:
    """Return problems with examples that import ``examples`` or each other.

    Each example must stand alone, so that the bundle's run commands work from the unpacked
    folder.
    """
    siblings = {p.stem for p in paths} | {"examples"}
    problems: list[str] = []
    for path in paths:
        others = sorted(imports_of(path) & (siblings - {path.stem}))
        if others:
            names = ", ".join(others)
            problems.append(
                f"{path.name} imports another example ({names}); examples must stand alone"
            )
    return problems


def distributions_for(modules: Iterable[str]) -> list[str]:
    """Map third-party modules to distributions (fracm first, then sorted).

    Raises:
        BundleError: A module is not in :data:`MODULE_DISTRIBUTIONS`.
    """
    unknown = sorted(set(modules) - MODULE_DISTRIBUTIONS.keys())
    if unknown:
        msg = (
            f"add {', '.join(unknown)} to the examples dependency table in "
            "tools/examples_bundle.py (MODULE_DISTRIBUTIONS)"
        )
        raise BundleError(msg)
    found = {MODULE_DISTRIBUTIONS[m] for m in modules}
    return sorted(found, key=lambda d: (d != DISTRIBUTION, d))


def render_pyproject(version: str, distributions: Sequence[str]) -> str:
    """Return the bundle's ``pyproject.toml`` (an application project, not a package)."""
    pinned = {d for d in distributions if d not in {DISTRIBUTION, "uvicorn"}}
    deps = sorted({f"{DISTRIBUTION}=={version}", SERVER, *pinned})
    lines = [
        "[project]",
        'name = "fracm-examples"',
        f'version = "{version}"',
        f'description = "Runnable examples of {DISTRIBUTION} {version}"',
        'requires-python = ">=3.11"',
        "dependencies = [",
        *(f'    "{d}",' for d in deps),
        "]",
        "",
        "[tool.uv]",
        "package = false",
        "",
    ]
    return "\n".join(lines)


def _rewrite(text: str) -> str:
    text = re.sub(r"\bexamples\.(\w+):app\b", r"\1:app", text)
    return re.sub(r"\bexamples/(\w+\.py)", r"\1", text)


def _run_it(source: str) -> tuple[list[str], int] | None:
    docstring = ast.get_docstring(ast.parse(source))
    lines = (docstring or "").splitlines()
    start = next((i for i, line in enumerate(lines) if line.rstrip().endswith("Run it::")), None)
    return None if start is None else (lines, start)


def run_intro(source: str) -> str | None:
    """Return the text before ``Run it::`` on its line (for example "Start X first."), if any."""
    found = _run_it(source)
    if found is None:
        return None
    lines, start = found
    intro = lines[start].rstrip().removesuffix("Run it::").strip()
    return _rewrite(intro) or None


def run_block(source: str) -> str | None:
    """Return the literal block after ``Run it::`` in the module docstring, for the bundle."""
    found = _run_it(source)
    if found is None:
        return None
    lines, start = found
    block: list[str] = []
    for line in lines[start + 1 :]:
        if line.strip() and not line.startswith((" ", "\t")):
            break
        block.append(line)
    return _rewrite(textwrap.dedent("\n".join(block)).strip("\n"))


def _env_vars(tree: ast.AST) -> list[str]:
    names: set[str] = set()
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Subscript)
            and ast.unparse(node.value) == "os.environ"
            and isinstance(node.slice, ast.Constant)
        ):
            names.add(str(node.slice.value))
        elif (
            isinstance(node, ast.Call)
            and ast.unparse(node.func) in {"os.environ.get", "os.getenv"}
            and node.args
            and isinstance(node.args[0], ast.Constant)
        ):
            names.add(str(node.args[0].value))
    return sorted(names)


def _defines_app(tree: ast.Module) -> bool:
    return any(
        isinstance(node, ast.Assign) and any(ast.unparse(t) == "app" for t in node.targets)
        for node in tree.body
    )


def render_readme(version: str, paths: Sequence[Path]) -> str:
    """Return the bundle's README: install, then how to run each example from the folder."""
    lines = [
        f"# fracm examples {version}",
        "",
        f"Runnable examples of `{DISTRIBUTION}` {version}, with every dependency locked.",
        "Run every command from this folder; you need [uv](https://docs.astral.sh/uv/).",
        "",
        "## Install",
        "",
        "```bash",
        "uv sync --locked",
        "```",
        "",
        f"This installs exactly the versions in `uv.lock`, including `{DISTRIBUTION}=={version}`",
        "from PyPI.",
    ]
    for path in paths:
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source)
        summary = (ast.get_docstring(tree) or "").splitlines()
        block = run_block(source)
        lines += ["", f"## {path.name}", ""]
        if summary:
            lines += [summary[0], ""]
        intro = run_intro(source)
        if intro:
            lines += [intro, ""]
        if block is None:
            command = (
                f"uv run uvicorn {path.stem}:app --port 8000"
                if _defines_app(tree)
                else f"uv run python {path.name}"
            )
            variables = _env_vars(tree)
            if variables:
                lines += ["Set: " + ", ".join(f"`{v}`" for v in variables), ""]
            block = command
        lines += ["```bash", block, "```"]
    return "\n".join(lines) + "\n"


# --------------------------------------------------------------------------- assembly


def assemble(examples: Path, folder: Path, version: str) -> list[str]:
    """Write the bundle folder (examples, pyproject.toml, README.md); return its distributions.

    Raises:
        BundleError: An example imports another, or an unknown third-party module.
    """
    paths = example_files(examples)
    problems = layout_problems(paths)
    if problems:
        raise BundleError("\n".join(problems))
    distributions = distributions_for(third_party(discover_imports(paths)))
    if folder.exists():
        shutil.rmtree(folder)
    folder.mkdir(parents=True)
    for path in paths:
        shutil.copy2(path, folder / path.name)
    (folder / "pyproject.toml").write_text(render_pyproject(version, distributions), "utf-8")
    (folder / "README.md").write_text(render_readme(version, paths), "utf-8")
    return distributions


def write_zip(folder: Path, target: Path) -> Path:
    """Zip ``folder`` (as its top-level directory) deterministically; return ``target``."""
    files = sorted(
        p
        for p in folder.rglob("*")
        if p.is_file() and "__pycache__" not in p.parts and p.suffix != ".pyc"
    )
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in files:
            info = zipfile.ZipInfo(
                f"{folder.name}/{path.relative_to(folder).as_posix()}", (1980, 1, 1, 0, 0, 0)
            )
            info.external_attr = 0o644 << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, path.read_bytes())
    return target


def uv_env(**extra: str) -> dict[str, str]:
    """Return the environment for uv: the current one without a parent venv, plus ``extra``."""
    env = {k: v for k, v in os.environ.items() if k not in {"VIRTUAL_ENV", "UV_FIND_LINKS"}}
    env.update(extra)
    return env


def lock_pins(folder: Path, version: str) -> bool:
    """Return whether ``uv.lock`` pins fracm to exactly ``version``."""
    lock = tomllib.loads((folder / "uv.lock").read_text(encoding="utf-8"))
    return any(
        p.get("name") == DISTRIBUTION and p.get("version") == version
        for p in lock.get("package", [])
    )


def _failed(result: Completed, what: str) -> bool:
    if result.returncode == 0:
        return False
    print(f"{what} failed:\n{result.stderr.strip()}", file=sys.stderr)
    return True


def build(version: str, examples: Path, out: Path, runner: Runner) -> int:
    """Build ``out/fracm-examples-<version>.zip`` locked against PyPI."""
    folder = out / f"fracm-examples-{version}"
    try:
        assemble(examples, folder, version)
    except BundleError as exc:
        print(exc, file=sys.stderr)
        return 1
    if _failed(runner(["uv", "lock"], folder, uv_env()), "uv lock"):
        return 1
    if not lock_pins(folder, version):
        print(f"uv.lock does not pin {DISTRIBUTION} to {version}", file=sys.stderr)
        return 1
    print(write_zip(folder, out / f"{folder.name}.zip"))
    return 0


def check(
    wheel: Path,
    examples: Path,
    runner: Runner,
    start: Callable[[Sequence[str], Path, Mapping[str, str]], Process],
    probe: Callable[[str], tuple[int, bytes]],
    clock: Callable[[], float],
    sleep: Callable[[float], None],
) -> int:
    """Lock, install, import and smoke-run the bundle against a local wheel (CI)."""
    match = WHEEL_NAME.match(wheel.name)
    if match is None:
        print(f"{wheel.name} is not a fracm wheel", file=sys.stderr)
        return 2
    version = match.group(1)
    if not (examples / f"{SMOKE_EXAMPLE}.py").is_file():
        print(f"the smoke example {SMOKE_EXAMPLE}.py is missing", file=sys.stderr)
        return 1
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp) / f"fracm-examples-{version}"
        try:
            assemble(examples, folder, version)
        except BundleError as exc:
            print(exc, file=sys.stderr)
            return 1
        env = uv_env(UV_FIND_LINKS=str(wheel.resolve().parent))
        modules = sorted(third_party(discover_imports(example_files(examples))))
        steps: list[tuple[list[str], str]] = [
            (["uv", "lock"], "uv lock"),
            (["uv", "sync", "--locked"], "uv sync --locked"),
            (["uv", "run", "python", "-c", f"import {', '.join(modules)}"], "importing"),
        ]
        for command, what in steps:
            if _failed(runner(command, folder, env), what):
                return 1
            if command[1] == "lock" and not lock_pins(folder, version):
                print(f"uv.lock does not pin {DISTRIBUTION} to {version}", file=sys.stderr)
                return 1
        return _smoke(folder, env, start, probe, clock, sleep)


def _smoke(
    folder: Path,
    env: Mapping[str, str],
    start: Callable[[Sequence[str], Path, Mapping[str, str]], Process],
    probe: Callable[[str], tuple[int, bytes]],
    clock: Callable[[], float],
    sleep: Callable[[float], None],
) -> int:
    port = free_port()
    base = f"http://localhost:{port}"
    command = ["uv", "run", "uvicorn", f"{SMOKE_EXAMPLE}:app", "--port", str(port)]
    process = start(command, folder, {**env, "FRACM_PUBLIC_URL": base})
    try:
        deadline = clock() + SMOKE_SECONDS
        while clock() < deadline:
            status, body = probe(base + SMOKE_PATH)
            if status == 200 and b'"resourceType":"Bundle"' in body:
                return 0
            sleep(1)
        print(
            f"{SMOKE_EXAMPLE} did not serve {SMOKE_PATH} within {SMOKE_SECONDS} s", file=sys.stderr
        )
        return 1
    finally:
        process.terminate()
        process.wait(10)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Build or check the examples bundle.")
    commands = parser.add_subparsers(dest="command", required=True)
    build_cmd = commands.add_parser("build")
    build_cmd.add_argument("--version", required=True)
    build_cmd.add_argument("--examples", type=Path, default=ROOT / "examples")
    build_cmd.add_argument("--out", type=Path, default=ROOT / "dist-examples")
    check_cmd = commands.add_parser("check")
    check_cmd.add_argument("--wheel", type=Path, required=True)
    check_cmd.add_argument("--examples", type=Path, default=ROOT / "examples")
    return parser


def main(
    argv: Sequence[str] | None = None,
    *,
    runner: Runner = run_command,
    start: Callable[[Sequence[str], Path, Mapping[str, str]], Process] = start_process,
    probe: Callable[[str], tuple[int, bytes]] = http_probe,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> int:
    """Run the command line; see the module docstring."""
    args = _parser().parse_args(argv)
    if args.command == "check":
        return check(args.wheel, args.examples, runner, start, probe, clock, sleep)
    version: str = args.version
    if not RELEASE_VERSION.match(version):
        print(f"{version!r} is not a release version (MAJOR.MINOR.PATCH)", file=sys.stderr)
        return 2
    args.out.mkdir(parents=True, exist_ok=True)
    return build(version, args.examples, args.out, runner)


if __name__ == "__main__":  # pragma: no cover - exercised through main() in tests
    raise SystemExit(main())
