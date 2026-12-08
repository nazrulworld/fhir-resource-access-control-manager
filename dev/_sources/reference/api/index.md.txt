---
myst:
  html_meta:
    description: "Generated reference for every public fracm package: each name exported in __all__ with its signature, types and docstring."
---
# Python API

One page per public package. A page lists exactly the names in the package's `__all__`; anything
else, and every module or name starting with an underscore, is internal and may change without
notice.

```{experimental}
`fracm.appstate` implements the experimental *Persisting App State* part of SMART App Launch.
```

<!-- autosummary only scans reStructuredText, hence eval-rst. -->
```{eval-rst}
.. autosummary::
   :toctree: _autosummary

   fracm.scopes
   fracm.config
   fracm.server
   fracm.discovery
   fracm.clients
   fracm.storage
   fracm.admin
   fracm.registration
   fracm.authz
   fracm.tokens
   fracm.token_endpoint
   fracm.keys
   fracm.jose
   fracm.introspection
   fracm.revocation
   fracm.resource_servers
   fracm.guard
   fracm.guard.testing
   fracm.appstate
   fracm.brands
   fracm.db
   fracm.fhir
   fracm.ui
   fracm.web
   fracm.errors
```
