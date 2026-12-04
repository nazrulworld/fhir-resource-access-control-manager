# Feature Specification: Project Documentation Site

**Feature Branch**: `007-project-documentation`

**Created**: 2026-12-04

**Status**: Draft

**Input**: User description: "Github page based documentation. We need details and organized documentation for project. You can take inspiration from our previous work here https://github.com/nazrulworld/fhir.resources/tree/main/docs. That docs is powered by sphinx but I will not mind if you suggest better than sphinx."

## Context

fracm is a typed Python toolkit for building SMART App Launch v2.2.0 authorization servers and
FHIR resource servers. Today its only user documentation is a long `README.md` plus docstrings.
The README has outgrown its role: it mixes installation, a scope primer, server wiring, UI
customisation, backend services, the resource-server guard and the experimental App State API in
one page, and it cannot hold the per-symbol reference, conformance traceability or operational
guidance integrators need.

This feature delivers a public, organised documentation site hosted on GitHub Pages, structured
along the lines of the fhir.resources documentation (landing page, Getting started, Guides,
Reference, project pages), adapted to a security-sensitive server toolkit.

## Clarifications

### Session 2026-12-04

- Q: Which versions of the docs should the site publish? → A: "dev" (from `main`) plus one build per minor release line (0.3, 0.4, …); "stable" points to the newest release.
- Q: How many code examples should CI actually run? → A: Snippets that need no database run as doctests in the docs build; full server examples live in real `.py` files tested in CI (with PostgreSQL) and are included into the docs, never copied.
- Q: Should the README stay the full PyPI project page, or shrink to a short overview? → A: Shrink it to a short overview (≤150 lines) linking to the docs, and add a `Documentation` URL to the package metadata so PyPI links to the site.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - New integrator gets a working server from the docs alone (Priority: P1)

A Python developer evaluating fracm lands on the documentation home page, understands in one
screen what fracm is (and is not: a library, not a turnkey server), installs it, and follows a
quickstart that ends with a running SMART authorization server they can complete a standalone
launch against.

**Why this priority**: Adoption depends on the first hour. Without a reliable on-ramp, every
other page has no audience.

**Independent Test**: A developer unfamiliar with fracm follows only the Home, Installation and
Quickstart pages on a clean machine and reaches a successful token response, without reading the
source or the README.

**Acceptance Scenarios**:

1. **Given** a visitor on the home page, **When** they read the first screen, **Then** they see a
   one-sentence description, the install command, supported Python versions, project status
   (pre-alpha / experimental markers) and links to Quickstart, Guides and Reference.
2. **Given** a clean environment meeting the stated prerequisites, **When** the developer copies
   every command and code block from the Quickstart in order, **Then** the server starts and the
   documented launch produces an access token, with no unstated step.
3. **Given** a reader on any page, **When** they look for "what next", **Then** the page links to
   the logical next page in the learning path.

---

### User Story 2 - Integrator finds task-oriented guidance for each capability (Priority: P1)

An integrator who already has fracm running needs to add a specific capability (EHR launch,
backend services, introspection/revocation, dynamic registration, resource-server guard, App
State, UI customisation, key management, database migrations) and finds a dedicated guide page
for it, with runnable examples, configuration options, security considerations and links to the
relevant SMART/RFC sections.

**Why this priority**: This is the content currently crammed into the README and the main reason
the documentation exists.

**Independent Test**: For each capability listed in FR-006, a reviewer can navigate from the
home page to its guide in at most 3 clicks and the guide contains purpose, prerequisites, a
complete example, configuration table, security notes and spec references.

**Acceptance Scenarios**:

1. **Given** the guides section, **When** an integrator opens the "Protecting a FHIR server"
   guide, **Then** they find token validation modes, scope enforcement, patient-context rules,
   required constraints with acknowledgement, and how to run the conformance kit.
2. **Given** any guide covering an experimental feature, **When** the page renders, **Then** a
   visible experimental notice states that the API may change in minor releases.
3. **Given** any guide, **When** it describes an extension point (e.g. `UserAuthenticator`,
   `AppStateStore`), **Then** it links to that Protocol's reference entry.

---

### User Story 3 - Developer looks up an exact API (Priority: P2)

A developer writing code needs the exact signature, parameters, return type, raised errors and
docstring of a public class, function, Protocol or settings field, and finds it in an API
reference generated from the source so it never drifts from the released code.

**Why this priority**: Essential for day-to-day use, but only valuable once guides explain the
concepts.

**Independent Test**: Pick 10 random names from the public `__all__` lists; each has a reference
entry reachable via search, showing signature, types and docstring matching the source.

**Acceptance Scenarios**:

1. **Given** a symbol exported in a public `__all__`, **When** the docs are built, **Then** it
   appears in the reference with its signature, type annotations and docstring.
2. **Given** a private module or name (`_private`, leading underscore), **When** the docs are
   built, **Then** it does not appear in the reference.
3. **Given** a settings object (e.g. `AuthorizationServerSettings`), **When** a reader opens its
   entry, **Then** every field is listed with type, default and description.

---

### User Story 4 - Security reviewer / auditor verifies conformance claims (Priority: P2)

A security reviewer or procurement auditor wants to know which SMART App Launch and RFC
requirements fracm implements, which are experimental, which deviations exist and how each is
tested, and finds this in a conformance section.

**Why this priority**: fracm's value proposition is spec conformance (Constitution Principle I);
auditors are a key secondary audience for an authorization server.

**Independent Test**: A reviewer can answer "Is RFC 7636 PKCE `plain` supported?" and "Which
test covers SMART statement X?" using only the conformance pages.

**Acceptance Scenarios**:

1. **Given** the conformance section, **When** a reviewer opens it, **Then** they see the list of
   supported specifications with versions, and the statement → test traceability matrices for
   every feature.
2. **Given** a documented deviation or configurable SHOULD, **When** the reviewer reads the
   deviations page, **Then** each entry states the spec section, fracm's behaviour and the
   rationale.
3. **Given** the security page, **When** read, **Then** it lists the default lifetimes, secret
   handling, key handling, logging policy and how to report a vulnerability.

---

### User Story 5 - Maintainer keeps the docs current with little effort (Priority: P2)

A maintainer changes code or adds a feature and the documentation is rebuilt, checked and
published automatically; broken links, failing examples, or missing reference entries are caught
before merge rather than discovered by users.

**Why this priority**: Documentation that drifts is worse than none for a security library.

**Independent Test**: Introduce a broken internal link and a code example that no longer runs in
a pull request; the docs check fails on that pull request. Merge a valid change to the main
branch; the published site reflects it without manual steps.

**Acceptance Scenarios**:

1. **Given** a pull request, **When** CI runs, **Then** the documentation is built with warnings
   treated as errors, internal links are verified and executable examples are run.
2. **Given** a merge to the main branch, **When** the pipeline finishes, **Then** the
   development version of the site on GitHub Pages is updated.
3. **Given** a release tag, **When** the release pipeline finishes, **Then** the documentation
   version for that tag's minor line (e.g. `0.4` for `v0.4.2`) is published or overwritten and
   becomes the default "stable" version.

---

### User Story 6 - Reader of an older release finds matching docs (Priority: P3)

A developer pinned to an older fracm release switches the site to that version and sees
documentation that matches it, with a clear banner when they are not on the latest stable
version.

**Why this priority**: Important once multiple releases exist; fracm is still pre-alpha.

**Independent Test**: With two published versions, a version selector switches between them and
the non-latest version shows an "outdated version" banner linking to stable.

**Acceptance Scenarios**:

1. **Given** at least two published versions, **When** a reader uses the version selector,
   **Then** they move to the same page in the chosen version, or to its home if the page does
   not exist there.

---

### Edge Cases

- A page referenced by an older version no longer exists in the latest version: the version
  switcher falls back to that version's home page instead of a 404.
- A code example depends on PostgreSQL or Docker: it is moved to an example `.py` file tested by
  the PostgreSQL-backed test suite and included into the page (FR-012(b)); the docs build itself
  never needs a database.
- A public symbol has no docstring: the build fails (consistent with Constitution Principle VI).
- An external spec link (hl7.org, rfc-editor.org) is temporarily unreachable: external link
  checking reports it without blocking merges; internal link failures do block.
- The README and the docs disagree: the README is reduced to an overview that links to the site,
  so there is one authoritative source.
- A feature is experimental in one release and stable in a later one: each documentation version
  shows the status that applied to that release.
- Readers on mobile or with dark-mode preference: the site remains readable and navigable.

## Requirements *(mandatory)*

### Functional Requirements

**Hosting, build and publishing**

- **FR-001**: The documentation MUST be published as a static website on GitHub Pages for the
  project repository, reachable at a stable public URL.
- **FR-002**: The documentation source MUST live in the project repository alongside the code
  and be reviewed through the same pull-request process.
- **FR-003**: Publishing MUST be automated: merges to the main branch update the "dev" version;
  a release tag publishes the documentation for its minor release line (`MAJOR.MINOR`), replacing
  any earlier build of that line (patch releases do not get their own version), and points
  "stable" at the newest release.
- **FR-004**: Every pull request MUST build the documentation and fail on build warnings,
  broken internal links, missing reference entries for public symbols, and failing executable
  examples.
- **FR-005**: Contributors MUST be able to build and preview the site locally with a single
  documented command.

**Information architecture and content**

- **FR-006**: The site MUST be organised into these top-level sections, each with an index page:
  1. **Home**: what fracm is, status, install command, short example, feature cards linking to
     guides.
  2. **Getting started**: installation (including extras and PostgreSQL), core concepts (SMART
     roles: authorization server, resource server, apps, launch types, scopes), and a quickstart
     to a running server.
  3. **Guides** (task-oriented), at minimum: SMART scopes (parsing, access decisions,
     negotiation); discovery; client registry and admin API; dynamic client registration;
     authorization server and launch flows (standalone, EHR); tokens, refresh and OIDC; client
     authentication; backend services; introspection and revocation; key management and
     rotation; the default UI and customisation (theming, templates, translations,
     accessibility); resource-server guard and conformance kit; App State (experimental);
     database setup and migrations; configuration overview (how settings objects fit
     together, linking to the settings catalogue in Reference); deployment and
     production checklist (multi-instance, secrets, TLS, CORS).
  4. **Reference**: generated API reference for every public subpackage, extension-point
     (Protocol) catalogue, settings/configuration catalogue, HTTP endpoint catalogue (method,
     path, purpose, auth), error codes and responses, command-line tools.
  5. **Conformance & security**: supported specifications and versions, experimental features,
     documented deviations, traceability matrices, security model and defaults, vulnerability
     reporting.
  6. **Project**: changelog, contributing (including the Spec Kit workflow and quality gates),
     migration/upgrade notes between releases, license, authors.
- **FR-007**: Every guide MUST include: purpose, prerequisites, at least one complete runnable
  example, relevant configuration, security considerations, and links to the governing
  specification sections.
- **FR-008**: Experimental features (App State, and any future `authorization_details`,
  `context-style`, `permission-online`, extended `launch/<type>`) MUST carry a consistent,
  visually distinct experimental notice on every page where they appear.
- **FR-009**: The API reference MUST be generated from the source code and its docstrings, MUST
  include exactly the names exported from public `__all__` lists, and MUST show signatures with
  type annotations.
- **FR-010**: The traceability matrices already produced per feature MUST be included in the
  conformance section without manual copying.
- **FR-011**: The changelog page MUST be sourced from the repository `CHANGELOG.md`, not
  duplicated.
- **FR-012**: Every code example MUST be verified in CI in one of two ways:
  (a) snippets that need no database, network or running server (e.g. scopes, settings
  construction, guard decision APIs) are doctested during the docs build; (b) any example that
  needs PostgreSQL, keys or a running server lives in a standalone `.py` file under the
  repository's examples, is executed by the existing test suite against PostgreSQL, and is
  included into the page (whole or by marked region), never copied by hand. Inline examples of
  kind (b) are not allowed; a short illustrative fragment that cannot run on its own MUST be
  explicitly marked non-executable with a reason.
- **FR-013**: The README (which is also the package's PyPI description) MUST be reduced to a
  concise overview (description, status, install, one minimal example, links to the
  corresponding documentation sections), and the package metadata MUST include a
  `Documentation` project URL pointing to the "stable" docs, so PyPI visitors reach the site in
  one click.
- **FR-014**: The existing example programs (`examples/minimal_server.py`,
  `examples/smart_server.py`) and any new example files created under FR-012(b) MUST be presented
  in the docs by including the files themselves, so the docs always show the code that is tested.

**Reader experience**

- **FR-015**: The site MUST provide full-text search across all pages of the selected version.
- **FR-016**: The site MUST provide persistent sidebar navigation, an on-page table of contents,
  previous/next links, and "edit this page" links to the source file.
- **FR-017**: The site MUST support light and dark colour schemes and be usable on screens from
  phone to desktop width.
- **FR-018**: The site MUST meet WCAG 2.1 AA for its theme and generated pages (consistent with
  the project's existing UI accessibility commitment).
- **FR-019**: Code blocks MUST offer syntax highlighting and a copy button that copies the code
  without prompts or output.
- **FR-020**: The site MUST offer a version selector listing "stable", "dev" and each published
  minor release line, with an outdated-version banner on every version other than "stable"
  (the "dev" banner says it documents unreleased code).
- **FR-021**: The site MUST NOT include third-party tracking or analytics scripts.
- **FR-022**: The site MUST provide a sitemap and per-page titles/descriptions suitable for
  search engines, and a project-specific 404 page.

### Key Entities

- **Documentation version**: a published snapshot of the site for one minor release line
  (label `MAJOR.MINOR`, built from its latest patch tag), or "dev" for the main branch;
  attributes: label, source revision, is-stable, is-outdated. "stable" is an alias of the newest
  release line.
- **Page**: a unit of content belonging to one section; attributes: title, section, status
  (stable/experimental), spec references, source file.
- **Guide**: a task-oriented page following the FR-007 structure.
- **Reference entry**: generated description of one public symbol (module, class, function,
  Protocol, settings field) or HTTP endpoint.
- **Conformance record**: a specification statement with level (SHALL/SHOULD), section, status
  (implemented/deviation/experimental) and linked tests, sourced from the existing traceability
  catalogues.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: A developer new to fracm reaches a running server and obtains an access token by
  following only the Getting started pages in under 30 minutes.
- **SC-002**: 100% of names in public `__all__` lists have a reference entry, verified on every
  build.
- **SC-003**: 100% of the capabilities listed in FR-006 §3 have a guide meeting FR-007, and each
  is reachable from the home page in at most 3 clicks.
- **SC-004**: 0 broken internal links and 0 failing executable examples on the main branch at
  any time (enforced by CI).
- **SC-005**: A merge to the main branch is visible on the published dev site within 15 minutes,
  with no manual step.
- **SC-006**: Full-text search returns the relevant guide or reference entry on the first
  results page for each of 20 predefined queries (e.g. "PKCE", "introspection", "App State",
  "patient picker", "key rotation").
- **SC-007**: The README shrinks to at most 150 lines while every topic it covered today remains
  available in the docs, and the PyPI project page shows a working "Documentation" link.
- **SC-008**: Automated accessibility checks of the home page, a guide page and a reference page
  report 0 WCAG 2.1 AA violations.

## Assumptions

- **Hosting**: the default GitHub Pages URL for the repository is used; a custom domain is out of
  scope but can be added later without restructuring.
- **Tooling choice is a planning decision**: the user is open to Sphinx or an alternative; the
  generator, theme and extensions are selected in `/speckit-plan` against the requirements
  above (API reference from type-annotated Google-style docstrings, executable examples,
  versioning, search, accessibility). The fhir.resources site's information architecture,
  landing-page cards and doctested examples are the reference model.
- **Language**: documentation is English only. The UI translation mechanism is documented, but
  the docs themselves are not translated.
- **Versioning**: one documentation version per minor release line plus "dev" (see
  Clarifications). Only release lines from this feature onward get versioned docs; earlier
  pre-alpha releases are not backfilled.
- **Content source**: existing README text, docstrings, specs under `specs/`, the constitution,
  and the traceability catalogues are the starting material; this feature rewrites and
  reorganises it rather than inventing new behaviour.
- **Examples needing PostgreSQL** live in example files run by the existing PostgreSQL-backed
  test job; the docs build has no database dependency.
- **Out of scope**: tutorials for writing SMART client apps, hosted interactive API consoles,
  blog/news section, and documentation of internal (`_private`) modules.
- **Dependencies**: GitHub Pages enabled for the repository with publishing from GitHub
  Actions; docs build dependencies are added as a development dependency group, not runtime
  dependencies (no impact on the published package).
