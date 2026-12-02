# jsonschema ships incomplete type information.
# pyright: reportUnknownMemberType=false, reportArgumentType=false
"""SC-002: discovery documents validate against an independent schema.

The schema is written from the IG field table, and each fixture must also satisfy its IG
Capability Set composition (conformance.html).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import cast

import pytest
from jsonschema import Draft202012Validator

from fracm.discovery import build_smart_configuration
from tests.support.settings_factory import (
    CAPABILITY_SETS,
    capability_set,
    full_featured,
    with_optional_fields,
)

SCHEMA_PATH = Path(__file__).parent / "schemas" / "smart-configuration.schema.json"
SCHEMA = json.loads(SCHEMA_PATH.read_text())
VALIDATOR = Draft202012Validator(SCHEMA, format_checker=Draft202012Validator.FORMAT_CHECKER)

#: IG Capability Sets: each entry lists required capabilities, then "one of" groups.
COMPOSITION: dict[str, tuple[set[str], list[set[str]]]] = {
    "patient-standalone": (
        {"launch-standalone", "context-standalone-patient", "permission-patient"},
        [{"client-public", "client-confidential-symmetric"}],
    ),
    "patient-ehr": (
        {"launch-ehr", "context-ehr-patient", "permission-patient"},
        [{"client-public", "client-confidential-symmetric"}],
    ),
    "clinician-standalone": (
        {"launch-standalone", "permission-user", "permission-patient"},
        [{"client-public", "client-confidential-symmetric"}],
    ),
    "clinician-ehr": (
        {
            "launch-ehr",
            "context-ehr-patient",
            "context-ehr-encounter",
            "permission-user",
            "permission-patient",
        },
        [{"client-public", "client-confidential-symmetric"}],
    ),
    "backend-services": ({"client-confidential-asymmetric"}, []),
}


@pytest.mark.smart("SMART-CONF-16")
@pytest.mark.parametrize("name", sorted(CAPABILITY_SETS))
def test_capability_set_documents_validate(name: str) -> None:
    settings = capability_set(name)
    doc = build_smart_configuration(settings, settings.endpoints[0])
    VALIDATOR.validate(doc)
    caps = set(cast("list[str]", doc["capabilities"]))
    required, one_of = COMPOSITION[name]
    assert required <= caps
    assert all(group & caps for group in one_of)


def test_feature_rich_documents_validate() -> None:
    for settings in (full_featured(), with_optional_fields()):
        VALIDATOR.validate(build_smart_configuration(settings, settings.endpoints[0]))


@pytest.mark.parametrize(
    "mutation",
    [
        {"code_challenge_methods_supported": ["S256", "plain"]},
        {"token_endpoint": "http://auth.example.org/token"},
        {"capabilities": ["not-a-smart-capability"]},
        {"smart_app_state_endpoint": "https://x.example.org"},
        {"capabilities": ["sso-openid-connect", "client-public"], "issuer": None},
    ],
)
def test_schema_rejects_non_conformant_documents(mutation: dict[str, object]) -> None:
    settings = full_featured()
    doc: dict[str, object] = dict(build_smart_configuration(settings, settings.endpoints[0]))
    for key, value in mutation.items():
        if value is None:
            doc.pop(key)
        else:
            doc[key] = value
    assert list(VALIDATOR.iter_errors(doc))
