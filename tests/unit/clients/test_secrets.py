from __future__ import annotations

import re

from fracm.clients import (
    Argon2idHasher,
    IssuedSecret,
    Secret,
    generate_client_id,
    generate_secret,
    token_digest,
)


def test_argon2id_phc_and_verify() -> None:
    hasher = Argon2idHasher()
    verifier = hasher.hash("s3cret")
    assert verifier.startswith("$argon2id$v=19$m=19456,t=2,p=1$")
    assert hasher.verify("s3cret", verifier)
    assert not hasher.verify("wrong", verifier)
    assert not hasher.verify("s3cret", "not-a-phc-string")
    assert not hasher.needs_rehash(verifier)
    assert Argon2idHasher(memory_cost=1024).needs_rehash(verifier)
    assert hasher.needs_rehash("garbage")


def test_generators() -> None:
    secret = generate_secret()
    assert len(secret) == 43
    assert re.fullmatch(r"[A-Za-z0-9_-]+", secret)
    assert len(generate_client_id()) == 22
    assert generate_secret() != secret
    assert len(token_digest("x")) == 32


def test_secret_is_masked() -> None:
    value = Secret("hunter2")
    assert "hunter2" not in repr(value)
    assert "hunter2" not in str(value)
    assert "hunter2" not in f"{value}"
    assert "hunter2" not in repr(IssuedSecret(value, None))
    assert value.reveal() == "hunter2"
    assert value == "hunter2"
