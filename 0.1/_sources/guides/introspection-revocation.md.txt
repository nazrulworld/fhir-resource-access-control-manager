---
myst:
  html_meta:
    description: "Let registered FHIR servers introspect tokens (RFC 7662), let clients revoke them (RFC 7009), and revoke grants in bulk."
---
# Introspection and revocation

## Purpose

- **Introspection** (RFC 7662) lets a resource server ask the authorization server whether a
  token is active and what it allows.
- **Revocation** (RFC 7009) lets a client end its tokens, and lets administrators revoke the
  grants of a user or client.

## Prerequisites

The authorization server ({doc}`authorization-server`) with `introspection_endpoint` and
`revocation_endpoint` set; `smart_server` then mounts both.

## Example

The demo enables both and mounts the admin API with the resource-server registry and grant
administration:

```{literalinclude} ../../examples/smart_server.py
:language: python
:start-after: "# docs: start app"
:end-before: "# docs: end app"
```

Register the FHIR server that will introspect. The response contains its credential, shown
only once:

```console
$ curl -s -X POST localhost:8000/admin/resource-servers \
       -H "Authorization: Bearer $FRACM_DEMO_ADMIN_TOKEN" -H 'Content-Type: application/json' \
       -d '{"name": "FHIR", "fhir_base_urls": ["http://localhost:8000/fhir"]}'
```

The FHIR server introspects with that credential, and a client revokes its token with the
same authentication it uses at `/token`:

```console
$ curl -s -X POST localhost:8000/introspect -H "Authorization: Bearer $RS_CREDENTIAL" \
       -d token=$ACCESS_TOKEN
$ curl -s -X POST localhost:8000/revoke -d token=$ACCESS_TOKEN -d client_id=$CLIENT_ID
$ curl -s -X POST localhost:8000/introspect -H "Authorization: Bearer $RS_CREDENTIAL" \
       -d token=$ACCESS_TOKEN
{"active":false}
```

The test suite runs this sequence against the demo server.

## Configuration

- Introspection callers are **registered resource servers** only: `POST
  /admin/resource-servers` returns a credential, sent as `Authorization: Bearer <credential>`
  or HTTP Basic with the resource server's id.
- Credentials rotate with `POST /admin/resource-servers/{id}/rotate-credential`; the old one
  keeps working for a grace period (24 h by default, at most 30 days).
- `POST /admin/grants/revoke` revokes one grant, all grants of a user, or all grants of a
  client; `GET /admin/grants` lists a user's grants.
- `introspection_router` and `revocation_router` can be mounted on their own.

## Security considerations

- Each resource server learns about tokens for its own FHIR base URLs only. For any other
  token, and for unknown, expired or revoked tokens, the answer is exactly `{"active":false}`.
- Revocation responses never reveal whether a token existed.
- Revoking a refresh token ends the whole grant; administrator revocation also forgets the
  remembered consent.
- Credentials are stored only as hashes.

## Specification references

- {rfc}`7662`, {rfc}`7009`
- {spec}`token-introspection.html`

## Next steps

- {doc}`guard`: the guard can introspect for you, or validate in process.
