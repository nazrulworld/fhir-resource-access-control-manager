from __future__ import annotations

from fracm.scopes import (
    IdentityScope,
    IdentityScopeName,
    IssueSeverity,
    LaunchScope,
    Permission,
    ReasonCode,
    RefreshScope,
    RefreshScopeName,
    ResourceScope,
    ScopeContext,
    ScopeIssue,
    ScopeSet,
    ScopeSyntax,
)

P, U = ScopeContext.PATIENT, ScopeContext.USER
OBS = ResourceScope(P, "Observation", Permission.R | Permission.S)
USER_OBS = ResourceScope(U, "Observation", Permission.R)
OPENID = IdentityScope(IdentityScopeName.OPENID)
OFFLINE = RefreshScope(RefreshScopeName.OFFLINE)
LAUNCH_PATIENT = LaunchScope("patient")


def test_of_and_container_protocol() -> None:
    s = ScopeSet.of(OBS, OPENID, OBS)
    assert len(s) == 2
    assert OBS in s
    assert set(s) == {OBS, OPENID}
    assert s.requested_syntax is ScopeSyntax.V2


def test_requested_syntax() -> None:
    v1 = ResourceScope(P, "Patient", Permission.R | Permission.S, syntax=ScopeSyntax.V1)
    assert ScopeSet.of(OBS, v1).requested_syntax is ScopeSyntax.V1
    assert ScopeSet.of(OPENID).requested_syntax is None


def test_accessors() -> None:
    s = ScopeSet.of(OBS, USER_OBS, OPENID, OFFLINE, LAUNCH_PATIENT)
    assert set(s.resource_scopes()) == {OBS, USER_OBS}
    assert s.resource_scopes(U) == (USER_OBS,)
    assert s.launch_scopes() == (LAUNCH_PATIENT,)
    assert s.has_identity(IdentityScopeName.OPENID)
    assert not s.has_identity(IdentityScopeName.FHIR_USER)
    assert s.has_refresh(RefreshScopeName.OFFLINE)
    assert not s.has_refresh(RefreshScopeName.ONLINE)


def test_errors_warnings_and_equality_ignore_issues() -> None:
    err = ScopeIssue("x", ReasonCode.UNRECOGNIZED_SCOPE, IssueSeverity.ERROR, "e")
    warn = ScopeIssue("", ReasonCode.NON_SPACE_SEPARATOR, IssueSeverity.WARNING, "w")
    s = ScopeSet(frozenset({OBS}), (err, warn))
    assert s.errors == (err,)
    assert s.warnings == (warn,)
    assert s == ScopeSet.of(OBS)


def test_union() -> None:
    warn = ScopeIssue("", ReasonCode.NON_SPACE_SEPARATOR, IssueSeverity.WARNING, "w")
    merged = ScopeSet(frozenset({OBS}), (warn,)).union(ScopeSet.of(OPENID))
    assert merged == ScopeSet.of(OBS, OPENID)
    assert merged.issues == (warn,)


def test_covers() -> None:
    wide = ScopeSet.of(ResourceScope(P, "*", Permission.from_letters("rs")), OPENID)
    assert wide.covers(ScopeSet.of(OBS))
    assert wide.covers(ScopeSet.of(OBS, OPENID))
    assert not wide.covers(ScopeSet.of(USER_OBS))
    assert not wide.covers(ScopeSet.of(OFFLINE))
    assert wide.covers(ScopeSet())
    other_type = ScopeSet.of(ResourceScope(P, "Patient", Permission.from_letters("rs")))
    assert not other_type.covers(ScopeSet.of(OBS))
