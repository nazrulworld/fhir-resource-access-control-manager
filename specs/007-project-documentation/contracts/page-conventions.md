# Contract: Page Conventions

Rules every source page follows. Items marked **(checked)** are enforced by the build.

## Format

- Pages are MyST Markdown (`.md`). reStructuredText only inside `{eval-rst}` when unavoidable.
- One H1 per page **(checked by Sphinx)**.

## Front matter

```yaml
---
myst:
  html_meta:
    description: "One sentence, ≤ 160 characters."   # required (checked)
fracm_status: experimental                          # optional; default stable
---
```

## Experimental notice (FR-008)

- A page with `fracm_status: experimental` gets the notice rendered automatically under its H1
  **(checked: the directive cannot be omitted)**.
- Experimental content inside a stable page uses:

  ````md
  ```{experimental}
  App State is experimental in SMART App Launch v2.2.0; its API may change in minor releases.
  ```
  ````

- Wording and styling come from one template in `fracm_notices.py`; pages never hand-write it.

## Specification references

- `` {spec}`app-launch.html#step-1-register` `` links to the SMART IG v2.2.0;
  `` {rfc}`7636#section-4.2` `` links to the RFC. Guides need ≥ 1 **(checked)**.

## Code examples (FR-012, FR-019)

| Kind | Syntax | Verified by |
|---|---|---|
| DB-free snippet | ```` ```{doctest} ```` with `>>>` prompts | `sphinx-build -b doctest` |
| Server example | ```` ```{literalinclude} ../../examples/<file>.py ```` with `:start-after: # docs: start <name>` / `:end-before: # docs: end <name>` | Tests executing the example file (PostgreSQL) |
| Shell commands | ```` ```console ```` with `$ ` prompts | Manual / quickstart validation |
| Illustrative fragment | ```` ```{code-block} python ```` with `:class: fragment` and `:caption:` giving the reason | Listed in build log **(checked: no bare `python` fences allowed)** |

- Copy buttons strip `>>> `, `... ` and `$ ` prompts and output lines.
- Secrets in examples are placeholders (`change-me`, `$(openssl rand -base64 32)`); never real
  keys.

## Guide skeleton (FR-007) **(checked)**

```md
# <Task-oriented title>
## Purpose
## Prerequisites
## Example
## Configuration
## Security considerations
## Specification references
## Next steps            (optional)
```

## Linking

- Internal links use MyST cross-references (`{doc}`, `{ref}`, `` {py:class}`fracm.guard.GuardMiddleware` ``); every reference must resolve **(checked: `-n -W`)**.
- Extension points mentioned in prose link to their reference entry.
