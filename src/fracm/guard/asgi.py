"""The guard as raw ASGI middleware (FR-021; research R2).

It covers whole FHIR base paths, so a forgotten route cannot be left unprotected. It imports no
web framework, so it works with FastAPI, Starlette or any ASGI FHIR server:

.. code-block:: python

    app = GuardMiddleware(fhir_app, guard=guard, capabilities=EnforcementCapabilities(True, True))
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Final, cast

from fracm.guard.context import SCOPE_KEY, AccessContext, EnforcementCapabilities
from fracm.guard.decision import Allow, HttpRequest, Refuse
from fracm.guard.errors import FHIR_JSON, IssueCode, ReasonCode, operation_outcome
from fracm.guard.types import request_path

if TYPE_CHECKING:
    from fracm.guard.decision import Guard
    from fracm.guard.types import ASGIApp, Message, Receive, Scope, Send

__all__ = ["GuardMiddleware"]

_BODY_METHODS: Final = frozenset({"POST", "PUT", "PATCH"})


class _TooLarge(Exception):
    pass


async def _read_body(receive: Receive, limit: int) -> bytes:
    body = b""
    while True:
        message = await receive()
        body += cast("bytes", message.get("body", b""))
        if len(body) > limit:
            raise _TooLarge
        if not message.get("more_body"):
            return body


async def _respond(send: Send, refusal: Refuse) -> None:
    headers = [(b"content-type", FHIR_JSON.encode()), (b"cache-control", b"no-store")]
    if refusal.challenge is not None:
        headers.append((b"www-authenticate", refusal.challenge.encode()))
    if refusal.retry_after is not None:
        headers.append((b"retry-after", str(refusal.retry_after).encode()))
    await send({"type": "http.response.start", "status": refusal.status, "headers": headers})
    await send({"type": "http.response.body", "body": operation_outcome(refusal.issue)})


def _replay(body: bytes, receive: Receive) -> Receive:
    sent = False

    async def replay() -> Message:
        nonlocal sent
        if sent:
            return await receive()
        sent = True
        return {"type": "http.request", "body": body, "more_body": False}

    return replay


class GuardMiddleware:
    """Enforces the guard in front of an ASGI FHIR application.

    Args:
        app: The FHIR application.
        guard: The decision core.
        capabilities: The kinds of required constraints ``app`` enforces (FR-016). Requests
            needing an undeclared kind are refused.
    """

    def __init__(
        self,
        app: ASGIApp,
        *,
        guard: Guard,
        capabilities: EnforcementCapabilities | None = None,
    ) -> None:
        self.app = app
        self.guard = guard
        self.capabilities = capabilities or EnforcementCapabilities()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Handle one ASGI connection."""
        path = request_path(scope)
        if scope.get("type") != "http" or self.guard.endpoint_for(path) is None:
            await self.app(scope, receive, send)
            return
        method = str(scope.get("method", "GET")).upper()
        raw_headers = cast("list[tuple[bytes, bytes]]", scope.get("headers", []))
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in raw_headers}
        body: bytes | None = None
        if method in _BODY_METHODS:
            try:
                body = await _read_body(receive, self.guard.settings.max_body_bytes)
            except _TooLarge:
                await _respond(send, Refuse(413, IssueCode.TOO_LONG, ReasonCode.TOO_LARGE))
                return
        query = cast("bytes", scope.get("query_string", b"")).decode("latin-1")
        decision = await self.guard.decide(
            HttpRequest(method, path, query, headers, body), capabilities=self.capabilities
        )
        if isinstance(decision, Refuse):
            await _respond(send, decision)
            return
        assert isinstance(decision, Allow)  # noqa: S101 - the path is guarded, so not None
        forwarded: Scope = dict(scope)
        if decision.context is not None:
            forwarded[SCOPE_KEY] = decision.context
        if decision.query is not None:
            forwarded["query_string"] = decision.query.encode("latin-1")
        if body is not None and decision.body is not None:
            body = decision.body
            forwarded["headers"] = [
                (k, str(len(body)).encode()) if k.lower() == b"content-length" else (k, v)
                for k, v in raw_headers
            ]
        downstream = _replay(body, receive) if body is not None else receive
        context = decision.context
        if context is not None and context.required:
            send = self._enforcing(send, context)
        await self.app(forwarded, downstream, send)

    def _enforcing(self, send: Send, context: AccessContext) -> Send:
        """Replace the response with 500 when a required constraint was not acknowledged.

        The check runs when the response starts, before any body byte leaves (research R9).
        """
        blocked = False

        async def enforcing_send(message: Message) -> None:
            nonlocal blocked
            kind = message.get("type")
            if kind == "http.response.start" and context.unacknowledged:
                blocked = True
                await self.guard.constraint_not_applied(context)
                refusal = Refuse(500, IssueCode.EXCEPTION, ReasonCode.CONSTRAINT_NOT_APPLIED)
                await _respond(send, refusal)
                return
            if blocked and kind == "http.response.body":
                return
            await send(message)

        return enforcing_send
