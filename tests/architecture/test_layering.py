"""Enforce the package layering from research R12 by parsing imports statically."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[2] / "src" / "fracm"
FRAMEWORKS = {"fastapi", "starlette", "sqlalchemy", "alembic"}


def _imports(path: Path) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            names.add(node.module)
    return names


def _modules(package: str) -> list[Path]:
    base = SRC / package
    if base.is_dir():
        return sorted(base.rglob("*.py"))
    single = SRC / f"{package}.py"
    return [single] if single.exists() else []


def _roots(names: set[str]) -> set[str]:
    return {n.split(".")[0] for n in names}


@pytest.mark.parametrize(
    "package", ["scopes", "fhir", "config", "clients", "jose", "oauth", "errors"]
)
def test_pure_packages_avoid_web_and_db_frameworks(package: str) -> None:
    for module in _modules(package):
        assert not (_roots(_imports(module)) & FRAMEWORKS), module


def test_only_db_imports_sqlalchemy_or_alembic() -> None:
    for module in SRC.rglob("*.py"):
        if "db" in module.relative_to(SRC).parts:
            continue
        assert not (_roots(_imports(module)) & {"sqlalchemy", "alembic"}), module


def test_registration_uses_fastapi_only_in_router() -> None:
    for module in _modules("registration"):
        if module.name == "router.py":
            continue
        assert not (_roots(_imports(module)) & FRAMEWORKS), module


def test_scopes_only_depends_on_fhir_and_errors() -> None:
    for module in _modules("scopes"):
        internal = {n for n in _imports(module) if n.startswith("fracm.")}
        assert all(
            n.startswith(("fracm.scopes", "fracm.fhir", "fracm.errors")) for n in internal
        ), module
