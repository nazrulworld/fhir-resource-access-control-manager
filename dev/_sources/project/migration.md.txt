---
myst:
  html_meta:
    description: "Upgrade notes for fracm: what to change in your code and database when moving between release lines."
---
# Upgrading

fracm follows [Semantic Versioning](https://semver.org/). Until 1.0.0 the project is
pre-alpha: a **minor** release (0.x → 0.y) may change the public API, and experimental features
may change in any minor release. Every change is listed in the {doc}`changelog`.

## Every upgrade

1. Read the changelog entries between your version and the new one.
2. Upgrade the package, then apply the migrations that ship with it:

   ```console
   $ pip install --upgrade fhir-resource-access-control-manager
   $ python -m fracm.db upgrade
   $ python -m fracm.db check
   ```

3. Run your test suite, including the guard's conformance kit if you use the guard.

Each release line has its own documentation; use the version switcher at the top of every page
to read the documentation of the version you run.

## Notes per release line

No release line has been published yet. Upgrade notes will appear here, newest first, from the
first release onward.
