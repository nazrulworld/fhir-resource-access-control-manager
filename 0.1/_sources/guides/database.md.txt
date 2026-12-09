---
myst:
  html_meta:
    description: "Set up fracm's PostgreSQL storage: engines, session providers, migrations and running several instances safely."
---
# Database

## Purpose

The authorization server keeps clients, codes, sessions, tokens, consents, keys and App State
records in PostgreSQL, through async SQLAlchemy 2 and asyncpg. {py:mod}`fracm.db` provides the
engine, the repositories and the migrations.

## Prerequisites

PostgreSQL 14 or later and a database URL such as
`postgresql+asyncpg://user:password@db/app`.

## Example

Create the engine and a session provider; no connection is opened until it is used:

```{doctest}
>>> from fracm.db import create_engine, session_provider
>>> engine = create_engine("postgresql+asyncpg://user:password@db.example.org/app", pool_size=5)
>>> engine.dialect.name
'postgresql'
>>> sessions = session_provider(engine)
```

The demo passes the same objects to the client service and the server:

```{literalinclude} ../../examples/minimal_server.py
:language: python
:start-after: "# docs: start services"
:end-before: "# docs: end services"
```

Apply the migrations that ship inside the package before starting the application, and after
every upgrade:

```console
$ export FRACM_DATABASE_URL=postgresql+asyncpg://user:password@db/app
$ python -m fracm.db upgrade
$ python -m fracm.db check
```

## Configuration

- `create_engine(url, pool_size=5, max_overflow=10, echo=False)`.
- {py:func}`fracm.db.upgrade`, {py:func}`fracm.db.downgrade` and {py:func}`fracm.db.check` do
  the same as the command line from Python; {py:data}`fracm.db.metadata` describes every table.
- Tests can use {py:class}`fracm.storage.InMemoryStore` with
  {py:class}`fracm.storage.InMemorySessionProvider` for the client registry.

## Security considerations

- Secrets, codes, refresh tokens and credentials are stored only as hashes; signing keys are
  encrypted ({doc}`keys`).
- Every single-use operation (codes, launches, refresh rotation, assertion `jti`s) is an atomic
  conditional update, so several instances can share one database safely.
- `python -m fracm.db check` fails if the schema drifted from the installed version; run it in
  your deployment pipeline.
- Restrict the database user to the fracm schema.

## Specification references

- {rfc}`6749#section-10.5` (single-use authorization codes), {rfc}`6819`.

## Next steps

- {doc}`deployment`: the production checklist.
