---
myst:
  html_meta:
    description: "Install fracm from PyPI, prepare PostgreSQL and run the database migrations."
---
# Installation

## Requirements

- **Python** 3.11, 3.12, 3.13 or 3.14.
- **PostgreSQL** 14 or later for the authorization server's records (clients, codes, tokens,
  keys, consents). The guard and the scope library need no database.

## Install the package

```console
$ pip install fhir-resource-access-control-manager
```

or with [uv](https://docs.astral.sh/uv/):

```console
$ uv add fhir-resource-access-control-manager
```

The distribution is `fhir-resource-access-control-manager`; the import package is `fracm`:

```{doctest}
>>> import fracm
>>> fracm.__version__  # doctest: +ELLIPSIS
'...'
```

fracm brings its runtime dependencies with it: FastAPI, Pydantic v2, async SQLAlchemy 2 with
asyncpg, Alembic, joserfc (on `cryptography`), httpx, Jinja2 and Babel.

## Prepare the database

Create a database, point `FRACM_DATABASE_URL` at it, and apply the migrations that ship inside
the package:

```console
$ docker run -d --name fracm-pg -e POSTGRES_PASSWORD=fracm -p 5432:5432 postgres:17
$ export FRACM_DATABASE_URL=postgresql+asyncpg://postgres:fracm@localhost:5432/postgres
$ python -m fracm.db upgrade
fracm.db upgrade: ok
```

Run `python -m fracm.db upgrade` again after every fracm upgrade. `python -m fracm.db check`
exits non-zero if the schema does not match the installed version. See
{doc}`../reference/cli`.

## FHIR versions

Scope parsing, the guard and App State know the resource types of the FHIR release an endpoint
serves. Set {py:attr}`fracm.config.FhirEndpointSettings.fhir_version` to R4 (the default) or R5.

## Examples

Each [GitHub release](https://github.com/nazrulworld/fhir-resource-access-control-manager/releases)
has a `fracm-examples-X.Y.Z.zip` with the runnable examples, pinned to that release with every
dependency locked. Unpack it, run `uv sync --locked` in the folder, and follow its README.

## Next steps

- {doc}`concepts`: the SMART pieces fracm implements and where each lives.
- {doc}`quickstart`: run a server and get your first access token.
