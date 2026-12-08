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
    "package",
    [
        "scopes",
        "fhir",
        "config",
        "clients",
        "jose",
        "oauth",
        "errors",
        "context",
        "storage",
        "keys",
        "tokens",
        "authz",
        "token_endpoint",
        "resource_servers",
        "introspection",
        "revocation",
        "guard",
        "appstate",
    ],
)
def test_pure_packages_avoid_web_and_db_frameworks(package: str) -> None:
    for module in _modules(package):
        if module.name == "router.py":
            continue
        assert not (_roots(_imports(module)) & (FRAMEWORKS | {"jinja2"})), module


def test_only_ui_server_and_routers_use_jinja_or_starlette() -> None:
    for module in SRC.rglob("*.py"):
        rel = module.relative_to(SRC).parts
        if rel[0] in {"ui", "server.py", "web", "db"} or module.name == "router.py":
            continue
        roots = _roots(_imports(module))
        assert not (roots & {"jinja2", "starlette"}), module


def test_storage_is_a_neutral_layer() -> None:
    allowed = (
        "fracm.scopes",
        "fracm.oauth",
        "fracm.errors",
        "fracm.clients.model",
        "fracm.storage",
    )
    for module in _modules("storage"):
        internal = {n for n in _imports(module) if n.startswith("fracm")}
        assert all(n.startswith(allowed) for n in internal), module


def test_clients_never_import_authorization_layers() -> None:
    for module in _modules("clients"):
        internal = {n for n in _imports(module) if n.startswith("fracm.")}
        assert not any(
            n.startswith(("fracm.tokens", "fracm.authz", "fracm.keys")) for n in internal
        ), module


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


def test_guard_is_raw_asgi() -> None:
    """The guard middleware speaks raw ASGI, so it works under any ASGI framework (R2)."""
    for module in _modules("guard"):
        assert not (_roots(_imports(module)) & {"starlette", "fastapi"}), module


def test_appstate_uses_fastapi_only_in_router() -> None:
    """App State domain modules stay framework-free (feature 006, plan Constitution Check II)."""
    modules = _modules("appstate")
    assert modules
    for module in modules:
        if module.name == "router.py":
            continue
        assert not (_roots(_imports(module)) & FRAMEWORKS), module


def test_appstate_public_names_are_marked_experimental() -> None:
    """SMART marks App State experimental; every public name says so (FR-019)."""
    import inspect  # noqa: PLC0415

    from fracm import appstate  # noqa: PLC0415

    assert "experimental" in (appstate.__doc__ or "").lower()
    for name in appstate.__all__:
        doc = inspect.getdoc(getattr(appstate, name)) or ""
        assert "experimental" in doc.lower(), name


_BRAND_PURE = (
    "model",
    "codec",
    "rules",
    "render",
    "errors",
    "events",
    "store",
    "memory",
    "publisher",
    "service",
)


@pytest.mark.parametrize("name", _BRAND_PURE)
def test_brand_domain_modules_avoid_frameworks(name: str) -> None:
    """Brand domain modules stay framework-free (feature 008, plan Constitution Check II)."""
    module = SRC / "brands" / f"{name}.py"
    assert not (_roots(_imports(module)) & (FRAMEWORKS | {"jinja2"})), module


def test_only_the_brand_router_imports_fastapi() -> None:
    modules = _modules("brands")
    assert {m.stem for m in modules} == {*_BRAND_PURE, "__init__", "router"}
    for module in modules:
        if module.name == "router.py":
            assert "fastapi" in _roots(_imports(module))
        else:
            assert "fastapi" not in _roots(_imports(module)), module


def test_brand_public_names_are_not_marked_experimental() -> None:
    """User-access brands are STU in SMART v2.2.0, not experimental (spec Maturity note)."""
    import inspect  # noqa: PLC0415

    from fracm import brands  # noqa: PLC0415

    for name in brands.__all__:
        doc = inspect.getdoc(getattr(brands, name)) or ""
        assert "**experimental**" not in doc, name
