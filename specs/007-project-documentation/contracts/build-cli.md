# Contract: Build Commands

All commands run from the repository root. `docs` is a `[dependency-groups]` entry in
`pyproject.toml`; the version shown in the docs comes from `fracm._version` (hatch-vcs).

| Command | Purpose | Fails when |
|---|---|---|
| `make -C docs html` (→ `uv run --group docs python -m sphinx -W -n --keep-going -b html docs docs/_build/html`) | Build the site | any Sphinx warning: unresolved reference, missing page in a toctree, missing `__all__` entry, empty public docstring, missing page description, guide skeleton violation, bare `python` fence, missing example region |
| `make -C docs doctest` | Run DB-free snippets | any doctest failure |
| `make -C docs live` (→ `sphinx-autobuild`) | Local preview with reload at `http://127.0.0.1:8000` (FR-005) | — |
| `make -C docs linkcheck` | External links | reported, CI step is `continue-on-error` |
| `uv run pytest -m docs --no-cov` | axe (WCAG 2.1 AA) on 3 pages, 20 search queries, README ≤ 150 lines and its links | any violation / missing result |
| `uv run pytest tests/unit/docs` | Unit tests for `docs/_ext` and `tools/docs_publish.py` | normal pytest; part of 100% coverage gate |
| `uv run python tools/docs_publish.py …` | See publishing-layout.md | see exit codes there |

Environment variables:

| Variable | Default | Use |
|---|---|---|
| `DOCS_VERSION_LABEL` | `dev` | `switcher.version_match` |
| `DOCS_VERSIONS_URL` | `_static/versions.json` (local placeholder) | Switcher JSON URL; CI sets the absolute `/versions.json` |
| `DOCS_BASE_URL` | the public base + label | `html_baseurl` for sitemap and canonical links |
