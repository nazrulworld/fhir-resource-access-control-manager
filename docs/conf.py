"""Sphinx configuration for the fracm documentation.

Build from the repository root with ``make -C docs html`` (see ``docs/Makefile``). CI publishes
each build into one folder of the ``gh-pages`` branch; these environment variables tell a build
where it will live:

* ``DOCS_VERSION_LABEL``: ``dev`` or ``MAJOR.MINOR`` (default ``dev``);
* ``DOCS_VERSIONS_URL``: URL of the version-switcher manifest (default: the local placeholder);
* ``DOCS_BASE_URL``: absolute URL of this version's root, for the sitemap and canonical links.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from fracm._version import version as fracm_version

DOCS = Path(__file__).resolve().parent
sys.path.insert(0, str(DOCS / "_ext"))
sys.path.insert(0, str(DOCS.parent))  # `examples` for the endpoint catalogue

SITE = "https://nazrul.dk/fhir-resource-access-control-manager/"
REPOSITORY = "https://github.com/nazrulworld/fhir-resource-access-control-manager"
VERSION_LABEL = os.environ.get("DOCS_VERSION_LABEL", "dev")
VERSIONS_URL = os.environ.get("DOCS_VERSIONS_URL", "_static/versions.json")
BASE_URL = os.environ.get("DOCS_BASE_URL", f"{SITE}{VERSION_LABEL}/")

# --------------------------------------------------------------------------- project
project = "fhir-resource-access-control-manager"
author = "fhir-resource-access-control-manager contributors"
copyright = "fhir-resource-access-control-manager contributors, Apache-2.0"
release = fracm_version
version = ".".join(release.split(".")[:2])

# --------------------------------------------------------------------------- general
extensions = [
    "myst_parser",
    "sphinx.ext.autodoc",
    "sphinx.ext.autosummary",
    "sphinx.ext.napoleon",
    "sphinx.ext.doctest",
    "sphinx.ext.intersphinx",
    "sphinx.ext.viewcode",
    "sphinx_design",
    "sphinx_copybutton",
    "sphinx_sitemap",
    "notfound.extension",
    "fracm_notices",
    "fracm_apicheck",
    "fracm_settings",
    "fracm_endpoints",
]
source_suffix = {".md": "markdown", ".rst": "restructuredtext"}  # autosummary writes .rst
root_doc = "index"
exclude_patterns = ["_build", "Thumbs.db", ".DS_Store"]
templates_path = ["_templates"]
nitpicky = True
# References into third-party packages without an inventory, and typing internals.
suppress_warnings = [
    # A bare annotation such as ``Clock`` matches each package that re-exports it; they are the
    # same object, so whichever entry Sphinx picks is right.
    "ref.python",
]
nitpick_ignore_regex = [
    (
        r"py:.*",
        r"(starlette|fastapi|httpx|httpcore|jinja2|joserfc|argon2|asyncpg|alembic|anyio|babel)\..*",
    ),
    (r"py:.*", r"(_typeshed|typing_extensions)\..*"),
    (r"py:class", r"pydantic\.types\.JsonValue"),  # not in pydantic's inventory
    (r"py:class", r"(T|T_co|_T|P|R|Self)"),
]
rfc_base_url = "https://www.rfc-editor.org/rfc/"

# --------------------------------------------------------------------------- MyST
myst_enable_extensions = ["colon_fence", "deflist", "fieldlist", "attrs_inline", "attrs_block"]
myst_heading_anchors = 3

# --------------------------------------------------------------------------- API reference
autosummary_generate = True
autosummary_ignore_module_all = False
autosummary_imported_members = True
autodoc_typehints = "description"
autodoc_typehints_format = "short"
autodoc_member_order = "bysource"
autodoc_class_signature = "separated"
autodoc_default_options = {"members": True, "show-inheritance": True}
autodoc_preserve_defaults = True
napoleon_google_docstring = True
napoleon_numpy_docstring = False
napoleon_use_rtype = False
python_use_unqualified_type_names = True
fracm_api_packages = [
    "fracm.admin",
    "fracm.appstate",
    "fracm.brands",
    "fracm.authz",
    "fracm.clients",
    "fracm.config",
    "fracm.db",
    "fracm.discovery",
    "fracm.fhir",
    "fracm.guard",
    "fracm.guard.testing",
    "fracm.introspection",
    "fracm.jose",
    "fracm.keys",
    "fracm.registration",
    "fracm.resource_servers",
    "fracm.revocation",
    "fracm.scopes",
    "fracm.server",
    "fracm.storage",
    "fracm.token_endpoint",
    "fracm.tokens",
    "fracm.ui",
    "fracm.web",
]

# The autosummary template renders each package from this index (docs/_ext/fracm_apicheck.py):
# every __all__ name once, re-exports as links to the entry that documents them.
from fracm_apicheck import api_index  # noqa: E402 - needs docs/_ext on sys.path

fracm_api_packages.append("fracm.errors")
autosummary_context = {"fracm_api": api_index(fracm_api_packages).entries}

intersphinx_mapping = {
    "python": ("https://docs.python.org/3", None),
    "pydantic": ("https://docs.pydantic.dev/latest", None),
    "sqlalchemy": ("https://docs.sqlalchemy.org/en/20", None),
}
intersphinx_timeout = 30

# --------------------------------------------------------------------------- doctest
doctest_global_setup = ""
doctest_test_doctest_blocks = ""

# --------------------------------------------------------------------------- copy button
copybutton_prompt_text = r">>> |\.\.\. |\$ "
copybutton_prompt_is_regexp = True
copybutton_only_copy_prompt_lines = True  # never copies doctest output (FR-019)
copybutton_exclude = ".linenos, .gp, .go"

# --------------------------------------------------------------------------- HTML
html_theme = "pydata_sphinx_theme"
html_title = "fracm"
html_baseurl = BASE_URL
html_static_path = ["_static"]
html_css_files = ["fracm.css"]
html_js_files = [("fracm-a11y.js", {"defer": "defer"})]
html_logo = "_static/logo.svg"
html_favicon = "_static/logo.svg"
html_last_updated_fmt = "%Y-%m-%d"
html_show_sourcelink = False
html_context: dict[str, object] = {
    "github_user": "nazrulworld",
    "github_repo": "fhir-resource-access-control-manager",
    "github_version": "main",
    "doc_path": "docs",
    "default_mode": "auto",
}
html_theme_options = {
    "logo": {"text": "fracm"},
    "navbar_align": "left",
    "navbar_end": ["version-switcher", "theme-switcher", "navbar-icon-links"],
    "switcher": {"json_url": VERSIONS_URL, "version_match": VERSION_LABEL},
    "show_version_warning_banner": True,
    "use_edit_page_button": True,
    "navigation_with_keys": True,
    "show_prev_next": True,
    "secondary_sidebar_items": ["page-toc", "edit-this-page"],
    "footer_start": ["copyright"],
    "footer_end": ["last-updated"],
    "icon_links": [
        {"name": "GitHub", "url": REPOSITORY, "icon": "fa-brands fa-github"},
        {
            "name": "PyPI",
            "url": "https://pypi.org/project/fhir-resource-access-control-manager/",
            "icon": "fa-brands fa-python",
        },
    ],
    "header_links_before_dropdown": 6,
}

# --------------------------------------------------------------------------- sitemap and 404
sitemap_url_scheme = "{link}"
sitemap_excludes = ["search.html", "genindex.html", "404.html", "py-modindex.html"]
notfound_urls_prefix = f"/fhir-resource-access-control-manager/{VERSION_LABEL}/"
_HOME = notfound_urls_prefix
notfound_context = {
    "title": "Page not found",
    "body": (
        "<h1>Page not found</h1>"
        "<p>This page does not exist in this version of the documentation. It may have moved, "
        "or it may exist only in another version: use the version switcher above.</p>"
        f'<p><a href="{_HOME}index.html">Go to the home page</a> or '
        f'<a href="{_HOME}search.html">search</a>.</p>'
    ),
}

# Development versions must not compete with released ones in search engines.
if VERSION_LABEL == "dev":
    html_context["fracm_noindex"] = True
