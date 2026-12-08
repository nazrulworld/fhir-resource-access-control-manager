# Quickstart: validating Release Packaging (009)

## Scenario 1: CI checks the bundle on every push (no publishing)

```bash
uv build
uv run python tools/examples_bundle.py check --wheel dist/*.whl
```

Expected: exit 0. Remove a dependency from the tool's table (or add `import requests` to an
example) and run again: exit 1 naming the module.

## Scenario 2: build a bundle for an existing release locally

```bash
uv run python tools/examples_bundle.py build --version 0.3.0 --out /tmp/bundle
unzip -l /tmp/bundle/fracm-examples-0.3.0.zip
```

Expected (once 0.3.0 is on PyPI): the zip lists the examples, `pyproject.toml`, `uv.lock` and
`README.md` under `fracm-examples-0.3.0/`; `pyproject.toml` pins
`fhir-resource-access-control-manager==0.3.0`; no `__pycache__`.

## Scenario 3: a developer runs a downloaded bundle

```bash
cd /tmp && unzip fracm-examples-0.3.0.zip && cd fracm-examples-0.3.0
uv sync --locked
uv run python -c "import fracm; print(fracm.__version__)"   # 0.3.0
uv run uvicorn brands_server:app --port 8000 &
curl -s localhost:8000/brands/good-health.json | head -c 80
```

Expected: `uv sync --locked` resolves nothing new; the bundle answers.

## Scenario 4: release notes

```bash
uv run python tools/release_notes.py 9.9.9 --check   # exit 1: no section
uv run python tools/release_notes.py 0.3.0 --assets dist/* --sums /tmp/SHA256SUMS
```

## Scenario 5: a release rehearsal (maintainer, once the setup in contracts/release-workflow.md exists)

1. Rename `[Unreleased]` in `CHANGELOG.md` to `[0.3.0] - <date>`, merge to `main`.
2. `git tag v0.3.0 && git push origin v0.3.0`.
3. Watch `release.yml`: `verify` → `gates` → `build` → `testpypi` (smoke OK) → `pypi` waits.
4. Approve the `pypi` deployment. Expected: 0.3.0 on PyPI; `examples` and `examples-verify`
   (four Python versions) pass; then a GitHub release `v0.3.0`
   with sdist, wheel, `fracm-examples-0.3.0.zip`, `SHA256SUMS` and the changelog notes.
5. Negative checks: pushing `v0.3` starts nothing; re-pushing `v0.3.0` stops in `verify`
   ("already on PyPI"); rejecting the approval leaves PyPI and GitHub releases untouched.
6. Re-run: `workflow_dispatch` with `tag=v0.3.0` replaces the assets (one copy each) and does not
   upload to PyPI.

## Scenario 6: the version comes from the tag (T012)

In a throwaway clone (never push from it):

```bash
git clone . /tmp/vclone && cd /tmp/vclone
git tag v9.9.9 && uv build
python tools/release_checks.py dist-version dist 9.9.9        # exit 0
git commit --allow-empty -m extra && rm -rf dist && uv build
python tools/release_checks.py dist-version dist 9.9.9        # exit 1: 9.9.10.devN+g<sha> files
```

Checked on 2026-12-08: the tagged build gives exactly `9.9.9` files; one extra commit gives
`9.9.10.dev1+g<sha>` and the check fails. `uv build` also writes `dist/.gitignore`, which the
check ignores.
