---
myst:
  html_meta:
    description: "Run the fracm demo server, register an app and complete a SMART standalone launch to get an access token."
---
# Quickstart

In about fifteen minutes you will run a complete SMART server, register an app, sign in as a
demo clinician and receive an access token for a FHIR server guarded by fracm. Every piece of
code on this page is taken from files the test suite runs.

## Prerequisites

- Python 3.11+ and [uv](https://docs.astral.sh/uv/).
- Docker, for PostgreSQL.
- The examples of a fracm release. Each
  [GitHub release](https://github.com/nazrulworld/fhir-resource-access-control-manager/releases/latest)
  has a `fracm-examples-X.Y.Z.zip`: the examples with a `pyproject.toml` pinned to that release
  and a `uv.lock` of every dependency. Download it from the release page, or with the
  [GitHub CLI](https://cli.github.com/), then install exactly the locked versions:

```console
$ gh release download --repo nazrulworld/fhir-resource-access-control-manager --pattern 'fracm-examples-*.zip'
$ unzip fracm-examples-*.zip
$ cd fracm-examples-*/
$ uv sync --locked
```

Run every command below from this folder. The bundle's `README.md` lists every example and
what it needs.

## 1. Start PostgreSQL and the demo server

```console
$ docker run -d --name fracm-pg -e POSTGRES_PASSWORD=fracm -p 5432:5432 postgres:17
$ export FRACM_DATABASE_URL=postgresql+asyncpg://postgres:fracm@localhost:5432/postgres
$ export FRACM_DEMO_ADMIN_TOKEN=change-me
$ export FRACM_MASTER_KEY=$(openssl rand -base64 32)
$ export FRACM_DEMO_USERS='{"alice": {"password": "wonderland", "name": "Dr Alice", "fhirUser": "Practitioner/1", "patients": {"p1": "Ann Smith", "p2": "Bob Jones"}}}'
$ uv run python -m fracm.db upgrade
$ uv run uvicorn smart_server:app --port 8000
```

`smart_server.py` is a complete deployment. Its settings enable every feature:

```{literalinclude} ../../examples/smart_server.py
:language: python
:start-after: "# docs: start settings"
:end-before: "# docs: end settings"
```

and one call builds the server from your settings and your user directory:

```{literalinclude} ../../examples/smart_server.py
:language: python
:start-after: "# docs: start server"
:end-before: "# docs: end server"
```

Check that it answers:

```console
$ curl -s localhost:8000/fhir/.well-known/smart-configuration
```

```{warning}
The demo accepts plain HTTP on localhost, a static admin token and demo passwords. Each of
these is refused or unsafe in production; see {doc}`../guides/deployment`.
```

## 2. Run the launch

In a second terminal, in the same folder:

```console
$ export FRACM_DEMO_ADMIN_TOKEN=change-me
$ uv run python quickstart_launch.py
```

The script follows the three steps every SMART app takes.

**Register the app.** Administrators register clients through the admin API (apps can also
{doc}`register themselves <../guides/dynamic-registration>`):

```{literalinclude} ../../examples/quickstart_launch.py
:language: python
:start-after: "# docs: start register"
:end-before: "# docs: end register"
```

**Send the user to `/authorize`.** SMART requires PKCE with `S256` and the `aud` of the FHIR
server the token is for:

```{literalinclude} ../../examples/quickstart_launch.py
:language: python
:start-after: "# docs: start authorize"
:end-before: "# docs: end authorize"
```

Open the printed URL, sign in as **alice** / **wonderland**, pick **Ann Smith** and approve.
The browser is then sent to `http://127.0.0.1:8765/callback?code=…&state=…&iss=…`. Nothing
listens there, so the browser shows an error page: copy the address from the address bar and
paste it into the script.

**Exchange the code.** The app checks `state` and `iss`, then redeems the code with its PKCE
verifier:

```{literalinclude} ../../examples/quickstart_launch.py
:language: python
:start-after: "# docs: start token"
:end-before: "# docs: end token"
```

The script prints the token response:

```json
{
  "access_token": "eyJhbGciOiJSUzI1NiIs…",
  "token_type": "Bearer",
  "expires_in": 3600,
  "scope": "fhirUser launch/patient openid patient/*.rs",
  "patient": "p1",
  "id_token": "eyJhbGciOiJSUzI1NiIs…"
}
```

## 3. Call the FHIR server

The demo's `/fhir` is a small in-memory FHIR server behind the guard. With the token, only
Ann Smith's data comes back:

```console
$ curl -s localhost:8000/fhir/Observation -H "Authorization: Bearer $ACCESS_TOKEN"
```

Without a token the guard answers `401`; for another patient it answers `403`.

## Next steps

- {doc}`../guides/authorization-server`: build your own server with your users and patients.
- {doc}`../guides/guard`: protect your own FHIR server.
- {doc}`../guides/index`: every other task.
