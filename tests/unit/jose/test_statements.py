from __future__ import annotations

import time
from typing import TYPE_CHECKING, Any, cast

import pytest
from joserfc.jwk import KeySet

from fracm.jose import SoftwareStatementError, verify_software_statement
from tests.support.keys import ec_key, public_jwks, rsa_key
from tests.support.statements import ISSUER, statement, trusted_issuer

if TYPE_CHECKING:
    from pydantic import JsonValue

pytestmark = pytest.mark.anyio
NOW = int(time.time())


class StubKeys:
    def __init__(self, keyset: KeySet) -> None:
        self.keyset = keyset
        self.urls: list[str] = []

    async def get(self, url: str, *, refresh_for_kid: str | None = None) -> KeySet:
        self.urls.append(url)
        return self.keyset


async def verify(token: str, **kwargs: object) -> dict[str, JsonValue]:
    issuers = kwargs.pop("issuers", (trusted_issuer(),))
    return await verify_software_statement(token, issuers, keys=None, now=NOW, **kwargs)  # type: ignore[arg-type]


def code(exc: pytest.ExceptionInfo[SoftwareStatementError]) -> str:
    return exc.value.code


async def test_valid_statement_returns_claims() -> None:
    claims = await verify(statement({"software_id": "app", "iat": NOW, "exp": NOW + 60}))
    assert claims["software_id"] == "app"
    assert claims["iss"] == ISSUER


async def test_es384_statement() -> None:
    key = ec_key("issuer-ec")
    issuer = trusted_issuer(jwks=public_jwks(key))
    claims = await verify(statement({"software_id": "ec"}, key=key, alg="ES384"), issuers=(issuer,))
    assert claims["software_id"] == "ec"


async def test_unknown_issuer_is_unapproved() -> None:
    with pytest.raises(SoftwareStatementError) as info:
        await verify(statement({}), issuers=())
    assert code(info) == "unapproved_software_statement"


@pytest.mark.parametrize(
    "token",
    [
        "not-a-jws",
        "a.b.c",
        "a.bm90LWpzb24.c",
        "a.WzFd.c",
        "eyJhbGciOiJub25lIn0.eyJpc3MiOiJodHRwczovL3N0YXRlbWVudHMuZXhhbXBsZS5vcmcifQ.",
    ],
)
async def test_malformed_statements(token: str) -> None:
    with pytest.raises(SoftwareStatementError) as info:
        await verify(token)
    assert code(info) == "invalid_software_statement"


async def test_bad_signature_algorithm_and_times() -> None:
    other = rsa_key("other")
    cases = [
        statement({}, key=other),
        statement({}, alg="RS256"),
        statement({"exp": NOW - 120}),
        statement({"iat": NOW + 600}),
    ]
    for token in cases:
        with pytest.raises(SoftwareStatementError) as info:
            await verify(token)
        assert code(info) == "invalid_software_statement"
    assert await verify(statement({"exp": NOW - 30}))  # within the 60 s skew


async def test_issuer_with_jwks_uri_uses_key_provider() -> None:
    issuer = trusted_issuer(jwks=None, jwks_uri="https://statements.example.org/jwks")
    stub = StubKeys(KeySet.import_key_set(cast("Any", public_jwks(rsa_key("issuer-1")))))
    claims = await verify_software_statement(statement({"a": 1}), (issuer,), keys=stub, now=NOW)
    assert claims["a"] == 1
    assert stub.urls == ["https://statements.example.org/jwks"]
    with pytest.raises(SoftwareStatementError, match="not available"):
        await verify_software_statement(statement({}), (issuer,), keys=None, now=NOW)
