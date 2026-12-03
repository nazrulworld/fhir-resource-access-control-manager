from __future__ import annotations

import pytest

from fracm.config import UiSettings
from fracm.scopes import ParseOptions, parse_scopes
from fracm.ui import UiRuntime, describe_scopes


def english(text: str) -> str:
    return text


@pytest.mark.parametrize(
    ("scope", "text"),
    [
        ("patient/Observation.rs", "Read and search the patient's Observation records"),
        (
            "patient/*.cruds",
            "Create, read, update, delete and search all of the patient's health records",
        ),
        ("user/Patient.r", "Read Patient records you can access"),
        ("user/*.rs", "Read and search all health records you can access"),
        ("system/Group.rs", "Read and search Group records (system access)"),
        ("system/*.c", "Create all health records (system access)"),
        (
            "patient/Observation.rs?category=laboratory",
            "Read and search the patient's Observation records, limited to category=laboratory",
        ),
        ("openid", "Confirm who you are"),
        ("fhirUser", "Know which person you are in the health record system"),
        ("profile", "Read your basic profile"),
        ("launch", "Use the context of your current session in the health record system"),
        ("launch/patient", "Know which patient is selected"),
        ("launch/encounter", "Know which encounter is selected"),
        ("launch/practitioner", "Know which practitioner is selected"),
        (
            "offline_access",
            "Keep access when you are not using the application, until you revoke it",
        ),
        ("online_access", "Keep access while you stay signed in"),
        ("__custom", "Other access: __custom"),
        ("https://x.org/scope", "Other access: https://x.org/scope"),
        ("something", "Other access: something"),
    ],
)
def test_descriptions(scope: str, text: str) -> None:
    parsed = parse_scopes(scope, options=ParseOptions(validate_resource_types=False))
    [line] = describe_scopes(parsed, english)
    assert line.text == text
    assert line.scope == scope
    assert line.offline == (scope == "offline_access")


def test_canonical_order_and_translation() -> None:
    runtime = UiRuntime.load(UiSettings(locales=("en", "x_test")))
    lines = describe_scopes(
        parse_scopes("patient/*.rs openid launch/patient"),
        lambda text: runtime.gettext("x_test", text),
    )
    assert [line.scope for line in lines] == ["openid", "launch/patient", "patient/*.rs"]
    # Every word is translated; the first letter of the bracketed phrase cannot be capitalised.
    assert lines[2].text == "⟦⟦⟦read⟧ and ⟦search⟧⟧ all of the patient's health records⟧"
