"""Fakes for the release tools (feature 009): no test runs uv, a server or the network."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence
    from pathlib import Path


@dataclass(frozen=True)
class Result:
    """What a fake command returns."""

    returncode: int = 0
    stdout: str = ""
    stderr: str = ""


@dataclass(frozen=True)
class Call:
    """One recorded command."""

    command: tuple[str, ...]
    cwd: Path
    env: Mapping[str, str] | None


Handler = "Callable[[Call], Result]"


@dataclass
class FakeRunner:
    """Answers commands by their leading words; fails on an unexpected command.

    ``handlers`` maps a command prefix (for example ``("uv", "lock")``) to a function receiving
    the :class:`Call` and returning a :class:`Result`.
    """

    handlers: dict[tuple[str, ...], Callable[[Call], Result]] = field(
        default_factory=dict["tuple[str, ...]", "Callable[[Call], Result]"]
    )
    calls: list[Call] = field(default_factory=list[Call])

    def __call__(
        self, command: Sequence[str], cwd: Path, env: Mapping[str, str] | None = None
    ) -> Result:
        call = Call(tuple(command), cwd, env)
        self.calls.append(call)
        for prefix, handler in sorted(self.handlers.items(), key=lambda kv: -len(kv[0])):
            if call.command[: len(prefix)] == prefix:
                return handler(call)
        msg = f"unexpected command: {call.command}"
        raise AssertionError(msg)


@dataclass
class FakeFetcher:
    """Maps URLs to ``(status, body)``; a list of answers is consumed in order."""

    answers: dict[str, list[tuple[int, bytes]]] = field(
        default_factory=dict["str", "list[tuple[int, bytes]]"]
    )
    calls: list[tuple[str, dict[str, str]]] = field(
        default_factory=list["tuple[str, dict[str, str]]"]
    )

    def __call__(self, url: str, headers: Mapping[str, str]) -> tuple[int, bytes]:
        self.calls.append((url, dict(headers)))
        queue = self.answers.get(url)
        if not queue:
            msg = f"unexpected URL: {url}"
            raise AssertionError(msg)
        return queue.pop(0) if len(queue) > 1 else queue[0]


SERVER = '''r"""Serve something.

Run it::

    docker run -d -p 5432:5432 postgres:17
    export FRACM_DATABASE_URL=postgresql+asyncpg://localhost/x
    uv run uvicorn examples.server:app --port 8000

Then call it.
"""

from __future__ import annotations

import os
from typing import TYPE_CHECKING

from fastapi import FastAPI

import fracm

if TYPE_CHECKING:
    import httpx

URL = os.environ["FRACM_DATABASE_URL"]
app = FastAPI()
'''

CLIENT = '''"""A client without a Run it block."""

import json
import os


def main() -> None:
    import httpx

    print(json.dumps({"token": os.environ.get("FRACM_DEMO_ADMIN_TOKEN")}), httpx)
    print(os.environ["FRACM_PUBLIC_URL"], os.getenv("FRACM_MASTER_KEY"))
'''

BRANDS = '''"""Brands.

Run it::

    uv run uvicorn examples.brands_server:app --port 8000
"""

from fastapi import FastAPI

app = FastAPI()
'''


@pytest.fixture
def examples_dir(tmp_path: Path) -> Path:
    """A small ``examples/`` tree with a server, a client, the brands example and a cache."""
    root = tmp_path / "examples"
    (root / "__pycache__").mkdir(parents=True)
    (root / "__pycache__" / "server.cpython-311.pyc").write_bytes(b"\0")
    (root / "server.py").write_text(SERVER)
    (root / "client.py").write_text(CLIENT)
    (root / "brands_server.py").write_text(BRANDS)
    return root
