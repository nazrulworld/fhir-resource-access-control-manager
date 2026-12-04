"""Which state codes an app may reach, **experimental** (feature 006 FR-012, research R5).

The client registry holds an administrator-set list; when it is empty the app is trusted with
the codes of its own verified origin, for patient and user state only (app-state.html recommends
"the ``system`` matches the app's verified origin").
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from fracm.appstate.model import StateCodeTrust, TrustContext, origin_of

if TYPE_CHECKING:
    from fracm.clients.model import Client

__all__ = ["effective_trust", "verified_origin"]

_DEFAULT_CONTEXTS = frozenset({TrustContext.PATIENT, TrustContext.USER})


def verified_origin(client: Client) -> str | None:
    """Return the app's single verified origin, **experimental**, or None.

    It is the origin shared by every registered redirect URI, or for a backend service without
    redirect URIs the origin of its key set URL. Several origins, or none, give None.
    """
    uris = client.redirect_uris or ((client.jwks_uri,) if client.jwks_uri else ())
    origins = {origin_of(uri) for uri in uris}
    if len(origins) != 1:
        return None
    return origins.pop()


def effective_trust(client: Client) -> tuple[StateCodeTrust, ...]:
    """Return the state codes ``client`` may reach, **experimental** (data-model.md §3).

    The administrator-set ``app_state_trust`` when non-empty; otherwise every code whose system
    has the app's verified origin, for ``patient`` and ``user`` state, never ``global``.
    """
    if client.app_state_trust:
        return client.app_state_trust
    origin = verified_origin(client)
    if origin is None:
        return ()
    return (StateCodeTrust(None, origin, None, _DEFAULT_CONTEXTS),)
