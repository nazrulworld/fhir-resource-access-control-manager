---
myst:
  html_meta:
    description: "Which fracm features are experimental, what that promises, and how they are marked in the API and documentation."
---
# Experimental features

SMART App Launch 2.2.0 marks some features as experimental: the specification may still change
them. fracm marks the same features experimental, as its constitution requires, so you can tell
them apart from the stable API.

## What experimental means

- The feature is implemented and tested to the same standard as everything else, including its
  conformance statements.
- Its API, settings and storage may change in a **minor** release, not only a major one. Such
  changes are listed in the {doc}`changelog <../project/changelog>`.
- Every page and API entry that describes it shows this notice:

```{experimental}
```

## Experimental in fracm

| Feature | Specification page | fracm |
|---|---|---|
| Persisting App State | {spec}`app-state.html` | {doc}`../guides/app-state`, {py:mod}`fracm.appstate`, {py:class}`~fracm.config.AppStateSettings` |
| Associated endpoints in discovery | {spec}`conformance.html` | {py:class}`~fracm.config.AssociatedEndpoint` |

Experimental SMART features fracm does not implement yet are listed in
{doc}`specifications`.
