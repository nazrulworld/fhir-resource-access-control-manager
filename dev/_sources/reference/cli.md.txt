---
myst:
  html_meta:
    description: "Command-line tools that ship with fracm: database migrations and translation catalogues."
---
# Command-line tools

## Database migrations: `python -m fracm.db`

fracm ships its Alembic migrations inside the package.

```console
$ python -m fracm.db upgrade            # to the latest revision (head)
$ python -m fracm.db upgrade 0005       # to a given revision
$ python -m fracm.db downgrade 0004     # back to a revision ("base" by default)
$ python -m fracm.db check              # exit 1 if the schema differs from the models
```

The database URL comes from `--url` or the `FRACM_DATABASE_URL` environment variable, for
example `postgresql+asyncpg://user:password@db/app`. The same operations are available in
Python as {py:func}`fracm.db.upgrade`, {py:func}`fracm.db.downgrade` and {py:func}`fracm.db.check`.

## Translations: `tools/i18n.py`

The repository script regenerates the gettext catalogues of the default UI under
`src/fracm/ui/locales`: it extracts messages, updates every locale and fills the `x_test`
pseudo-locale that makes untranslated text easy to spot. Run it from a checkout:

```console
$ python tools/i18n.py
```

See {doc}`customising the UI <../guides/ui>` for adding a locale.
