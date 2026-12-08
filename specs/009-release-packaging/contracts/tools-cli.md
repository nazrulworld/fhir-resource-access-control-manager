# Contract: release tools (command line)

Both tools live in `tools/`, are type-checked and covered by the test suite (100% gate), and
print problems to stderr. Exit codes: 0 success, 1 a check failed, 2 invalid arguments.

## `tools/examples_bundle.py`

```text
python tools/examples_bundle.py build --version X.Y.Z [--examples examples] [--out dist-examples]
python tools/examples_bundle.py check --wheel dist/<wheel> [--examples examples]
```

`build`:

1. Validates `X.Y.Z` (final release, no pre/dev/local part).
2. Scans `examples/*.py` imports; fails on an unknown third-party module or an import of
   `examples.` / a sibling example.
3. Writes `<out>/fracm-examples-X.Y.Z/` with the examples, `pyproject.toml`, `README.md`.
4. Runs `uv lock` there (PyPI only) and checks the lock pins
   `fhir-resource-access-control-manager` to `X.Y.Z`.
5. Writes `<out>/fracm-examples-X.Y.Z.zip` (deterministic: sorted entries, fixed timestamps)
   and prints its path.

`check`: steps 2–4 against the local wheel (version from its file name, `UV_FIND_LINKS` set to
the wheel's folder), then `uv sync --locked` in the folder, imports every third-party module
the examples use, and smoke-runs the brands example (start, fetch its bundle, stop). Writes
nothing outside a temporary folder.

The bundle README reuses each example's `Run it::` docstring block (with `examples.<name>`
rewritten to `<name>`), so required services such as PostgreSQL are named.

Python API (for tests): `discover_imports(paths) -> set[str]`,
`distributions_for(modules) -> list[str]`, `render_pyproject(version, dists) -> str`,
`render_readme(version, examples) -> str`, `write_zip(folder, target) -> Path`.

## `tools/release_notes.py`

```text
python tools/release_notes.py X.Y.Z [--changelog CHANGELOG.md] [--check]
python tools/release_notes.py X.Y.Z --assets dist/* dist-examples/*.zip > notes.md
```

- `--check`: exit 1 with "CHANGELOG.md has no section for X.Y.Z" when `## [X.Y.Z]` is absent.
- Otherwise prints the section body, a link to the PyPI page, and, with `--assets`, a
  "Files" table of names and SHA-256 checksums; `--sums FILE` also writes `SHA256SUMS`.

## `tools/release_checks.py`

```text
python tools/release_checks.py tag-version vX.Y.Z            # prints X.Y.Z; exit 2 if not a final release tag
python tools/release_checks.py pypi-absent X.Y.Z             # exit 1 if the version is on PyPI
python tools/release_checks.py pypi-present X.Y.Z            # exit 1 if the version is not on PyPI
python tools/release_checks.py dist-version dist X.Y.Z       # exactly one sdist and one wheel of X.Y.Z
python tools/release_checks.py wait-index <simple-index-url> X.Y.Z [--timeout 600] [--interval 20]
python tools/release_checks.py download-dist X.Y.Z dist      # published files, SHA-256 checked (re-runs)
```

The release workflow calls these instead of inline shell, so each check is unit-tested.
