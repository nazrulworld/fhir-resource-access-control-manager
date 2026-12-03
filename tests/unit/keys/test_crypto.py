from __future__ import annotations

import secrets

import pytest

from fracm.keys import KeyProviderError, jwk_thumbprint, unwrap_private_key, wrap_private_key

MASTER = secrets.token_bytes(32)
KW = {"kid": "k1", "master_key_id": "m1"}


def test_round_trip() -> None:
    nonce, ciphertext = wrap_private_key(b"secret der", master_key=MASTER, **KW)
    assert len(nonce) == 12
    assert b"secret der" not in ciphertext
    assert unwrap_private_key(ciphertext, nonce, master_key=MASTER, **KW) == b"secret der"
    again, _ = wrap_private_key(b"secret der", master_key=MASTER, **KW)
    assert again != nonce


@pytest.mark.parametrize(
    "change",
    ["master", "ciphertext", "kid", "master_key_id", "nonce"],
)
def test_tampering_fails(change: str) -> None:
    nonce, ciphertext = wrap_private_key(b"secret der", master_key=MASTER, **KW)
    master, kid, mkid = MASTER, "k1", "m1"
    if change == "master":
        master = secrets.token_bytes(32)
    elif change == "ciphertext":
        ciphertext = bytes([ciphertext[0] ^ 1]) + ciphertext[1:]
    elif change == "kid":
        kid = "k2"
    elif change == "master_key_id":
        mkid = "m2"
    else:
        nonce = bytes(12)
    with pytest.raises(KeyProviderError, match="cannot decrypt"):
        unwrap_private_key(ciphertext, nonce, master_key=master, kid=kid, master_key_id=mkid)


def test_bad_master_key_length_fails_closed() -> None:
    nonce, ciphertext = wrap_private_key(b"x", master_key=MASTER, **KW)
    with pytest.raises(KeyProviderError):
        unwrap_private_key(ciphertext, nonce, master_key=b"short", **KW)


def test_rfc7638_example_thumbprint() -> None:
    jwk = {
        "kty": "RSA",
        "n": (
            "0vx7agoebGcQSuuPiLJXZptN9nndrQmbXEps2aiAFbWhM78LhWx4cbbfAAtVT86zwu1RK7aPFFxuhDR1L6tS"
            "oc_BJECPebWKRXjBZCiFV4n3oknjhMstn64tZ_2W-5JsGY4Hc5n9yBXArwl93lqt7_RN5w6Cf0h4QyQ5v-65Y"
            "GjQR0_FDW2QvzqY368QQMicAtaSqzs8KJZgnYb9c7d0zgdAZHzu6qMQvRL5hajrn1n91CbOpbISD08qNLyrd"
            "kt-bFTWhAI4vMQFh6WeZu0fM4lFd2NcRwr3XPksINHaQ-G_xBniIqbw0Ls1jF44-csFCur-kEgU8awapJzKn"
            "qDKgw"
        ),
        "e": "AQAB",
        "alg": "RS256",
        "kid": "2011-04-29",
    }
    assert jwk_thumbprint(jwk) == "NzbLsXh8uDCcd-6MNwXF4W_7noWXFZAfHkxZsRGC9Xs"


def test_thumbprint_other_key_types() -> None:
    ec = jwk_thumbprint({"kty": "EC", "crv": "P-256", "x": "a", "y": "b", "d": "secret"})
    assert ec == jwk_thumbprint({"kty": "EC", "crv": "P-256", "x": "a", "y": "b"})
    assert jwk_thumbprint({"kty": "OKP", "crv": "Ed25519", "x": "a"})
    with pytest.raises(KeyProviderError, match="unsupported"):
        jwk_thumbprint({"kty": "oct", "k": "x"})
