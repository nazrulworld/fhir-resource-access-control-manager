# Quickstart: Validating the Documentation Site

How to prove the feature works end to end. Commands and failure rules are defined in
[contracts/build-cli.md](contracts/build-cli.md); layout in
[contracts/publishing-layout.md](contracts/publishing-layout.md).

## Prerequisites

- `uv`, Python 3.11+, Docker (only for the example tests), Playwright Chromium
  (`uv run playwright install chromium`).
- One-time repository setting: Settings → Pages → Source = branch `gh-pages`, folder `/`.

## 1. Local build is clean (FR-004, FR-005)

```console
$ uv sync --all-groups
$ make -C docs html doctest
```

Expected: both succeed with zero warnings. Open `docs/_build/html/index.html`: home page shows
lead, install command, status and feature cards (US1-1).

## 2. Gates catch regressions (US5-1)

On a scratch branch, one at a time, and confirm `make -C docs html` (or `doctest`) fails with a
message naming the problem:
1. Change a cross-reference target to a non-existent page.
2. Break a `{doctest}` expected output.
3. Remove the docstring of a public function exported in `__all__`.
4. Add a name to a public `__all__` (reference entry must appear automatically; build passes).
5. Delete the `## Security considerations` heading from a guide.
6. Rename a `# docs: start` marker in an example file.

## 3. Examples are executed (FR-012(b), FR-014)

```console
$ uv run pytest tests/http tests/e2e -k example
```

Expected: every `examples/*.py` used by the docs is exercised against PostgreSQL.

## 4. Reader checks (FR-015–FR-019, SC-006, SC-008, SC-007)

```console
$ uv run pytest -m docs --no-cov
```

Expected: 0 axe violations on home, `guides/guard`, `reference/api/fracm.scopes`; all 20 search
queries find their page in the top 10; README ≤ 150 lines and links resolve.

Manual spot checks: toggle dark mode; narrow the window to 375 px (no horizontal scroll);
copy a doctest block (no `>>>` in clipboard); "Edit this page" opens the GitHub source; App
State guide shows the experimental notice.

## 5. Reference completeness (SC-002)

Build log line from `fracm_apicheck`: `api coverage: N/N public names documented`. Pick 10 names
from `__all__` lists, search them, confirm signature, types and docstring.

## 6. Publishing (FR-003, FR-020, SC-005)

Locally, against a scratch directory standing in for `gh-pages`:

```console
$ mkdir -p /tmp/site
$ uv run python tools/docs_publish.py --site /tmp/site --html docs/_build/html --label dev --release 0.5.0.dev1 --ref main --sha $(git rev-parse HEAD) --base-url https://example.test/
$ uv run python tools/docs_publish.py --site /tmp/site --html docs/_build/html --label 0.4 --release 0.4.2 --ref v0.4.2 --sha $(git rev-parse HEAD) --base-url https://example.test/
$ uv run python tools/docs_publish.py --site /tmp/site --html docs/_build/html --label 0.4 --release 0.4.1 --ref v0.4.1 --sha $(git rev-parse HEAD) --base-url https://example.test/
```

Expected: `versions.json` lists `0.4 (stable)` (preferred) then `dev`; `stable/index.html`
redirects to `0.4/`; the third command leaves `0.4/` at `0.4.2` (no downgrade).

In GitHub: merge to `main` → `/dev/` updated within 15 minutes; push tag `vX.Y.Z` → `/X.Y/`
published and `/stable/` follows; the switcher on `/dev/` moves to the same page in `X.Y`, and
the dev pages show the unreleased banner.

## 7. PyPI link (FR-013)

`uv build` then inspect `PKG-INFO`: `Project-URL: Documentation, https://…/stable/`.

## Results (2026-12-04, branch `007-project-documentation`)

| Section | Result |
|---|---|
| 1. Local build | `make -C docs html` (clean): 0 warnings, about 11 s; `doctest`: 72 tests, 0 failures |
| 2. Gates catch regressions | broken reference, failing doctest, missing public docstring, guide without a required section, renamed example marker and a bare `python` block each fail the build with a message naming the problem; adding a name to `__all__` gets its reference entry automatically |
| 3. Examples executed | `tests/e2e/test_quickstart_example.py`, `test_backend_services_example.py`, `test_smart_example.py`, `tests/http/test_example_app.py` pass against PostgreSQL |
| 4. Reader checks | `pytest -m docs`: 16 passed: axe WCAG 2.1 AA on home, guide and API page in light and dark at 375 and 1280 px (0 violations, no horizontal scroll), copy button copies no prompts or output, edit and previous/next links, experimental notice, 20/20 search queries in the top 10, README 98 lines with resolving links |
| 5. Reference completeness | build log `api coverage: 354/354 public names documented` |
| 6. Publishing | `tests/unit/docs/test_docs_publish.py` (manifest, stable redirects, no downgrade) and `tests/docs/test_versions.py` (switcher lists `9.9 (stable)` and `dev`, keeps the page, falls back to the version home, banner on `dev` only, `/stable/` redirects) pass. Live GitHub Pages publishing happens after merge. |
| 7. PyPI link | wheel `METADATA` has `Project-URL: Documentation, …/stable/` |

Full gates: ruff, ruff format, mypy, pyright, traceability check, and `pytest` with 5761 passed at
100% coverage (including `docs/_ext` and `tools/docs_publish.py`).

Deviations from tasks.md, from `/speckit-analyze`: copy buttons keep the default
`copybutton_only_copy_prompt_lines = True` (F1). Coverage measures `docs/_ext` and `tools/` as
source directories; the hand-run generators are omitted (D1). There is no `robots.txt`, and
`dev` pages are `noindex` (F2). CI regenerates the traceability matrices and fails on a diff
(U1). The constitution goes to 1.1.0, a MINOR bump (C1). The outdated-version banner uses the
theme's wording, "unstable development version" or "old version" (T069). `tools/` became a
package (`tools/__init__.py`) so tests can import the publish script.
