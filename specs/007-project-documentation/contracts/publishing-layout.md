# Contract: Publishing Layout

## Public URLs

Base: `https://nazrulworld.github.io/fhir-resource-access-control-manager/`

| URL | Serves |
|---|---|
| `/` | Redirect to `/stable/` (or `/dev/` while no release line exists). |
| `/stable/<page>` | Redirect page to `/<newest MAJOR.MINOR>/<page>` (one per page of that line; `<link rel="canonical">` set). |
| `/dev/<page>` | Docs built from `main`. |
| `/<MAJOR.MINOR>/<page>` | Docs built from the newest patch tag of that line. |
| `/versions.json` | Switcher manifest (below). |

## `gh-pages` branch layout

```text
/
├── .nojekyll
├── index.html            # root redirect
├── versions.json
├── stable/               # generated redirect pages
├── dev/                  # full site + _build_info.json
├── 0.4/                  # full site + _build_info.json
└── 0.3/
```

`_build_info.json`: `{"label": "0.4", "release": "0.4.2", "ref": "v0.4.2", "sha": "<40 hex>"}`.

## `versions.json` schema (pydata-sphinx-theme switcher)

```json
[
  {"name": "0.4 (stable)", "version": "0.4", "url": "https://…/0.4/", "preferred": true},
  {"name": "dev", "version": "dev", "url": "https://…/dev/"},
  {"name": "0.3", "version": "0.3", "url": "https://…/0.3/"}
]
```

- Exactly one entry has `"preferred": true` (the stable line); none while only `dev` exists.
- Each site is built with `switcher.version_match` = its label, so the theme highlights it and
  shows the outdated/unreleased banner when it is not preferred.

## `tools/docs_publish.py` interface

```text
python tools/docs_publish.py --site <gh-pages checkout> --html <built html dir>
                             --label <dev|MAJOR.MINOR> --release <version> --ref <ref> --sha <sha>
                             --base-url <public base url>
```

Behaviour:
1. Validate `--label` (`dev` or `^\d+\.\d+$`); exit 2 otherwise.
2. If the target folder has `_build_info.json` with a higher `release` for the same line, exit 0
   without changes (never downgrade).
3. Replace the folder atomically (write to temp folder, then rename).
4. Regenerate `versions.json`, `stable/` redirects, root `index.html`, `.nojekyll`. (No
   `robots.txt`: crawlers read it only at the host root; `dev` pages carry
   `<meta name="robots" content="noindex">` instead.)
5. Never touch folders other than the target, `stable/` and root files.

Exit codes: 0 updated or skipped, 2 invalid input, 1 unexpected error.

## CI triggers (`.github/workflows/docs.yml`)

| Event | Action |
|---|---|
| `pull_request` | (in `ci.yml`) build html + doctest with `-W -n --keep-going`; run `pytest -m docs`. No publish. |
| `push` to `main` | Build, publish `dev`. |
| `push` tag `v[0-9]+.[0-9]+.[0-9]+` | Build, publish `MAJOR.MINOR`, update `stable`. |
| Tags with pre-release suffix | Ignored. |
| `schedule` weekly + `workflow_dispatch` | `linkcheck` (external links); report only. |

- Publish jobs share `concurrency: docs-publish` (no cancel) so `gh-pages` writes are serialised.
- Permissions: `contents: write` in the publish job only; nothing else.
- GitHub Pages source: branch `gh-pages`, folder `/` (one-time repository setting).
