# Feature Specification: Release Packaging

**Feature Branch**: `009-release-packaging`

**Created**: 2026-12-08

**Status**: Draft

**Input**: User description: "Packaging and CI/CD. I want examples directory as zip should be
downloadable as part of git release. The uv.lock file should be inside examples directory before
zipping, fhir-resource-access-control-manager should be point to release version. This package
would be released in PyPi through github action"

## Overview

fracm is published as the Python distribution `fhir-resource-access-control-manager`, but today
there is no automated release: nothing publishes it to PyPI, and the runnable examples
(`examples/`) only work from a clone of the repository, against the source tree.

This feature makes a release one deliberate act by a maintainer: tagging a version. Automation
then checks the tagged code, publishes that exact version to PyPI, and creates a GitHub release
that offers the examples as a self-contained download. The download pins the examples to the
version just published, with every dependency locked, so anyone can unpack it and run the
examples without the repository and get the same result months later.

## Clarifications

### Session 2026-12-08

- Q: Should the examples' lock file be generated only by the release automation, or also be
  committed and kept up to date in the repository's `examples/` folder? → A: Generated at
  release only: the automation writes the pinned project file and lock into `examples/` just
  before zipping; nothing is committed back to the repository.
- Q: What should start a release: pushing a version tag, or a maintainer publishing a GitHub
  release in the web interface? → A: Pushing a `vX.Y.Z` tag starts everything; the automation
  creates the GitHub release and its notes from the changelog (no manually drafted release).
- Q: Should a maintainer approve each release before it is uploaded to PyPI? → A: Yes, in a
  protected environment; and every release is first published to TestPyPI and checked there
  before the approval for PyPI is requested.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - A maintainer releases a version to PyPI (Priority: P1)

A maintainer decides that the current `main` is release 0.3.0. They push the version tag. The
package is verified, built, published to TestPyPI and checked there; the maintainer approves the
release, and it is published to PyPI as version 0.3.0, so
`pip install fhir-resource-access-control-manager==0.3.0` works. No credential is handled by
hand.

**Why this priority**: Publishing the library is the purpose of a release; the examples bundle
depends on the published version existing.

**Independent Test**: Push a version tag and check that exactly that version appears on TestPyPI,
built from the tagged commit, installs there, and reaches PyPI only after the approval, with no
stored credential involved.

**Acceptance Scenarios**:

1. **Given** a commit on `main` that passes every quality gate, **When** a maintainer pushes the
   tag `v0.3.0`, **Then** version `0.3.0` (source archive and wheel) is published to TestPyPI and
   installs from there; after a maintainer approves, the same files are published to PyPI.
2. **Given** the TestPyPI upload or its install check fails, **When** the release runs, **Then**
   nothing is published to PyPI and no approval is requested.
3. **Given** a tagged commit where a quality gate fails, **When** the release runs, **Then**
   nothing is published to PyPI and no GitHub release is created, and the maintainer sees which
   gate failed.
4. **Given** version `0.3.0` already exists on PyPI, **When** the same tag is pushed again,
   **Then** the release stops with a clear message and nothing is overwritten.
5. **Given** a tag that is not a valid release version (for example `v0.3` or `docs-fix`),
   **When** it is pushed, **Then** no release starts.
6. **Given** the release, **When** the published version is inspected, **Then** the version
   number, the tag and the version reported by the installed package all agree.

---

### User Story 2 - A developer downloads the examples for a release and runs them (Priority: P1)

A developer evaluating fracm opens the GitHub release page for 0.3.0 and downloads the examples
archive. They unpack it anywhere, run one install command, and the examples run against fracm
0.3.0 from PyPI, with exactly the dependency versions the release was locked with.

**Why this priority**: This is the user's main request: a downloadable, reproducible examples
bundle that matches the released library.

**Independent Test**: Download the archive from a release, unpack it outside any checkout, run
the documented install command, and start an example; check that the installed fracm version is
the release version and that the install changed no locked versions.

**Acceptance Scenarios**:

1. **Given** a completed release `v0.3.0`, **When** a developer opens its GitHub release, **Then**
   an examples archive named after the version (for example
   `fracm-examples-0.3.0.zip`) is attached and downloadable without signing in.
2. **Given** the unpacked archive, **When** its contents are listed, **Then** it holds every
   example from the repository's `examples` directory at the tagged commit, a project file that
   declares a dependency on `fhir-resource-access-control-manager` pinned to exactly `0.3.0`, a
   lock file of every resolved dependency, and a short README with run instructions.
3. **Given** the unpacked archive on a machine without the repository, **When** the developer
   runs the documented install command in strict "use the lock as is" mode, **Then** it succeeds,
   fracm 0.3.0 is installed from PyPI, and every other dependency matches the lock file.
4. **Given** the installed environment, **When** the developer follows the README to start an
   example that needs no external service (for example the brands example), **Then** it starts
   and answers its documented request.
5. **Given** an example that needs PostgreSQL or other settings, **When** the developer reads the
   README, **Then** it says what to provide, and the run commands work from the unpacked folder
   (no repository paths).

---

### User Story 3 - The examples keep working in the repository (Priority: P2)

Contributors run and test the examples from a clone against the source tree, as today, without
having to publish anything first.

**Why this priority**: Packaging must not break development or the documentation, which include
and test the examples.

**Independent Test**: In a clone, run the existing test suite and documentation build; every
example test and every included example snippet still passes.

**Acceptance Scenarios**:

1. **Given** a clone of the repository, **When** the test suite and documentation build run,
   **Then** they use the examples against the working tree, and nothing in them requires the
   examples bundle or a published version.
2. **Given** a pull request that changes an example, **When** CI runs, **Then** it also checks
   that the examples bundle can be assembled and that its project file and lock agree, without
   publishing anything.

---

### User Story 4 - A maintainer can trust what was released (Priority: P3)

After a release, a maintainer or downstream user can see what was released and verify it: the
GitHub release names the version, links the PyPI page, carries the release notes from the
changelog, and lists the attached files with checksums.

**Why this priority**: Useful for auditing and support, but the release works without it.

**Independent Test**: Inspect a finished release and compare its notes with the changelog
section, and its attached files with their published checksums.

**Acceptance Scenarios**:

1. **Given** a release `v0.3.0` whose changelog has a `0.3.0` section, **When** the release is
   created, **Then** its notes are that section.
2. **Given** the attached files, **When** their checksums are computed, **Then** they match the
   checksums listed in the release.
3. **Given** a release, **When** a user looks at it, **Then** the source distribution and wheel
   published to PyPI are attached too.

### Edge Cases

- The tag is pushed on a commit that is not on `main`: the release stops in verification and
  nothing is published.
- The tag version and the changelog disagree (no section for the version): the release stops
  before publishing and names the missing section.
- PyPI accepts the upload but the new version is not yet visible to installers when the examples
  are locked: locking waits and retries for a bounded time, then fails the release step with a
  clear message; the PyPI publication stands, and the examples bundle can be produced by
  re-running that step for the same tag without republishing.
- A dependency of the examples has no release compatible with the pinned fracm version on some
  supported Python version: locking fails and the release reports it; nothing is attached.
- An example imports something that the examples project does not declare: the bundle check in
  CI fails, so the problem is found before a release.
- The `examples` directory holds caches or other generated files: they are left out of the
  archive.
- TestPyPI already holds the version (an earlier attempt): its upload is skipped, the install
  check still runs, and the release continues to the approval.
- The approval is rejected or not given: nothing reaches PyPI and no GitHub release is created;
  the TestPyPI upload stays (TestPyPI versions cannot be deleted for reuse either).
- A release is re-run for the same tag: the GitHub release and its attachments are replaced
  consistently, never duplicated; PyPI is not uploaded to again.

## Requirements *(mandatory)*

### Functional Requirements

**Releasing to PyPI**

- **FR-001**: A release MUST start only when a maintainer pushes a tag of the form
  `vMAJOR.MINOR.PATCH` that points to a commit on `main`.
- **FR-002**: Before publishing, the release MUST run the project's quality gates on the tagged
  commit (lint, formatting, type checks, the full test suite with its coverage gate on every
  supported Python version, the migration check, traceability and the documentation build), and
  MUST stop without publishing if any fails.
- **FR-003**: The published version MUST be exactly the tag's version; the built distributions,
  the installed package's reported version and the tag MUST agree, and a mismatch MUST stop the
  release.
- **FR-004**: The release MUST build the source distribution and the wheel once and publish those
  same files to PyPI.
- **FR-005**: Publishing to PyPI MUST use short-lived, identity-based credentials issued to the
  release automation (no long-lived API token stored anywhere), as the project constitution
  requires.
- **FR-006**: Publishing MUST be limited to the release automation of this repository. Every
  release MUST first be published to TestPyPI (its own protected environment, no approval
  needed) and pass a smoke check there: the exact version installs from TestPyPI in a clean
  environment and reports that version. Only then MUST the PyPI upload wait for a maintainer's
  approval in a protected `pypi` environment; a failed TestPyPI step MUST stop the release.
- **FR-007**: A version that already exists on PyPI MUST NOT be uploaded again; the release MUST
  report it and stop. A version already on TestPyPI (for example on a re-run) MUST NOT stop the
  release: that upload is skipped and the smoke check runs against it.
- **FR-008**: The release MUST stop before publishing if `CHANGELOG.md` has no section for the
  version.

**Examples bundle**

- **FR-009**: Each release MUST attach to its GitHub release one archive of the examples, named
  with the version, for example `fracm-examples-0.3.0.zip`.
- **FR-010**: The archive MUST contain every example file from the `examples` directory at the
  tagged commit, and MUST leave out caches and other generated files.
- **FR-011**: The archive MUST contain a project file declaring the examples' dependencies, with
  `fhir-resource-access-control-manager` pinned to exactly the released version, plus every other
  package the examples import directly and the server used to run them.
- **FR-012**: The archive MUST contain a lock file, placed in the examples directory before the
  archive is made, that resolves every dependency against the published release from PyPI for
  every Python version fracm supports, so that installing in strict lock mode needs no
  resolution.
- **FR-013**: The archive MUST contain a README with the fracm version, the install command, and,
  for each example, how to run it from the unpacked folder and which services or settings it
  needs.
- **FR-014**: The examples bundle MUST be produced only after the version is available on PyPI,
  and MUST be reproducible by re-running that step for the same tag without republishing to
  PyPI.
- **FR-014a**: The pinned project file and the lock file MUST be generated by the release
  automation in its working copy of `examples/` just before zipping; they MUST NOT be committed
  to the repository, and the release MUST NOT push commits.

**Repository and CI**

- **FR-015**: The examples MUST keep working in a clone against the source tree; the test suite
  and documentation MUST NOT depend on the examples bundle or on a published version.
- **FR-016**: CI MUST, on every pull request and push, assemble the examples bundle against the
  current source (without publishing) and check that every module the examples import is
  declared, and that the project file and lock file agree.

**Release record**

- **FR-017**: The GitHub release MUST be created by the release automation for the tag (never
  drafted by hand, and only after the PyPI publication succeeds), with the changelog section of
  the version as its notes and a link to the version's PyPI page.
- **FR-018**: The GitHub release MUST also attach the published source distribution and wheel, and
  MUST list a checksum for every attached file.
- **FR-019**: Re-running a release for the same tag MUST replace the GitHub release's attachments
  rather than add duplicates, and MUST NOT publish to PyPI again.
- **FR-020**: The release process MUST be documented for maintainers (how to cut, verify and
  re-run a release, and how to set up the trusted publisher once).

### Key Entities

- **Release**: one version of fracm, identified by a `vMAJOR.MINOR.PATCH` tag on `main`; has
  release notes, a PyPI publication and a GitHub release.
- **Distribution**: the source archive and the wheel built once from the tagged commit and
  published, unchanged, first to TestPyPI and then to PyPI.
- **Examples bundle**: the downloadable archive of a release's examples, with a project file
  pinned to the release, a lock file and a README.
- **GitHub release**: the release page for the tag, carrying notes, the distributions, the
  examples bundle and checksums.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: A maintainer releases a version with one action (pushing the tag) plus one approval;
  no other manual step is needed for the TestPyPI rehearsal, the PyPI publication and the GitHub
  release.
- **SC-007**: 100% of PyPI publications are preceded by a successful TestPyPI publication and
  install check of the same files.
- **SC-002**: A developer goes from the release page to a running example that needs no external
  service in under 5 minutes, on a machine without the repository.
- **SC-003**: Installing the examples bundle in strict lock mode succeeds on every supported Python
  version, and installs fracm at exactly the release version in 100% of release checks.
- **SC-004**: 0 releases publish a version whose tag, distribution version and reported package
  version disagree, and 0 releases publish when a quality gate fails.
- **SC-005**: No long-lived PyPI credential exists in the repository or its settings.
- **SC-006**: Re-running a release for the same tag leaves exactly one copy of each attachment and
  no second PyPI upload.

## Assumptions

- Release tags follow the existing `vMAJOR.MINOR.PATCH` scheme that the documentation workflow
  already uses; pre-release versions (for example `rc` tags) are out of scope for this feature.
- The version comes from the git tag (the project already derives it with hatch-vcs).
- The repository owner registers the GitHub repository as a trusted publisher on both TestPyPI
  and PyPI and creates the two protected environments (`testpypi` and `pypi`, the latter with
  required reviewers) once; the feature documents these steps.
- "Point to release version" means an exact pin (`==0.3.0`), not a range.
- The examples bundle locks for the same Python versions fracm supports (3.11 and later), and
  includes the server needed to run the web examples.
- Examples that need PostgreSQL or other services still need them; the bundle documents this
  instead of providing the services.
- The archive format is zip, as requested; one archive holds all examples.
- The source distribution keeps its current contents; the examples bundle is an additional
  release attachment, not part of the PyPI distributions.

## Out of Scope

- Publishing to package indexes other than TestPyPI and PyPI, container images, or conda
  packages.
- Pre-release, nightly or development builds on PyPI.
- Signing releases beyond the provenance PyPI records for trusted publishing.
- Changing what the examples do or adding new examples.
