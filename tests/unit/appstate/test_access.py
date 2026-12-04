"""App State access decisions (feature 006 data-model.md §5, FR-012-FR-015)."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from fracm.appstate import StateCode, StateCodeTrust, TrustContext
from fracm.appstate.access import Outcome, decide, request_context, subject_type
from fracm.context import LaunchContext
from fracm.guard import ValidatedToken
from fracm.scopes import Interaction, parse_scopes

R4 = "https://ehr.example.org/r4"
A = "https://a.example.org"
KEYS = StateCode(f"{A}/state", "keys")
CONFIG = StateCode(A, "hospital-config")
P, U, G = TrustContext.PATIENT, TrustContext.USER, TrustContext.GLOBAL
ORIGIN = (StateCodeTrust(None, A, None, frozenset({P, U})),)
ADMIN = (StateCodeTrust(A, None, "hospital-config", frozenset({G})),)


def token(
    scope: str = "patient/Basic.cruds user/Basic.cruds fhirUser",
    *,
    patient: str | None = "a",
    fhir_user: str | None = "Practitioner/b",
) -> ValidatedToken:
    return ValidatedToken(
        client_id="app-a",
        scopes=parse_scopes(scope),
        subject="alice",
        audience=R4,
        expires_at=datetime(2026, 12, 4, tzinfo=UTC),
        fhir_user=fhir_user,
        launch=LaunchContext(patient=patient),
    )


@pytest.mark.parametrize(
    ("tk", "subject", "context"),
    [
        (token(), None, G),
        (token(), f"{R4}/Patient/a", P),
        (token(), f"{R4}/Practitioner/b", U),
        (token(fhir_user=f"{R4}/Practitioner/b"), f"{R4}/Practitioner/b", U),
        (token(), f"{R4}/Patient/c", None),
        (token(), "https://other.example.org/r4/Patient/a", None),
        (token(), "Patient/a", None),
        (token(patient=None), f"{R4}/Patient/a", None),
        (token(fhir_user=None), f"{R4}/Practitioner/b", None),
        (token(fhir_user="Patient/a"), f"{R4}/Patient/a", P),
        (token(patient=None, fhir_user="Patient/a"), f"{R4}/Patient/a", U),
    ],
)
def test_request_context(
    tk: ValidatedToken, subject: str | None, context: TrustContext | None
) -> None:
    assert request_context(tk, subject) is context


@pytest.mark.parametrize(
    ("subject", "kind"),
    [
        (None, None),
        (f"{R4}/Patient/a", "Patient"),
        (f"{R4}/Practitioner/b/", "Practitioner"),
        ("x", None),
    ],
)
def test_subject_type(subject: str | None, kind: str | None) -> None:
    assert subject_type(subject) == kind


@pytest.mark.smart("SMART-APPSTATE-14")
@pytest.mark.smart("SMART-APPSTATE-15")
@pytest.mark.parametrize(
    ("tk", "code", "subject", "trust", "outcome"),
    [
        (token(), KEYS, f"{R4}/Patient/a", ORIGIN, Outcome.ALLOWED),
        (token(), KEYS, f"{R4}/Practitioner/b", ORIGIN, Outcome.ALLOWED),
        (token(), KEYS, f"{R4}/Patient/c", ORIGIN, Outcome.UNREACHABLE),
        (token(), KEYS, None, ORIGIN, Outcome.UNREACHABLE),  # the default never covers global
        (
            token(),
            StateCode("https://b.example.org", "keys"),
            f"{R4}/Patient/a",
            ORIGIN,
            Outcome.UNREACHABLE,
        ),
        (token(), KEYS, f"{R4}/Patient/a", (), Outcome.UNREACHABLE),
        (token(), CONFIG, None, ADMIN, Outcome.ALLOWED),
        (token(), KEYS, None, ADMIN, Outcome.UNREACHABLE),
        (token(patient=None), KEYS, f"{R4}/Patient/a", ORIGIN, Outcome.UNREACHABLE),
    ],
)
def test_context_and_trust(
    tk: ValidatedToken,
    code: StateCode,
    subject: str | None,
    trust: tuple[StateCodeTrust, ...],
    outcome: Outcome,
) -> None:
    result = decide(tk, interaction=Interaction.CREATE, code=code, subject=subject, trust=trust)
    assert result.outcome is outcome
    assert result.needed_scope is None


@pytest.mark.parametrize(
    ("scope", "interaction", "subject", "outcome", "needed"),
    [
        ("patient/Basic.c", Interaction.CREATE, "Patient/a", Outcome.ALLOWED, None),
        ("patient/*.cruds", Interaction.DELETE, "Patient/a", Outcome.ALLOWED, None),
        ("patient/Basic.write", Interaction.UPDATE, "Patient/a", Outcome.ALLOWED, None),
        ("patient/Basic.read", Interaction.SEARCH_TYPE, "Patient/a", Outcome.ALLOWED, None),
        (
            f"patient/Basic.s?code={KEYS}",
            Interaction.SEARCH_TYPE,
            "Patient/a",
            Outcome.ALLOWED,
            None,
        ),
        (
            f"patient/Basic.s?code={KEYS}",
            Interaction.CREATE,
            "Patient/a",
            Outcome.INSUFFICIENT_SCOPE,
            f"patient/Basic.c?code={KEYS}",
        ),
        (
            f"patient/Basic.s?code={A}/state|other",
            Interaction.SEARCH_TYPE,
            "Patient/a",
            Outcome.INSUFFICIENT_SCOPE,
            f"patient/Basic.s?code={KEYS}",
        ),
        (
            "patient/Basic.s?code=x&category=y",
            Interaction.SEARCH_TYPE,
            "Patient/a",
            Outcome.INSUFFICIENT_SCOPE,
            f"patient/Basic.s?code={KEYS}",
        ),
        (
            "patient/Basic.cruds",
            Interaction.UPDATE,
            "Practitioner/b",
            Outcome.INSUFFICIENT_SCOPE,
            f"user/Basic.u?code={KEYS}",
        ),
        ("user/Basic.d", Interaction.DELETE, "Practitioner/b", Outcome.ALLOWED, None),
        (
            "user/Basic.cruds",
            Interaction.CREATE,
            "Patient/a",
            Outcome.INSUFFICIENT_SCOPE,
            f"patient/Basic.c?code={KEYS}",
        ),
        (
            "system/Basic.cruds",
            Interaction.CREATE,
            "Patient/a",
            Outcome.INSUFFICIENT_SCOPE,
            f"patient/Basic.c?code={KEYS}",
        ),
    ],
)
def test_scopes(
    scope: str, interaction: Interaction, subject: str, outcome: Outcome, needed: str | None
) -> None:
    result = decide(
        token(f"{scope} fhirUser"),
        interaction=interaction,
        code=KEYS,
        subject=f"{R4}/{subject}",
        trust=ORIGIN,
    )
    assert (result.outcome, result.needed_scope) == (outcome, needed)
    assert result.allowed is (outcome is Outcome.ALLOWED)


def test_global_state_uses_user_scopes() -> None:
    allowed = decide(
        token("user/Basic.s"),
        interaction=Interaction.SEARCH_TYPE,
        code=CONFIG,
        subject=None,
        trust=ADMIN,
    )
    assert allowed.allowed
    refused = decide(
        token("patient/Basic.s"),
        interaction=Interaction.SEARCH_TYPE,
        code=CONFIG,
        subject=None,
        trust=ADMIN,
    )
    assert refused.needed_scope == f"user/Basic.s?code={CONFIG}"
