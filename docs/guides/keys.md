---
myst:
  html_meta:
    description: "Manage the keys that sign fracm's tokens: generated, encrypted and rotated in the database, or a static key you supply."
---
# Signing keys

## Purpose

Access and ID tokens are signed with an RSA key and verified with the public keys at `/jwks`.
A {py:class}`~fracm.keys.KeyProvider` supplies both. fracm ships two.

## Prerequisites

For {py:class}`~fracm.keys.DatabaseKeyProvider`: PostgreSQL and at least one 32-byte master
key.

## Example

{py:class}`~fracm.keys.DatabaseKeyProvider` generates keys, stores them encrypted under your
master key and rotates them. The demo creates it next to the server:

```{literalinclude} ../../examples/smart_server.py
:language: python
:start-after: "# docs: start server"
:end-before: "# docs: end server"
```

Master keys are validated when the settings are built:

```{doctest}
>>> from pydantic import SecretStr
>>> from fracm.config import ConfigurationError, KeySettings
>>> try:
...     KeySettings(master_keys={"2026": SecretStr("c2hvcnQ=")}, active_master_key_id="2025")
... except ConfigurationError as error:
...     print(error)
invalid configuration:
- master key '2026' must be base64 of exactly 32 bytes
- active_master_key_id '2025' is not configured
```

Create a master key with `openssl rand -base64 32`.

## Configuration

{py:class}`~fracm.config.KeySettings`:

- `master_keys`: key id → base64 of 32 bytes. Keep old ids to decrypt existing keys; the
  `active_master_key_id` encrypts new ones. Rotate a master key by adding a new id and making
  it active.
- `rotation_interval`: how often a new signing key takes over (90 days by default). The next
  key is published at `/jwks` in advance, so resource servers that cache keys see it first.
- `rsa_bits`: 3072 at least.

`server.lifespan` makes sure a key exists at startup and checks for rotation periodically.

{py:class}`~fracm.keys.StaticKeyProvider` signs with one RSA key you manage (PEM or private
JWK), for example from an HSM-backed secret store; you rotate it yourself.

## Security considerations

- Private keys are encrypted with AES-256-GCM under the master key; the database never holds
  them in clear text.
- The server refuses to start if a stored key cannot be decrypted, instead of silently
  generating a new one.
- Rotation is safe across instances: all instances read keys from the shared database.

## Specification references

- {rfc}`7517` (JWK), {rfc}`7515` (JWS), {rfc}`9068`
- {spec}`app-launch.html#response-5`

## Next steps

- {doc}`database`: the database that stores the keys.
