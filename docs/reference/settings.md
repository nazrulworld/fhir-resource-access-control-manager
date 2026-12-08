---
myst:
  html_meta:
    description: "Every fracm settings object and field, with its type, bounds, default and meaning."
---
# Settings

Settings are frozen Pydantic models from {py:mod}`fracm.config`. They are validated when built;
an invalid combination raises {py:class}`~fracm.config.ConfigurationError` listing every problem
at once. Durations are seconds unless the type says `timedelta`. See the
{doc}`configuration guide <../guides/configuration>` for how the objects fit together.

## Authorization server

### AuthorizationServerSettings

```{fracm-settings} fracm.config.AuthorizationServerSettings
```

### FhirEndpointSettings

```{fracm-settings} fracm.config.FhirEndpointSettings
```

### AssociatedEndpoint

```{fracm-settings} fracm.config.AssociatedEndpoint
```

### TokenSettings

```{fracm-settings} fracm.config.TokenSettings
```

### SessionSettings

```{fracm-settings} fracm.config.SessionSettings
```

### KeySettings

```{fracm-settings} fracm.config.KeySettings
```

### UiSettings

```{fracm-settings} fracm.config.UiSettings
```

### JwksFetchSettings

```{fracm-settings} fracm.config.JwksFetchSettings
```

## Dynamic registration

### RegistrationSettings

```{fracm-settings} fracm.config.RegistrationSettings
```

### PolicyProfile

```{fracm-settings} fracm.config.PolicyProfile
```

### TrustedIssuer

```{fracm-settings} fracm.config.TrustedIssuer
```

## Resource-server guard

### GuardSettings

```{fracm-settings} fracm.config.GuardSettings
```

### GuardEndpoint

```{fracm-settings} fracm.config.GuardEndpoint
```

## App State (experimental)

```{experimental}
```

### AppStateSettings

```{fracm-settings} fracm.config.AppStateSettings
```

## User-access brands

### BrandSettings

```{fracm-settings} fracm.config.BrandSettings
```

### BrandSeed

```{fracm-settings} fracm.config.BrandSeed
```
