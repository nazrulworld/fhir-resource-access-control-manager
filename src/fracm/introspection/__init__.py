"""Token introspection for registered resource servers (RFC 7662; token-introspection.html).

:class:`IntrospectionService` is framework-free; ``introspection_router`` (in
:mod:`fracm.introspection.router`) mounts it as an endpoint.
"""

from fracm.introspection.result import INACTIVE, INACTIVE_BODY, IntrospectionResult
from fracm.introspection.service import IntrospectionService

__all__ = ["INACTIVE", "INACTIVE_BODY", "IntrospectionResult", "IntrospectionService"]
