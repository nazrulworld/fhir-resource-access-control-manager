"""FR-024: ``fracm.scopes`` must be usable without a web framework, ORM or FHIR models."""

from __future__ import annotations

import json
import subprocess
import sys

FORBIDDEN = ("fastapi", "starlette", "sqlalchemy", "pydantic", "fhir")

PROBE = """
import json, sys, time
start = time.perf_counter()
import fracm.scopes
elapsed = time.perf_counter() - start
roots = sorted({name.split(".")[0] for name in sys.modules})
print(json.dumps({"elapsed": elapsed, "roots": roots}))
"""


def test_scopes_import_is_lightweight() -> None:
    completed = subprocess.run(  # noqa: S603
        [sys.executable, "-c", PROBE], capture_output=True, text=True, check=True
    )
    report = json.loads(completed.stdout)
    loaded = set(report["roots"])
    assert loaded.isdisjoint(FORBIDDEN), loaded & set(FORBIDDEN)
    assert report["elapsed"] < 0.05
