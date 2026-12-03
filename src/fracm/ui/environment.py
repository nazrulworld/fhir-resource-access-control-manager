"""The UI runtime: templates and translations, all loaded once at startup (Constitution V).

:meth:`UiRuntime.load` reads every template source and every catalogue, compiles the templates
and keeps everything in memory. Rendering a page afterwards never touches the file system.

There is one Jinja2 environment per locale, each with its own translations installed, so
rendering is safe under concurrency.
"""

from __future__ import annotations

import io
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Final

import anyio.to_thread
from babel.messages.mofile import write_mo
from babel.messages.pofile import read_po
from babel.support import NullTranslations, Translations
from jinja2 import ChoiceLoader, DictLoader, Environment, FileSystemLoader, StrictUndefined

from fracm.ui.scope_text import ScopeDescription, describe_scopes

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from fracm.config import UiSettings
    from fracm.scopes import ScopeSet

__all__ = [
    "DOMAIN",
    "LOCALES_DIR",
    "STATIC_DIR",
    "TEMPLATES_DIR",
    "UiRuntime",
    "UiState",
    "theme_css",
]

PACKAGE_DIR: Final = Path(__file__).parent
TEMPLATES_DIR: Final = PACKAGE_DIR / "templates"
STATIC_DIR: Final = PACKAGE_DIR / "static"
LOCALES_DIR: Final = PACKAGE_DIR / "locales"
DOMAIN: Final = "fracm"


def load_translations(locale: str, locales_dir: Path = LOCALES_DIR) -> NullTranslations:
    """Load one catalogue at startup.

    The compiled ``.mo`` is used when it is at least as new as the ``.po``; otherwise (a
    development checkout with an edited or uncompiled catalogue) the ``.po`` is compiled in
    memory. Without any catalogue, the message ids are shown.
    """
    folder = locales_dir / locale / "LC_MESSAGES"
    mo_path = folder / f"{DOMAIN}.mo"
    po_path = folder / f"{DOMAIN}.po"
    po_mtime = po_path.stat().st_mtime if po_path.exists() else None
    if mo_path.exists() and (po_mtime is None or mo_path.stat().st_mtime >= po_mtime):
        with mo_path.open("rb") as handle:
            return Translations(handle, domain=DOMAIN)
    if po_mtime is not None:
        with po_path.open("rb") as handle:
            catalog = read_po(handle, locale=None)
        buffer = io.BytesIO()
        write_mo(buffer, catalog)
        buffer.seek(0)
        return Translations(buffer, domain=DOMAIN)
    return NullTranslations()


def theme_css(settings: UiSettings) -> str:
    """Render ``UiSettings.theme`` as a stylesheet (no inline styles, so CSP stays strict)."""
    lines = [f"  {name}: {value};" for name, value in sorted(settings.theme.items())]
    return ":root {\n" + "\n".join(lines) + "\n}\n"


def html_lang(locale: str) -> str:
    """Return the BCP 47 ``lang`` value of a locale (``x_test`` becomes ``en-x-test``)."""
    tag = locale.replace("_", "-")
    return f"en-{tag}" if tag.startswith("x-") else tag


def _describe(scopes: ScopeSet, *, translate: Callable[[str], str]) -> list[ScopeDescription]:
    return describe_scopes(scopes, translate)


class UiRuntime:
    """Compiled templates and loaded catalogues for every configured locale."""

    def __init__(
        self,
        settings: UiSettings,
        environments: Mapping[str, Environment],
        translations: Mapping[str, NullTranslations],
        static: Mapping[str, bytes] | None = None,
    ) -> None:
        self.settings = settings
        self._environments = dict(environments)
        self._translations = dict(translations)
        self.static: dict[str, bytes] = dict(static or {})
        """Static files served by the UI, read at startup."""

    @classmethod
    def load(cls, settings: UiSettings) -> UiRuntime:
        """Read and compile everything (blocking; see :meth:`aload`)."""
        loader = ChoiceLoader(
            [FileSystemLoader(d) for d in settings.template_dirs]
            + [FileSystemLoader(TEMPLATES_DIR)]
        )
        probe = Environment(loader=loader, autoescape=True)
        sources = {
            name: loader.get_source(probe, name)[0]
            for name in loader.list_templates()
            if name.endswith(".html")
        }
        environments: dict[str, Environment] = {}
        translations: dict[str, NullTranslations] = {}
        for locale in settings.locales:
            translations[locale] = load_translations(locale)
            env = Environment(
                loader=DictLoader(sources),
                autoescape=True,
                auto_reload=False,
                cache_size=-1,
                undefined=StrictUndefined,
                extensions=["jinja2.ext.i18n"],
                trim_blocks=True,
                lstrip_blocks=True,
            )
            env.install_gettext_translations(translations[locale], newstyle=True)  # type: ignore[attr-defined]
            for name in sources:
                env.get_template(name)
            environments[locale] = env
        static = {path.name: path.read_bytes() for path in STATIC_DIR.glob("*.css")}
        static["theme.css"] = theme_css(settings).encode()
        return cls(settings, environments, translations, static)

    @classmethod
    async def aload(cls, settings: UiSettings) -> UiRuntime:
        """Load in a worker thread; call once at application startup."""
        return await anyio.to_thread.run_sync(cls.load, settings)

    @property
    def locales(self) -> tuple[str, ...]:
        """The loaded locales."""
        return tuple(self._environments)

    def render(self, name: str, locale: str, **context: object) -> str:
        """Render a preloaded template. Unknown locales use the default locale.

        Templates also receive ``gettext_text`` (translate a message id held in a variable)
        and ``describe_scopes`` (consent lines), both bound to ``locale``.
        """
        env = self._environments.get(locale) or self._environments[self.settings.default_locale]
        translate = partial(self.gettext, locale)
        defaults: dict[str, object] = {
            "locale": locale,
            "html_lang": html_lang(locale),
            "ui": self.settings,
            "gettext_text": translate,
            "describe_scopes": partial(_describe, translate=translate),
        }
        return env.get_template(name).render(**defaults, **context)

    def gettext(self, locale: str, message: str) -> str:
        """Translate one message (for text produced outside templates)."""
        chosen = self._translations.get(locale) or self._translations[self.settings.default_locale]
        return chosen.gettext(message)


class UiState:
    """Holds the :class:`UiRuntime` once it is loaded at application startup.

    Call :meth:`load` from the application's lifespan. Until then UI routes answer 503.
    """

    def __init__(self, settings: UiSettings) -> None:
        self.settings = settings
        self.runtime: UiRuntime | None = None

    async def load(self) -> UiRuntime:
        """Load templates, catalogues and static files in a worker thread."""
        self.runtime = await UiRuntime.aload(self.settings)
        return self.runtime
