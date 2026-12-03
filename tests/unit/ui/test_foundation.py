from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
from babel.support import NullTranslations, Translations

from fracm.config import UiSettings
from fracm.i18n import N_
from fracm.ui import UiRuntime, csrf_token, negotiate_locale, security_headers, verify_csrf
from fracm.ui.environment import load_translations
from fracm.ui.headers import origin_of
from fracm.ui.locale import parse_accept_language

ROOT = Path(__file__).resolve().parents[3]
SETTINGS = UiSettings(locales=("en", "x_test"))
PAGE = {"static_url": "/authorize/static", "message": "The request was invalid.", "error": "x"}


@pytest.fixture(scope="module")
def runtime() -> UiRuntime:
    return UiRuntime.load(SETTINGS)


def test_error_page_renders_accessible_markup(runtime: UiRuntime) -> None:
    html = runtime.render("error.html", "en", **PAGE)
    assert '<html lang="en">' in html
    assert 'href="#main"' in html
    assert 'role="main"' in html
    assert "<script" not in html
    assert "Something went wrong" in html
    assert 'href="/authorize/static/fracm.css"' in html


def test_autoescape(runtime: UiRuntime) -> None:
    html = runtime.render("error.html", "en", **{**PAGE, "message": "<b>x</b>"})
    assert "&lt;b&gt;x&lt;/b&gt;" in html


def test_pseudo_locale_translates_every_string(runtime: UiRuntime) -> None:
    html = runtime.render("error.html", "x_test", **PAGE)
    assert '<html lang="en-x-test">' in html
    assert "⟦Something went wrong⟧" in html
    assert "⟦Secured by fracm⟧" in html
    assert runtime.gettext("x_test", N_("Username")) == "⟦Username⟧"
    assert runtime.gettext("fr", "Username") == "Username"
    assert runtime.locales == ("en", "x_test")


def test_unknown_locale_falls_back_to_default(runtime: UiRuntime) -> None:
    assert "Something went wrong" in runtime.render("error.html", "fr", **PAGE)


def test_template_override_and_theme_options(tmp_path: Path) -> None:
    (tmp_path / "error.html").write_text("custom {{ message }}", encoding="utf-8")
    settings = UiSettings(
        template_dirs=(str(tmp_path),),
        logo_url="https://cdn.example.org/logo.png",
        extra_stylesheet="https://cdn.example.org/extra.css",
    )
    runtime = UiRuntime.load(settings)
    assert runtime.render("error.html", "en", **PAGE) == "custom The request was invalid."
    (tmp_path / "error.html").unlink()
    base = runtime.render("base.html", "en", static_url="/s")
    assert 'src="https://cdn.example.org/logo.png"' in base
    assert 'href="https://cdn.example.org/extra.css"' in base


@pytest.mark.anyio
async def test_async_load() -> None:
    runtime = await UiRuntime.aload(UiSettings())
    assert runtime.locales == ("en",)


def test_translations_loading(tmp_path: Path) -> None:
    assert isinstance(load_translations("da", tmp_path), NullTranslations)
    folder = tmp_path / "da" / "LC_MESSAGES"
    folder.mkdir(parents=True)
    (folder / "fracm.po").write_text(
        'msgid ""\nmsgstr "Content-Type: text/plain; charset=UTF-8\\n"\n\n'
        'msgid "Username"\nmsgstr "Brugernavn"\n',
        encoding="utf-8",
    )
    from_po = load_translations("da", tmp_path)
    assert from_po.gettext("Username") == "Brugernavn"
    from babel.messages.mofile import write_mo  # noqa: PLC0415
    from babel.messages.pofile import read_po  # noqa: PLC0415

    with (folder / "fracm.po").open("rb") as source, (folder / "fracm.mo").open("wb") as target:
        write_mo(target, read_po(source))
    from_mo = load_translations("da", tmp_path)
    assert isinstance(from_mo, Translations)
    assert from_mo.gettext("Username") == "Brugernavn"
    # An edited .po that is newer than the .mo wins.
    import os  # noqa: PLC0415

    mo_time = (folder / "fracm.mo").stat().st_mtime
    (folder / "fracm.po").write_text(
        'msgid ""\nmsgstr "Content-Type: text/plain; charset=UTF-8\\n"\n\n'
        'msgid "Username"\nmsgstr "Bruger"\n',
        encoding="utf-8",
    )
    os.utime(folder / "fracm.po", (mo_time + 10, mo_time + 10))
    assert load_translations("da", tmp_path).gettext("Username") == "Bruger"
    (folder / "fracm.po").unlink()
    assert load_translations("da", tmp_path).gettext("Username") == "Brugernavn"


@pytest.mark.parametrize(
    ("ui_locales", "accept", "expected"),
    [
        ("x-test en", "en", "x_test"),
        (None, "da;q=0.9, x-test;q=0.5", "x_test"),
        ("fr", "de, en;q=0.1", "en"),
        (None, None, "en"),
        (None, "x-test;q=0", "en"),
        (None, "*, x-test;q=bad", "en"),
    ],
)
def test_negotiate_locale(ui_locales: str | None, accept: str | None, expected: str) -> None:
    assert negotiate_locale(SETTINGS, ui_locales=ui_locales, accept_language=accept) == expected


def test_parse_accept_language() -> None:
    assert parse_accept_language("da, en-GB;q=0.8, en;q=0.9") == ["da", "en", "en-GB"]
    assert parse_accept_language("") == []


def test_csrf() -> None:
    token = csrf_token(b"k" * 32, "tx-1", "consent")
    assert verify_csrf(b"k" * 32, "tx-1", "consent", token)
    assert not verify_csrf(b"k" * 32, "tx-2", "consent", token)
    assert not verify_csrf(b"k" * 32, "tx-1", "login", token)
    assert not verify_csrf(b"j" * 32, "tx-1", "consent", token)
    assert not verify_csrf(b"k" * 32, "tx-1", "consent", None)
    assert "=" not in token


def test_security_headers() -> None:
    headers = security_headers(
        form_targets=["https://app.example.org/cb", "https://app.example.org:8443/x?y"],
        extra_style_origins=["https://cdn.example.org"],
    )
    csp = headers["Content-Security-Policy"]
    assert "default-src 'none'" in csp
    assert "frame-ancestors 'none'" in csp
    assert "form-action 'self' https://app.example.org https://app.example.org:8443" in csp
    assert "style-src 'self' https://cdn.example.org" in csp
    assert "script-src" not in csp
    assert headers["X-Frame-Options"] == "DENY"
    assert headers["Referrer-Policy"] == "no-referrer"
    assert headers["Cache-Control"] == "no-store"
    assert security_headers()["Content-Security-Policy"].count("'self'") == 3
    assert origin_of("http://localhost:8000/cb") == "http://localhost:8000"


def _tool() -> object:
    spec = importlib.util.spec_from_file_location("i18n_tool", ROOT / "tools" / "i18n.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_catalogues_are_current() -> None:
    """Fails when a template or N_() string changed without ``python tools/i18n.py``."""
    assert getattr(_tool(), "main")(["--check"]) == 0  # noqa: B009


def test_catalogue_tool_writes_and_detects_staleness(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    tool = _tool()
    monkeypatch.setattr(tool, "LOCALES", tmp_path)
    main = getattr(tool, "main")  # noqa: B009
    assert main(["--check"]) == 1
    assert "stale catalogues" in capsys.readouterr().out
    assert main([]) == 0
    assert main(["--check"]) == 0
    assert "⟦Username⟧" in (tmp_path / "x_test" / "LC_MESSAGES" / "fracm.po").read_text("utf-8")
