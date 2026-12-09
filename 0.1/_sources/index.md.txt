---
myst:
  html_meta:
    description: "fracm is a typed Python toolkit for building SMART App Launch v2.2.0 authorization servers and protecting FHIR servers."
---
# FHIR resource access control manager

{.fracm-lead}
A typed Python toolkit implementing [HL7 SMART App Launch](https://hl7.org/fhir/smart-app-launch/)
v2.2.0. Use it to build your own SMART-enabled FHIR **authorization server** and to protect your
FHIR **resource server**.

[![PyPI](https://img.shields.io/pypi/v/fhir-resource-access-control-manager.svg)](https://pypi.org/project/fhir-resource-access-control-manager/)
[![Python versions](https://img.shields.io/pypi/pyversions/fhir-resource-access-control-manager.svg)](https://pypi.org/project/fhir-resource-access-control-manager/)
[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](https://github.com/nazrulworld/fhir-resource-access-control-manager/blob/main/LICENSE)
[![CI](https://github.com/nazrulworld/fhir-resource-access-control-manager/actions/workflows/ci.yml/badge.svg)](https://github.com/nazrulworld/fhir-resource-access-control-manager/actions/workflows/ci.yml)

```{admonition} Status: pre-alpha
:class: warning

The API may change between minor releases until 1.0. Features the SMART specification itself
marks experimental, such as App State, are marked
{doc}`experimental <conformance/experimental>` here too.
```

```console
$ pip install fhir-resource-access-control-manager
```

```{doctest}
>>> from fracm.scopes import Interaction, ScopeContext, check_access, parse_scopes
>>> granted = parse_scopes("launch/patient openid fhirUser patient/Observation.rs")
>>> decision = check_access(
...     granted,
...     context=ScopeContext.PATIENT,
...     interaction=Interaction.SEARCH_TYPE,
...     resource_type="Observation",
... )
>>> decision.outcome
<AccessOutcome.ALLOW: 'allow'>
```

fracm is a **library, not a turnkey server**. It owns the protocol (discovery, launch,
tokens, scopes, keys); you plug in your users, patients, consent rules and storage through small
{doc}`extension points <reference/protocols>`, and mount its FastAPI routers in your own
application.

::::{grid} 1 2 2 3
:gutter: 3

:::{grid-item-card} Scopes
:link: guides/scopes
:link-type: doc

Parse SMART v1 and v2 scopes, including granular `?param` scopes, decide access and
negotiate what a client gets.
:::

:::{grid-item-card} Authorization server
:link: guides/authorization-server
:link-type: doc

Standalone and EHR launch, PKCE, OpenID Connect, consent and a default accessible UI in one
call.
:::

:::{grid-item-card} Tokens and clients
:link: guides/tokens
:link-type: doc

JWT access tokens backed by revocable records, refresh rotation, every SMART client
authentication method.
:::

:::{grid-item-card} Backend services
:link: guides/backend-services
:link-type: doc

`client_credentials` with `private_key_jwt`, introspection for resource servers and
revocation.
:::

:::{grid-item-card} Protecting a FHIR server
:link: guides/guard
:link-type: doc

ASGI middleware that enforces tokens, scopes and patient context, plus a conformance kit that
finds data leaks.
:::

:::{grid-item-card} App State (experimental)
:link: guides/app-state
:link-type: doc

```{experimental}
```

A hosted `Basic` endpoint where apps keep small pieces of their own state.
:::

:::{grid-item-card} Registration
:link: guides/dynamic-registration
:link-type: doc

Client registry with an admin API, and RFC 7591/7592 dynamic registration.
:::

:::{grid-item-card} Operations
:link: guides/deployment
:link-type: doc

Database migrations, key rotation and a production checklist.
:::

:::{grid-item-card} Conformance
:link: conformance/index
:link-type: doc

Every SMART and RFC requirement fracm implements, traced to the tests that prove it.
:::
::::

**New here?** Start with {doc}`getting-started/installation`, then the
{doc}`getting-started/quickstart`.

```{toctree}
:hidden:

getting-started/index
guides/index
reference/index
conformance/index
project/index
```
