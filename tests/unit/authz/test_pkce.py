from __future__ import annotations

import hmac

import pytest

from fracm.authz.pkce import is_valid_challenge, is_valid_verifier, s256, verify_pkce

RFC_VERIFIER = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"
RFC_CHALLENGE = "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"


@pytest.mark.smart("RFC7636-01")
@pytest.mark.parametrize(
    ("verifier", "valid"),
    [
        ("a" * 43, True),
        ("a" * 128, True),
        ("a" * 42, False),
        ("a" * 129, False),
        ("a" * 42 + "+", False),
        ("A-._~" * 9, True),
    ],
)
def test_verifier_format(verifier: str, valid: bool) -> None:
    assert is_valid_verifier(verifier) is valid


def test_challenge_format() -> None:
    assert is_valid_challenge(RFC_CHALLENGE)
    assert not is_valid_challenge(RFC_CHALLENGE + "=")
    assert not is_valid_challenge(RFC_CHALLENGE[:-1])
    assert not is_valid_challenge("+" * 43)


@pytest.mark.smart("RFC7636-02")
def test_rfc7636_appendix_b_vector() -> None:
    assert s256(RFC_VERIFIER) == RFC_CHALLENGE
    assert verify_pkce(RFC_VERIFIER, RFC_CHALLENGE)
    assert not verify_pkce(RFC_VERIFIER[:-1] + "l", RFC_CHALLENGE)


@pytest.mark.smart("SMART-LAUNCH-05")
@pytest.mark.parametrize("method", ["plain", "s256", "S512", ""])
def test_only_s256(method: str) -> None:
    assert not verify_pkce(RFC_VERIFIER, RFC_VERIFIER, method)
    assert not verify_pkce(RFC_VERIFIER, RFC_CHALLENGE, method)


def test_invalid_verifier_never_matches() -> None:
    assert not verify_pkce("short", s256("short"))


def test_constant_time_comparison(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, str]] = []
    real = hmac.compare_digest

    def recording(a: str, b: str) -> bool:
        calls.append((a, b))
        return real(a, b)

    monkeypatch.setattr(hmac, "compare_digest", recording)
    assert verify_pkce(RFC_VERIFIER, RFC_CHALLENGE)
    assert calls == [(RFC_CHALLENGE, RFC_CHALLENGE)]
