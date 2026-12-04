---
myst:
  html_meta:
    description: "How to contribute to fracm: development setup, quality gates, the Spec Kit workflow and writing documentation."
---
# Contributing

Contributions are welcome, from typo fixes to new features. For anything larger than a small
fix, please open an issue first so the change can be specified together.

## Development setup

```console
$ git clone https://github.com/nazrulworld/fhir-resource-access-control-manager.git
$ cd fhir-resource-access-control-manager
$ uv sync --all-groups
```

Docker is needed for the PostgreSQL tests (testcontainers starts a database for you).

## Quality gates

A pull request is merged only when every check passes. Run them locally with:

```console
$ uv run ruff check . && uv run ruff format --check .
$ uv run mypy && uv run pyright
$ uv run pytest                                  # 100% line and branch coverage
$ uv run python tools/traceability.py --check
$ make -C docs html doctest                      # documentation, warnings are errors
$ uv run pytest -m docs --no-cov                 # accessibility and search on the built site
```

- Everything is fully typed (`mypy --strict`, pyright strict).
- Every public object has a Google-style docstring; the documentation build fails without one.
- Every SHALL of the specifications a feature implements has a statement in
  `tests/conformance/*.toml` and at least one test marked `@pytest.mark.smart("<id>")`.
- Security-relevant validation has a negative test for each rejection path.
- User-visible changes get a `CHANGELOG.md` entry.

## How features are made

fracm uses [Spec Kit](https://github.com/github/spec-kit): every feature has a specification,
a plan and a task list under `specs/`, written before the code. The project's principles are in
`.specify/memory/constitution.md`; every plan is checked against them.

## Writing documentation

The site lives in `docs/` and is built with Sphinx and MyST Markdown. Preview it with live
reload:

```console
$ make -C docs live      # http://127.0.0.1:8000
```

Conventions, enforced by the build:

- Every page starts with front matter holding a description of at most 160 characters:

  ```yaml
  ---
  myst:
    html_meta:
      description: "One sentence."
  ---
  ```

  Add `fracm_status: experimental` to pages about experimental features; the standard notice is
  added for you. Inside other pages, use the `{experimental}` directive.
- Guides use the sections *Purpose*, *Prerequisites*, *Example*, *Configuration*, *Security
  considerations* and *Specification references*, in that order (optional: *Troubleshooting*,
  *Next steps*).
- Python examples must run:
  - Snippets that need no database go in `{doctest}` blocks.
  - Anything needing PostgreSQL, keys or a running server goes in a file under `examples/`,
    between `# docs: start <name>` and `# docs: end <name>` markers. A test under `tests/e2e/`
    executes the file, and the page shows the region with `{literalinclude}`.
  - A fragment that cannot run on its own is a `{code-block} python` with `:class: fragment`
    and a `:caption:` that says why.
- Link specifications with `` {spec}`app-launch.html#…` `` and `` {rfc}`7636#section-4.2` ``,
  and API objects with `` {py:class}`fracm.guard.Guard` ``.
- The API reference, the settings tables and the endpoint table are generated from the code:
  improve the docstrings, not the pages.

## Publishing

Merges to `main` publish `/dev/`; a tag `vMAJOR.MINOR.PATCH` publishes `/MAJOR.MINOR/` and
moves `/stable/` (`.github/workflows/docs.yml`). Two one-time repository settings are needed:

- **Settings → Pages**: source *Deploy from a branch*, branch `gh-pages`, folder `/`.
- **Settings → Branches**: make the `Documentation` check of the CI workflow required for
  `main`.

## Security issues

Please report vulnerabilities privately; see {doc}`../conformance/security`.
