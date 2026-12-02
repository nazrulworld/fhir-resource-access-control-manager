from __future__ import annotations

import base64

import pytest
from joserfc.jwk import ECKey, RSAKey

from fracm.jose import JwksValidationError, check_jwks_uri, key_fits_algorithm, validate_public_jwks
from tests.support.keys import ec_key, public_jwk, public_jwks, rsa_key

ALGS = ("RS384", "ES384")


def code_of(jwks: object, algs: tuple[str, ...] = ALGS) -> str:
    with pytest.raises(JwksValidationError) as info:
        validate_public_jwks(jwks, allowed_algs=algs)
    return info.value.code


@pytest.mark.smart("SMART-ASYM-04")
def test_accepts_rsa_and_p384_public_keys() -> None:
    keyset = validate_public_jwks(public_jwks(rsa_key(), ec_key()), allowed_algs=ALGS)
    assert len(keyset.keys) == 2
    assert all(not k.is_private for k in keyset.keys)


@pytest.mark.smart("SMART-ASYM-05")
@pytest.mark.parametrize("member", ["d", "p", "q", "dp", "dq", "qi"])
def test_rejects_private_members(member: str) -> None:
    jwk = public_jwk(rsa_key())
    jwk[member] = "AAAA"
    assert code_of({"keys": [jwk]}) == "private-key-material"


def test_rejects_symmetric_and_okp_keys() -> None:
    assert code_of({"keys": [{"kty": "oct", "kid": "s", "k": "AAAA"}]}) == "private-key-material"
    assert code_of({"keys": [{"kty": "OKP", "kid": "o", "crv": "Ed25519", "x": "AA"}]}) == (
        "unsupported-key-type"
    )


@pytest.mark.smart("SMART-ASYM-04")
def test_rejects_missing_and_duplicate_kid() -> None:
    no_kid = public_jwk(rsa_key())
    del no_kid["kid"]
    assert code_of({"keys": [no_kid]}) == "missing-kid"
    assert code_of({"keys": [public_jwk(rsa_key()), public_jwk(rsa_key())]}) == "duplicate-kid"


def test_rejects_weak_rsa_and_bad_curve() -> None:
    weak = public_jwk(rsa_key())
    weak["n"] = base64.urlsafe_b64encode((2**1023 + 1).to_bytes(128, "big")).decode().rstrip("=")
    assert code_of({"keys": [weak]}) == "weak-key"
    no_modulus = public_jwk(rsa_key())
    del no_modulus["n"]
    assert code_of({"keys": [no_modulus]}) == "invalid-jwks"
    bad_modulus = public_jwk(rsa_key())
    bad_modulus["n"] = "a"
    assert code_of({"keys": [bad_modulus]}) == "invalid-jwks"
    secp = ECKey.generate_key("secp256k1", parameters={"kid": "k1"}, private=False)
    assert code_of({"keys": [dict(secp.as_dict())]}) == "unsupported-key-type"


@pytest.mark.parametrize(
    "jwks",
    [
        [],
        {"keys": []},
        {"keys": "x"},
        {"nokeys": 1},
        {"keys": ["not-an-object"]},
        {"keys": [{"kty": "EC", "kid": "x", "crv": "P-384", "x": "AA", "y": "AA"}]},
    ],
)
def test_rejects_malformed_sets(jwks: object) -> None:
    assert code_of(jwks) == "invalid-jwks"


def test_requires_a_usable_key() -> None:
    assert code_of(public_jwks(ec_key("p256", "P-256"))) == "no-usable-key"
    assert validate_public_jwks(public_jwks(ec_key("p256", "P-256")), allowed_algs=("ES256",))


def test_key_fits_algorithm() -> None:
    rsa: RSAKey = rsa_key()
    ec: ECKey = ec_key()
    assert key_fits_algorithm(rsa, "RS384")
    assert key_fits_algorithm(rsa, "PS256")
    assert not key_fits_algorithm(rsa, "ES384")
    assert key_fits_algorithm(ec, "ES384")
    assert not key_fits_algorithm(ec, "ES256")
    assert not key_fits_algorithm(ec, "HS256")


@pytest.mark.smart("SMART-ASYM-03")
@pytest.mark.parametrize(
    "url",
    [
        "http://keys.example.org/jwks.json",
        "https://10.0.0.1/jwks",
        "https://[::1]/jwks",
        "https://127.0.0.1/jwks",
        "https://169.254.169.254/latest",
        "https://localhost/jwks",
        "jwks.json",
    ],
)
def test_unsafe_jwks_uris(url: str) -> None:
    with pytest.raises(JwksValidationError) as info:
        check_jwks_uri(url)
    assert info.value.code == "unsafe-jwks-uri"


def test_safe_jwks_uris() -> None:
    check_jwks_uri("https://keys.example.org/jwks.json")
    check_jwks_uri("https://8.8.8.8/jwks")
    check_jwks_uri("https://127.0.0.1/jwks", allow_private_networks=True)
    check_jwks_uri("http://localhost:8080/jwks", allow_private_networks=True)
    with pytest.raises(JwksValidationError):
        check_jwks_uri("http://keys.example.org/jwks", allow_private_networks=True)
