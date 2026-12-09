---
myst:
  html_meta:
    description: "Brand, translate or replace fracm's default sign-in, patient picker and consent pages, which are accessible and need no JavaScript."
---
# Customising the default UI

## Purpose

`/authorize` shows a sign-in page, a patient picker and a consent page. fracm ships accessible
defaults you can theme, translate or replace page by page.

## Prerequisites

An authorization server built with {py:func}`fracm.server.smart_server`.

## Example

Theme the pages with CSS custom properties; only `--fracm-*` keys are accepted:

```{doctest}
>>> from fracm.config import UiSettings
>>> ui = UiSettings(
...     product_name="Acme EHR",
...     logo_url="https://ehr.example.org/logo.svg",
...     theme={"--fracm-color-primary": "#0b5d4b"},
...     locales=("en", "da"),
... )
>>> ui.locales
('en', 'da')
>>> UiSettings(theme={"color": "red"})
Traceback (most recent call last):
  ...
pydantic_core._pydantic_core.ValidationError: 1 validation error for UiSettings
```

Pass it as `ui=` in {py:class}`~fracm.config.AuthorizationServerSettings`, as the demo does
with `UiSettings(product_name="fracm demo", ...)` in {doc}`configuration`.

## Configuration

{py:class}`~fracm.config.UiSettings`:

- `product_name`, `logo_url`: branding.
- `theme`: `--fracm-*` CSS variables; values may not contain `;{}<>`.
- `extra_stylesheet`: a stylesheet loaded after the built-in one.
- `template_dirs`: directories searched before the built-in Jinja2 templates. Copy any page or
  the base layout into one and change it.
- `locales`, `default_locale`: translations are gettext catalogues under `fracm/ui/locales`.
  The user's language comes from `ui_locales`, then `Accept-Language`.
  `python tools/i18n.py` regenerates the catalogues, and the `x_test` pseudo-locale shows any
  untranslated text.

Scope descriptions on the consent page come from {py:func}`fracm.ui.describe_scopes`.

## Security considerations

- Every page sends a strict Content Security Policy and other security headers
  ({py:func}`fracm.ui.security_headers`), uses no JavaScript, and protects every form with a
  CSRF token tied to the authorization request.
- Overridden templates keep autoescaping; do not mark user-supplied values safe.
- `allow_insecure_dev_authenticator` must stay off in production.

## Specification references

- {spec}`app-launch.html#obtain-authorization-code`
- WCAG 2.1 AA: the default pages are audited with axe-core in CI.

## Next steps

- {doc}`authorization-server`: the hooks behind each page.
