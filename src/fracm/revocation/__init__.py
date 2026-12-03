"""Token revocation: by clients (RFC 7009) and by administrators (bulk, FR-018a).

:class:`RevocationService` and :class:`GrantAdministration` are framework-free;
``revocation_router`` (in :mod:`fracm.revocation.router`) mounts the RFC 7009 endpoint, and
:func:`fracm.admin.admin_router` mounts the administrative routes.
"""

from fracm.revocation.errors import GrantNotFound, InvalidGrantFilter
from fracm.revocation.grants import GrantAdministration, GrantFilter, GrantKind, GrantView
from fracm.revocation.service import RevocationService

__all__ = [
    "GrantAdministration",
    "GrantFilter",
    "GrantKind",
    "GrantNotFound",
    "GrantView",
    "InvalidGrantFilter",
    "RevocationService",
]
