"""Guard error bodies and RFC 6750 challenges (research R5)."""

from __future__ import annotations

import json

import pytest

from fracm.guard.errors import DIAGNOSTICS, IssueCode, bearer_challenge, operation_outcome


@pytest.mark.parametrize("code", list(IssueCode))
def test_operation_outcome(code: IssueCode) -> None:
    body = json.loads(operation_outcome(code))
    assert body["resourceType"] == "OperationOutcome"
    [issue] = body["issue"]
    assert issue["code"] == code.value
    assert issue["diagnostics"] == DIAGNOSTICS[code]
    assert issue["severity"] in {"error", "fatal"}


def test_diagnostics_are_fixed_texts() -> None:
    for text in DIAGNOSTICS.values():
        assert "{" not in text
        assert "%" not in text
        assert "token=" not in text


@pytest.mark.smart("RFC6750-05")
def test_challenges() -> None:
    realm = "https://ehr.example.org/r4"
    assert bearer_challenge(realm) == f'Bearer realm="{realm}"'
    assert bearer_challenge(realm, error="invalid_token") == (
        f'Bearer realm="{realm}", error="invalid_token"'
    )
    assert bearer_challenge(realm, error="insufficient_scope", scope="patient/Observation.c") == (
        f'Bearer realm="{realm}", error="insufficient_scope", scope="patient/Observation.c"'
    )
    assert bearer_challenge('a"b\\c') == 'Bearer realm="a\\"b\\\\c"'
