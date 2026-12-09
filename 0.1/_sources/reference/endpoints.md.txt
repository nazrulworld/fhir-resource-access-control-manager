---
myst:
  html_meta:
    description: "Every HTTP endpoint a fully featured fracm server exposes, with its purpose and how callers authenticate."
---
# HTTP endpoints

This table is generated from the demo server `examples/smart_server.py`, which enables every
feature. Your paths depend on the URLs in your settings and the prefixes you mount routers
under; the demo mounts the admin API under `/admin` and App State at `/appstate`.

Not shown: `POST /launches` (EHR launch API), mounted only when you pass
`launch_api_authorizer` to {py:func}`fracm.server.smart_server`; the user-access Brand Bundles
(`GET`/`HEAD`/`OPTIONS {brands.base_url}/{id}.json`, public) and their admin routes
(`/brand-bundles`, `/brand-links`), mounted when `brands.enabled` ({doc}`../guides/brands`);
and the FHIR server itself, which is yours, protected by the {doc}`guard <../guides/guard>`.

```{fracm-endpoints} examples.smart_server:app
```

Every token-endpoint, introspection and revocation response carries
`Cache-Control: no-store`. Errors from the OAuth endpoints follow RFC 6749 §5.2; the admin API
answers with problem details. See {doc}`errors <errors>`.
