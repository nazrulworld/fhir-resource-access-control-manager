from __future__ import annotations

import base64
import hashlib
from datetime import UTC, datetime
from typing import Any, cast

import pytest
from joserfc import jwt
from joserfc.jwk import KeySet

from fracm.keys import StaticKeyProvider
from fracm.tokens import at_hash, mint_access_token, mint_id_token
from tests.support.keys import rsa_key

pytestmark = pytest.mark.anyio
NOW = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)
AUTH_TIME = datetime(2026, 12, 3, 11, 0, tzinfo=UTC)
KEYS = StaticKeyProvider(dict(rsa_key().as_dict(private=True)))


async def _decode(token: str) -> jwt.Token:
    key_set = KeySet.import_key_set(cast("Any", {"keys": list(await KEYS.public_keys())}))
    return jwt.decode(token, key_set, algorithms=["RS256"])


async def test_access_token() -> None:
    minted = await mint_access_token(
        KEYS,
        issuer="https://auth.example.org",
        subject="u1",
        audience="https://fhir.example.org/r4",
        client_id="app",
        scope="launch/patient patient/*.rs fhirUser",
        issued_at=NOW,
        lifetime=3600,
        auth_time=AUTH_TIME,
        patient="123",
        encounter="456",
        fhir_user="Practitioner/9",
    )
    decoded = await _decode(minted.token)
    assert decoded.header == {"typ": "at+jwt", "alg": "RS256", "kid": "rsa-1"}
    assert decoded.claims == {
        "iss": "https://auth.example.org",
        "sub": "u1",
        "aud": "https://fhir.example.org/r4",
        "client_id": "app",
        "scope": "launch/patient patient/*.rs fhirUser",
        "iat": int(NOW.timestamp()),
        "exp": int(NOW.timestamp()) + 3600,
        "jti": minted.jti,
        "auth_time": int(AUTH_TIME.timestamp()),
        "patient": "123",
        "encounter": "456",
        "fhirUser": "Practitioner/9",
    }
    assert minted.expires_at.timestamp() == NOW.timestamp() + 3600
    assert minted.token not in repr(minted)


async def test_access_token_minimal_and_unique_jti() -> None:
    kwargs: dict[str, Any] = {
        "issuer": "https://auth.example.org",
        "subject": "app",
        "audience": "https://fhir.example.org/r4",
        "client_id": "app",
        "scope": "system/*.rs",
        "issued_at": NOW,
        "lifetime": 300,
    }
    one = await mint_access_token(KEYS, **kwargs)
    two = await mint_access_token(KEYS, **kwargs)
    assert one.jti != two.jti
    claims = (await _decode(one.token)).claims
    assert not {"auth_time", "patient", "encounter", "fhirUser"} & set(claims)


async def test_id_token() -> None:
    minted = await mint_id_token(
        KEYS,
        issuer="https://auth.example.org",
        subject="u1",
        client_id="app",
        issued_at=NOW,
        lifetime=300,
        auth_time=AUTH_TIME,
        nonce="n-1",
        fhir_user="Patient/123",
        access_token="the-access-token",
    )
    decoded = await _decode(minted.token)
    assert decoded.header["alg"] == "RS256"
    claims = decoded.claims
    assert claims["aud"] == "app"
    assert claims["azp"] == "app"
    assert claims["exp"] - claims["iat"] == 300
    assert claims["auth_time"] == int(AUTH_TIME.timestamp())
    assert claims["nonce"] == "n-1"
    assert claims["fhirUser"] == "Patient/123"
    assert claims["at_hash"] == at_hash("the-access-token")
    bare = await mint_id_token(
        KEYS,
        issuer="https://auth.example.org",
        subject="u1",
        client_id="app",
        issued_at=NOW,
        lifetime=300,
        auth_time=AUTH_TIME,
    )
    assert not {"nonce", "fhirUser", "at_hash"} & set((await _decode(bare.token)).claims)


def test_at_hash() -> None:
    digest = hashlib.sha256(b"abc").digest()[:16]
    assert at_hash("abc") == base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
    assert "=" not in at_hash("x")


async def test_alg_none_is_impossible() -> None:
    signing = await KEYS.signing_key()
    token = await signing.sign({"alg": "none", "kid": "evil"}, {"sub": "u"})
    header = (await _decode(token)).header
    assert header["alg"] == "RS256"
    assert header["kid"] == "rsa-1"
