from __future__ import annotations

import pytest
from pydantic import ValidationError

from fracm.authz import FhirContextItem, LaunchContext, RequestContext


@pytest.mark.smart("SMART-LAUNCH-11")
def test_fhir_context_item_rules() -> None:
    assert FhirContextItem(reference="Appointment/123").to_json() == {
        "reference": "Appointment/123"
    }
    FhirContextItem(canonical="https://x.org/Questionnaire/q|1", type="Questionnaire")
    FhirContextItem(identifier={"system": "urn:x", "value": "1"}, role="https://example.org/r")
    for kwargs in (
        {},
        {"reference": "appointment/1"},
        {"reference": "https://x.org/Appointment/1"},
        {"reference": "Appointment/1", "role": ""},
        {"reference": "Appointment/1", "role": "relative-role"},
    ):
        with pytest.raises(ValidationError):
            FhirContextItem.model_validate(kwargs)


@pytest.mark.smart("SMART-LAUNCH-10")
def test_launch_context_token_response() -> None:
    context = LaunchContext.model_validate(
        {
            "patient": "123",
            "encounter": "456",
            "fhirContext": [{"reference": "Appointment/789"}],
            "need_patient_banner": False,
            "smart_style_url": "https://ehr.example.org/style.json",
            "intent": "reconcile",
            "tenant": "org-1",
            "extensions": {"__dark": True, "https://x.org/e": 1},
        }
    )
    assert context.to_token_response() == {
        "patient": "123",
        "encounter": "456",
        "fhirContext": [{"reference": "Appointment/789"}],
        "need_patient_banner": False,
        "smart_style_url": "https://ehr.example.org/style.json",
        "intent": "reconcile",
        "tenant": "org-1",
        "__dark": True,
        "https://x.org/e": 1,
    }
    assert LaunchContext().to_token_response() == {}
    assert LaunchContext.model_validate(context.to_json()) == context
    assert LaunchContext().with_patient("9").patient == "9"


@pytest.mark.parametrize(
    "data",
    [
        {"smart_style_url": "http://x.org/s.json"},
        {"intent": "x" * 257},
        {"tenant": "x" * 257},
        {"extensions": {"plain": 1}},
    ],
)
def test_launch_context_rejects(data: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        LaunchContext.model_validate(data)


def test_request_context() -> None:
    ctx = RequestContext(
        base_url="https://auth.example.org",
        cookies={"a": "1"},
        headers={"Accept-Language": "da, en;q=0.8"},
        remote_addr="10.0.0.1",
    )
    assert ctx.header("ACCEPT-LANGUAGE") == "da, en;q=0.8"
    assert ctx.accept_language == "da, en;q=0.8"
    assert ctx.cookie("a") == "1"
    assert ctx.cookie("missing") is None
    assert RequestContext(base_url="https://a").form == {}
