from __future__ import annotations

import pytest

from fracm.scopes import ScopeSyntax, parse_scopes, render_scopes

SMART = "http://smarthealthit.org/fhir/scopes/"
OIDC = "http://openid.net/specs/openid-connect-core-1_0#"


@pytest.mark.smart("SMART-SCOPES-20")
def test_story4_scenario4() -> None:
    assert render_scopes(parse_scopes("patient/*.r openid"), uri=True) == (
        f"{OIDC}openid {SMART}patient/*.r"
    )


def test_every_kind_in_uri_form() -> None:
    scopes = parse_scopes(
        "launch launch/patient fhirUser openid offline_access __x email patient/Observation.read"
    )
    rendered = render_scopes(scopes, uri=True, syntax=ScopeSyntax.V1)
    assert rendered == (
        f"{OIDC}openid {OIDC}fhirUser {SMART}launch {SMART}launch/patient offline_access "
        f"{SMART}patient/Observation.read __x email"
    )


def test_uri_output_round_trips() -> None:
    scopes = parse_scopes(
        "launch/relatedperson?role=urn:x:y openid patient/Observation.rs?category=a%26b"
    )
    assert parse_scopes(render_scopes(scopes, uri=True)) == scopes
