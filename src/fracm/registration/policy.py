"""Policy profiles: authorize, narrow and default dynamic registrations (FR-025)."""

from __future__ import annotations

from dataclasses import fields, replace
from typing import TYPE_CHECKING

from fracm.config import PolicyProfile, normalize_base_url
from fracm.registration.errors import RegistrationError, RegistrationErrorCode
from fracm.scopes import ParseOptions, negotiate, parse_scopes, render_scopes

if TYPE_CHECKING:
    from fracm.clients import ClientDraft
    from fracm.scopes import ScopeSet

__all__ = ["apply_profile", "strictest"]

_LAX = ParseOptions(validate_resource_types=False)


def _invalid(message: str) -> RegistrationError:
    return RegistrationError(RegistrationErrorCode.INVALID_CLIENT_METADATA, message)


def _present(draft: ClientDraft, name: str) -> bool:
    if name in {f.name for f in fields(draft)}:
        return getattr(draft, name) not in (None, "", ())
    return name in draft.metadata


def _with_defaults(draft: ClientDraft, profile: PolicyProfile) -> ClientDraft:
    names = {f.name for f in fields(draft)}
    changes: dict[str, object] = {}
    metadata = dict(draft.metadata)
    for key, value in profile.defaults.items():
        if _present(draft, key):
            continue
        if key in names:
            changes[key] = tuple(value) if isinstance(value, list) else value
        else:
            metadata[key] = value
    return replace(draft, metadata=metadata, **changes)  # type: ignore[arg-type]


def _narrow_scope(scope: str, ceiling: ScopeSet | None) -> str:
    if ceiling is None:
        return scope
    parsed = parse_scopes(scope, options=_LAX)
    if parsed.errors:
        return scope  # left unchanged; client validation reports the invalid tokens
    return negotiate(parsed, allowed=ceiling).scope_string


def apply_profile(draft: ClientDraft, profile: PolicyProfile) -> ClientDraft:
    """Return ``draft`` narrowed and defaulted by ``profile``.

    - Defaults fill fields that are absent.
    - Required fields must then be present.
    - The client type must be allowed.
    - Grant types outside the profile are removed (at least one must remain).
    - Scopes are narrowed to the ceiling using :func:`fracm.scopes.negotiate`.
    - Audiences are limited to the ceiling.

    Raises:
        RegistrationError: ``invalid_client_metadata`` if the draft cannot be accommodated.
    """
    draft = _with_defaults(draft, profile)
    missing = sorted(name for name in profile.require if not _present(draft, name))
    if missing:
        raise _invalid(f"missing required metadata: {', '.join(missing)}")
    if draft.client_type not in profile.client_types:
        raise _invalid(f"{draft.client_type} clients may not register here")
    allowed_grants = {str(g) for g in profile.grant_types}
    grants = tuple(g for g in draft.grant_types if g in allowed_grants)
    if draft.grant_types and not grants:
        raise _invalid("none of the requested grant types are permitted")
    audiences = tuple(normalize_base_url(a) for a in draft.allowed_audiences)
    if profile.audience_ceiling is not None:
        if not audiences:
            audiences = tuple(sorted(profile.audience_ceiling))
        else:
            audiences = tuple(a for a in audiences if a in profile.audience_ceiling)
            if not audiences:
                raise _invalid("none of the requested FHIR audiences are permitted")
    return replace(
        draft,
        grant_types=grants,
        scope=_narrow_scope(draft.scope, profile.scope_ceiling),
        allowed_audiences=audiences,
    )


def strictest(a: PolicyProfile, b: PolicyProfile) -> PolicyProfile:
    """Return a profile that permits only what both ``a`` and ``b`` permit."""
    if a.scope_ceiling is not None and b.scope_ceiling is not None:
        joint = negotiate(a.scope_ceiling, allowed=b.scope_ceiling).granted
        scope_ceiling: ScopeSet | None = parse_scopes(render_scopes(joint), options=_LAX)
    else:
        scope_ceiling = a.scope_ceiling if a.scope_ceiling is not None else b.scope_ceiling
    if a.audience_ceiling is not None and b.audience_ceiling is not None:
        audience_ceiling: frozenset[str] | None = a.audience_ceiling & b.audience_ceiling
    else:
        audience_ceiling = (
            a.audience_ceiling if a.audience_ceiling is not None else b.audience_ceiling
        )
    lifetimes = [x for x in (a.secret_lifetime, b.secret_lifetime) if x is not None]
    return PolicyProfile(
        client_types=a.client_types & b.client_types,
        grant_types=a.grant_types & b.grant_types,
        scope_ceiling=scope_ceiling,
        audience_ceiling=audience_ceiling,
        secret_lifetime=min(lifetimes) if lifetimes else None,
        require=a.require | b.require,
        defaults={**b.defaults, **a.defaults},
    )
