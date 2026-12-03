"""The resource-server guard: SMART token and scope enforcement for FHIR servers (feature 005).

The guard is embedded in the integrator's FHIR application as a raw ASGI middleware. It
validates bearer tokens, decides each FHIR request from the granted scopes and launch context,
narrows searches, and hands what needs stored data to the FHIR server as required constraints.
"""

from fracm.guard.asgi import GuardMiddleware
from fracm.guard.context import (
    SCOPE_KEY,
    AccessContext,
    EnforcementCapabilities,
    GuardNotRun,
    PatientMembership,
    RequiredConstraint,
    SearchConstraint,
    access_context,
)
from fracm.guard.decision import Allow, Guard, GuardDecision, HttpRequest, Refuse
from fracm.guard.events import GuardEvent, GuardEventListener, GuardEventType
from fracm.guard.policies import (
    AllowAll,
    OperationPolicy,
    PolicyDecision,
    RefuseAll,
    SharedResourcePolicy,
    UserAccessPolicy,
)
from fracm.guard.request import FhirRequest, MalformedRequest, RequestParser, parse_fhir_request
from fracm.guard.validation import (
    AuthorizationServerUnavailable,
    InProcessValidator,
    IntrospectionValidator,
    LocalJwtValidator,
    TokenRejected,
    TokenValidator,
    ValidatedToken,
)

__all__ = [
    "SCOPE_KEY",
    "AccessContext",
    "Allow",
    "AllowAll",
    "AuthorizationServerUnavailable",
    "EnforcementCapabilities",
    "FhirRequest",
    "Guard",
    "GuardDecision",
    "GuardEvent",
    "GuardEventListener",
    "GuardEventType",
    "GuardMiddleware",
    "GuardNotRun",
    "HttpRequest",
    "InProcessValidator",
    "IntrospectionValidator",
    "LocalJwtValidator",
    "MalformedRequest",
    "OperationPolicy",
    "PatientMembership",
    "PolicyDecision",
    "Refuse",
    "RefuseAll",
    "RequestParser",
    "RequiredConstraint",
    "SearchConstraint",
    "SharedResourcePolicy",
    "TokenRejected",
    "TokenValidator",
    "UserAccessPolicy",
    "ValidatedToken",
    "access_context",
    "parse_fhir_request",
]
