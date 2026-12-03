"""Responses the guard produces: OperationOutcome bodies and RFC 6750 challenges (research R5).

Diagnostics are fixed texts. They never contain the token, never name the failed check, and
never say whether a resource exists.
"""

from __future__ import annotations

import json
from enum import StrEnum
from typing import Final

__all__ = [
    "FHIR_JSON",
    "IssueCode",
    "ReasonCode",
    "bearer_challenge",
    "operation_outcome",
]

FHIR_JSON: Final = "application/fhir+json"


class IssueCode(StrEnum):
    """``OperationOutcome.issue.code`` values used by the guard."""

    LOGIN = "login"
    SECURITY = "security"
    FORBIDDEN = "forbidden"
    INVALID = "invalid"
    TOO_LONG = "too-long"
    TRANSIENT = "transient"
    EXCEPTION = "exception"


class ReasonCode(StrEnum):
    """Why the guard refused a request. Used in events only, never in response bodies."""

    NO_TOKEN = "no-token"
    INVALID_TOKEN = "invalid-token"
    WRONG_AUDIENCE = "wrong-audience"
    INSUFFICIENT_SCOPE = "insufficient-scope"
    OTHER_PATIENT = "other-patient"
    NO_PATIENT_CONTEXT = "no-patient-context"
    UNSUPPORTED_CONSTRAINT = "unsupported-constraint"
    POLICY = "policy"
    MALFORMED = "malformed"
    TOO_LARGE = "too-large"
    UNAVAILABLE = "unavailable"
    CONSTRAINT_NOT_APPLIED = "constraint-not-applied"


DIAGNOSTICS: Final[dict[IssueCode, str]] = {
    IssueCode.LOGIN: "Authentication is required.",
    IssueCode.SECURITY: "The access token is not valid for this server.",
    IssueCode.FORBIDDEN: "The access token does not permit this request.",
    IssueCode.INVALID: "The request is not a valid FHIR request.",
    IssueCode.TOO_LONG: "The request body is too large.",
    IssueCode.TRANSIENT: "The authorization server is unavailable; retry later.",
    IssueCode.EXCEPTION: "The server could not complete the request.",
}
"""The only texts the guard puts in ``OperationOutcome.issue.diagnostics``."""

_SEVERITY: Final = {IssueCode.TRANSIENT: "error", IssueCode.EXCEPTION: "fatal"}


def operation_outcome(code: IssueCode) -> bytes:
    """Return a FHIR ``OperationOutcome`` (``application/fhir+json``) with the fixed text."""
    body = {
        "resourceType": "OperationOutcome",
        "issue": [
            {
                "severity": _SEVERITY.get(code, "error"),
                "code": code.value,
                "diagnostics": DIAGNOSTICS[code],
            }
        ],
    }
    return json.dumps(body, separators=(",", ":")).encode()


def _quoted(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def bearer_challenge(realm: str, *, error: str | None = None, scope: str | None = None) -> str:
    """Return a ``WWW-Authenticate`` value for the Bearer scheme (RFC 6750 §3).

    Without credentials no ``error`` is given (RFC 6750 §3.1).
    """
    parts = [f"realm={_quoted(realm)}"]
    if error is not None:
        parts.append(f"error={_quoted(error)}")
    if scope is not None:
        parts.append(f"scope={_quoted(scope)}")
    return "Bearer " + ", ".join(parts)
