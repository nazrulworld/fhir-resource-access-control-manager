from __future__ import annotations

from datetime import timedelta

import pytest

from fracm.clients import ClientType
from fracm.config import OPEN_PROFILE, PolicyProfile
from fracm.oauth import GrantType
from fracm.registration import RegistrationError, apply_profile, strictest
from fracm.scopes import parse_scopes
from tests.support.clients import R4, R5, public_draft


def test_open_profile_narrows_scopes_and_rejects_symmetric() -> None:
    draft = apply_profile(public_draft(scope="user/*.cruds patient/*.cruds openid"), OPEN_PROFILE)
    assert draft.scope == "openid patient/*.rs"
    with pytest.raises(RegistrationError) as info:
        apply_profile(public_draft(client_type=ClientType.CONFIDENTIAL_SYMMETRIC), OPEN_PROFILE)
    assert info.value.code == "invalid_client_metadata"
    assert info.value.status == 400


def test_invalid_scopes_are_left_for_validation() -> None:
    assert apply_profile(public_draft(scope="patient/X.sr"), OPEN_PROFILE).scope == "patient/X.sr"


def test_grant_filtering_defaults_and_required() -> None:
    profile = PolicyProfile(
        grant_types=frozenset({GrantType.AUTHORIZATION_CODE}),
        defaults={
            "client_name": "Default",
            "policy_uri": "https://p.example.org",
            "grant_types": ["authorization_code"],
        },
        require=frozenset({"client_name", "policy_uri"}),
    )
    draft = apply_profile(
        public_draft(client_name=None, grant_types=("authorization_code", "refresh_token")), profile
    )
    assert draft.grant_types == ("authorization_code",)
    assert draft.client_name == "Default"
    assert draft.metadata["policy_uri"] == "https://p.example.org"
    with pytest.raises(RegistrationError, match="missing required metadata: tos_uri"):
        apply_profile(public_draft(), PolicyProfile(require=frozenset({"tos_uri"})))
    with pytest.raises(RegistrationError, match="grant types"):
        apply_profile(
            public_draft(grant_types=("refresh_token",)),
            PolicyProfile(grant_types=frozenset({GrantType.AUTHORIZATION_CODE})),
        )


def test_audience_ceiling() -> None:
    profile = PolicyProfile(audience_ceiling=frozenset({R4}))
    assert apply_profile(public_draft(), profile).allowed_audiences == (R4,)
    assert apply_profile(
        public_draft(allowed_audiences=(R4 + "/", R5)), profile
    ).allowed_audiences == (R4,)
    with pytest.raises(RegistrationError, match="audiences"):
        apply_profile(public_draft(allowed_audiences=(R5,)), profile)
    assert apply_profile(
        public_draft(allowed_audiences=(R5,)), PolicyProfile()
    ).allowed_audiences == (R5,)


def test_strictest() -> None:
    a = PolicyProfile(
        client_types=frozenset({ClientType.PUBLIC, ClientType.CONFIDENTIAL_SYMMETRIC}),
        scope_ceiling=parse_scopes("patient/*.rs openid"),
        audience_ceiling=frozenset({R4, R5}),
        secret_lifetime=timedelta(days=30),
        require=frozenset({"client_name"}),
        defaults={"x": 1},
    )
    b = PolicyProfile(
        client_types=frozenset({ClientType.PUBLIC}),
        scope_ceiling=parse_scopes("patient/Observation.cruds"),
        audience_ceiling=frozenset({R4}),
        secret_lifetime=timedelta(days=1),
        defaults={"x": 2, "y": 3},
    )
    joint = strictest(a, b)
    assert joint.client_types == {ClientType.PUBLIC}
    assert joint.scope_ceiling is not None
    assert [str(s) for s in joint.scope_ceiling] == ["patient/Observation.rs"]
    assert joint.audience_ceiling == frozenset({R4})
    assert joint.secret_lifetime == timedelta(days=1)
    assert joint.require == {"client_name"}
    assert joint.defaults == {"x": 1, "y": 3}
    loose = strictest(PolicyProfile(), b)
    assert loose.scope_ceiling == b.scope_ceiling
    assert loose.audience_ceiling == b.audience_ceiling
    assert strictest(b, PolicyProfile()).secret_lifetime == timedelta(days=1)
    assert strictest(PolicyProfile(), PolicyProfile()).secret_lifetime is None
