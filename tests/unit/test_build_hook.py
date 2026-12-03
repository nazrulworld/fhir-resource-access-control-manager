from __future__ import annotations

import gettext
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _hook_module() -> object:
    spec = importlib.util.spec_from_file_location("hatch_build", ROOT / "hatch_build.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_compile_catalogs(tmp_path: Path) -> None:
    po_dir = tmp_path / "src" / "fracm" / "ui" / "locales" / "da" / "LC_MESSAGES"
    po_dir.mkdir(parents=True)
    po = 'msgid ""\nmsgstr "Content-Type: text/plain; charset=UTF-8\\n"\n\n'
    po += 'msgid "Sign in"\nmsgstr "Log ind"\n'
    (po_dir / "fracm.po").write_text(po, encoding="utf-8")
    compiled = getattr(_hook_module(), "compile_catalogs")(tmp_path)  # noqa: B009
    assert compiled == [po_dir / "fracm.mo"]
    with (po_dir / "fracm.mo").open("rb") as handle:
        assert gettext.GNUTranslations(handle).gettext("Sign in") == "Log ind"


def test_hook_force_includes_compiled_catalogs(tmp_path: Path) -> None:
    module = _hook_module()
    po_dir = tmp_path / "src" / "fracm" / "ui" / "locales" / "en" / "LC_MESSAGES"
    po_dir.mkdir(parents=True)
    (po_dir / "fracm.po").write_text('msgid ""\nmsgstr ""\n', encoding="utf-8")
    hook_cls = getattr(module, "CustomBuildHook")  # noqa: B009
    hook = hook_cls(str(tmp_path), {}, None, None, str(tmp_path / "dist"), "wheel")
    build_data: dict[str, dict[str, str]] = {"force_include": {}}
    hook.initialize("0.0.0", build_data)
    assert build_data["force_include"] == {
        str(po_dir / "fracm.mo"): "fracm/ui/locales/en/LC_MESSAGES/fracm.mo"
    }
