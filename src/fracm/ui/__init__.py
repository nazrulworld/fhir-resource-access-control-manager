"""The default user interface: Jinja2 templates, translations, theming and security headers.

This is the only package that renders HTML. Every template can be overridden through
``UiSettings.template_dirs``.
"""

from fracm.ui.csrf import csrf_token, verify_csrf
from fracm.ui.environment import UiRuntime
from fracm.ui.headers import security_headers
from fracm.ui.locale import negotiate_locale
from fracm.ui.scope_text import ScopeDescription, describe_scopes

__all__ = [
    "ScopeDescription",
    "UiRuntime",
    "csrf_token",
    "describe_scopes",
    "negotiate_locale",
    "security_headers",
    "verify_csrf",
]
