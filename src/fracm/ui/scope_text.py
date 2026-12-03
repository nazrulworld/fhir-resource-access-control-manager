"""Plain-language, translated descriptions of scopes for the consent page (research R12)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

from fracm.i18n import N_
from fracm.scopes import (
    CustomScope,
    IdentityScope,
    IdentityScopeName,
    LaunchScope,
    Permission,
    RefreshScope,
    RefreshScopeName,
    ResourceScope,
    ScopeContext,
)
from fracm.scopes.render import sort_key

if TYPE_CHECKING:
    from collections.abc import Callable

    from fracm.scopes import Scope, ScopeSet

__all__ = ["ScopeDescription", "describe_scopes"]

_ACTIONS: Final = (
    (Permission.C, N_("create")),
    (Permission.R, N_("read")),
    (Permission.U, N_("update")),
    (Permission.D, N_("delete")),
    (Permission.S, N_("search")),
)
_RESOURCE: Final = {
    (ScopeContext.PATIENT, False): N_("%(actions)s the patient's %(type)s records"),
    (ScopeContext.PATIENT, True): N_("%(actions)s all of the patient's health records"),
    (ScopeContext.USER, False): N_("%(actions)s %(type)s records you can access"),
    (ScopeContext.USER, True): N_("%(actions)s all health records you can access"),
    (ScopeContext.SYSTEM, False): N_("%(actions)s %(type)s records (system access)"),
    (ScopeContext.SYSTEM, True): N_("%(actions)s all health records (system access)"),
}
_IDENTITY: Final = {
    IdentityScopeName.OPENID: N_("Confirm who you are"),
    IdentityScopeName.FHIR_USER: N_("Know which person you are in the health record system"),
    IdentityScopeName.PROFILE: N_("Read your basic profile"),
}
_REFRESH: Final = {
    RefreshScopeName.OFFLINE: N_(
        "Keep access when you are not using the application, until you revoke it"
    ),
    RefreshScopeName.ONLINE: N_("Keep access while you stay signed in"),
}
_LAUNCH_EHR: Final = N_("Use the context of your current session in the health record system")
_LAUNCH_TYPE: Final = {
    "patient": N_("Know which patient is selected"),
    "encounter": N_("Know which encounter is selected"),
}
_LAUNCH_OTHER: Final = N_("Know which %(type)s is selected")
_CONSTRAINED: Final = N_("%(text)s, limited to %(constraints)s")
_OTHER: Final = N_("Other access: %(scope)s")


@dataclass(frozen=True, slots=True)
class ScopeDescription:
    """One consent line: the scope token and its translated description."""

    scope: str
    text: str
    offline: bool = False


def _actions(permissions: Permission, gettext: Callable[[str], str]) -> str:
    words = [gettext(word) for flag, word in _ACTIONS if flag in permissions]
    if len(words) > 1:
        text = gettext(N_("%(first)s and %(last)s")) % {
            "first": ", ".join(words[:-1]),
            "last": words[-1],
        }
    else:
        text = words[0]
    return text[:1].upper() + text[1:]


def _describe(scope: Scope, gettext: Callable[[str], str]) -> str:
    if isinstance(scope, ResourceScope):
        wildcard = scope.resource_type == "*"
        text = gettext(_RESOURCE[scope.context, wildcard]) % {
            "actions": _actions(scope.permissions, gettext),
            "type": scope.resource_type,
        }
        if scope.constraints:
            listed = ", ".join(sorted(str(c) for c in scope.constraints))
            text = gettext(_CONSTRAINED) % {"text": text, "constraints": listed}
        return text
    if isinstance(scope, IdentityScope):
        return gettext(_IDENTITY[scope.name])
    if isinstance(scope, RefreshScope):
        return gettext(_REFRESH[scope.name])
    if isinstance(scope, LaunchScope):
        if scope.context_type is None:
            return gettext(_LAUNCH_EHR)
        known = _LAUNCH_TYPE.get(scope.context_type)
        if known is not None:
            return gettext(known)
        return gettext(_LAUNCH_OTHER) % {"type": scope.context_type}
    shown = scope.value if isinstance(scope, CustomScope) else str(scope)
    return gettext(_OTHER) % {"scope": shown}


def describe_scopes(scopes: ScopeSet, gettext: Callable[[str], str]) -> list[ScopeDescription]:
    """Return one translated line per scope, in canonical order.

    Args:
        scopes: The scopes to describe.
        gettext: The translation function of the user's locale (``UiRuntime.gettext``).
    """
    return [
        ScopeDescription(
            str(scope),
            _describe(scope, gettext),
            offline=isinstance(scope, RefreshScope) and scope.name is RefreshScopeName.OFFLINE,
        )
        for scope in sorted(scopes, key=sort_key)
    ]
