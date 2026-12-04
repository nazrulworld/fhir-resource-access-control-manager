"""The guard middleware and decision core (research R2, R9, R12)."""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

import pytest

from fracm.guard import EnforcementCapabilities, GuardEvent, GuardEventType, HttpRequest
from fracm.guard.errors import ReasonCode
from tests.support.guard import guarded_app, token_factory

if TYPE_CHECKING:
    from fracm.guard.types import Message, Receive, Scope, Send

pytestmark = pytest.mark.anyio


class Recorder:
    def __init__(self) -> None:
        self.events: list[GuardEvent] = []

    async def on_event(self, event: GuardEvent) -> None:
        self.events.append(event)


async def test_decide_ignores_paths_outside_every_endpoint() -> None:
    app = guarded_app(await token_factory())
    request = HttpRequest("GET", "/elsewhere/Patient/1", "", {})
    assert await app.guard.decide(request, capabilities=EnforcementCapabilities()) is None


async def test_refusals_emit_events() -> None:
    f = await token_factory()
    recorder = Recorder()
    app = guarded_app(f, events=[recorder])
    caps = EnforcementCapabilities()
    for request in (
        HttpRequest("GET", "/r4/Patient/p1", "", {}),
        HttpRequest("GET", "/r4/Patient/p1", "", {"authorization": "Bearer nope"}),
        HttpRequest("GET", "/r4/NotAType", "", {}),
        HttpRequest("GET", "/r4/Patient/p1", "access_token=x", {}),
    ):
        await app.guard.decide(request, capabilities=caps)
    kinds = [(e.type, e.reason, e.resource_type) for e in recorder.events]
    assert kinds == [
        (GuardEventType.REFUSED, ReasonCode.NO_TOKEN, "Patient"),
        (GuardEventType.TOKEN_REJECTED, ReasonCode.INVALID_TOKEN, "Patient"),
        (GuardEventType.REFUSED, ReasonCode.MALFORMED, None),
        (GuardEventType.REFUSED, ReasonCode.MALFORMED, None),
    ]
    assert all(e.base_url == "https://ehr.example.org/r4" for e in recorder.events)
    assert "nope" not in repr(recorder.events)


async def test_replayed_body_then_the_original_receive() -> None:
    f = await token_factory()
    token = await f.user("patient/Patient.rs", patient="p1")
    app = guarded_app(f)
    seen: list[Message] = []

    async def downstream(scope: Scope, receive: Receive, send: Send) -> None:
        del scope
        seen.extend([await receive(), await receive()])
        await send({"type": "http.response.start", "status": 204, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    app.middleware.app = downstream
    messages: list[Message] = [
        {"type": "http.request", "body": b"_id=p1", "more_body": False},
        {"type": "http.disconnect"},
    ]

    async def receive() -> Message:
        return messages.pop(0)

    sent: list[Message] = []

    async def send(message: Message) -> None:
        sent.append(message)

    scope: Scope = {
        "type": "http",
        "method": "POST",
        "path": "/r4/Patient/_search",
        "raw_path": b"/r4/Patient/_search",
        "query_string": b"",
        "headers": [
            (b"authorization", f"Bearer {token}".encode()),
            (b"content-type", b"application/x-www-form-urlencoded"),
        ],
    }
    await app(scope, receive, send)
    assert seen[0]["body"] == b"_id=p1"
    assert seen[1] == {"type": "http.disconnect"}
    assert sent[0]["status"] == 204


async def test_non_http_scopes_pass_through() -> None:
    app = guarded_app(await token_factory())
    calls: list[str] = []

    async def downstream(scope: Scope, receive: Receive, send: Send) -> None:
        del receive, send
        calls.append(str(scope["type"]))

    app.middleware.app = downstream

    async def receive() -> Message:
        return {"type": "lifespan.startup"}

    async def send(message: Message) -> None:
        del message

    await app({"type": "lifespan"}, receive, send)
    assert calls == ["lifespan"]


async def _serve(app: object, token: str, path: str) -> tuple[int, bytes]:
    import httpx  # noqa: PLC0415

    transport = httpx.ASGITransport(app)  # type: ignore[arg-type]
    async with httpx.AsyncClient(transport=transport, base_url="https://ehr.example.org") as http:
        response = await http.get(path, headers={"Authorization": f"Bearer {token}"})
    return response.status_code, response.content


async def test_unacknowledged_constraints_turn_the_response_into_an_error() -> None:
    from fracm.guard import access_context  # noqa: PLC0415

    f = await token_factory()
    recorder = Recorder()
    app = guarded_app(f, events=[recorder])
    token = await f.user("patient/*.rs", patient="p1")
    leaked: list[bytes] = []

    async def forgetful(scope: Scope, receive: Receive, send: Send) -> None:
        del receive
        assert access_context(scope).required
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b'{"secret": "o3"}', "more_body": True})
        leaked.append(b"sent")
        await send({"type": "http.response.body", "body": b""})

    app.middleware.app = forgetful
    status, body = await _serve(app, token, "/r4/Observation/o3")
    assert status == 500
    assert b"secret" not in body
    assert b"OperationOutcome" in body
    assert leaked == [b"sent"]
    [event] = [e for e in recorder.events if e.type is GuardEventType.CONSTRAINT_NOT_APPLIED]
    assert event.reason is ReasonCode.CONSTRAINT_NOT_APPLIED
    assert event.client_id == "app"


async def test_acknowledging_handlers_are_untouched() -> None:
    from fracm.guard import access_context  # noqa: PLC0415

    f = await token_factory()
    app = guarded_app(f)
    token = await f.user("patient/*.rs", patient="p1")

    async def careful(scope: Scope, receive: Receive, send: Send) -> None:
        del receive
        context = access_context(scope)
        for constraint in context.required:
            context.acknowledge(constraint)
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})

    app.middleware.app = careful
    assert await _serve(app, token, "/r4/Observation/o1") == (200, b"ok")
    status, _ = await _serve(app, token, "/r4/Patient/p1")
    assert status == 200


async def test_access_context_outside_the_guard() -> None:
    from fracm.guard import GuardNotRun, access_context  # noqa: PLC0415

    with pytest.raises(GuardNotRun):
        access_context({"type": "http", "path": "/outside"})


async def test_unacknowledged_without_listeners() -> None:
    f = await token_factory()
    app = guarded_app(f)
    token = await f.user("patient/*.rs", patient="p1")

    async def forgetful(scope: Scope, receive: Receive, send: Send) -> None:
        del scope, receive
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"x"})

    app.middleware.app = forgetful
    assert (await _serve(app, token, "/r4/Observation/o3"))[0] == 500


# --- US5: who is calling (T029) ------------------------------------------------------------------


async def _context_of(app: object, token: str, path: str, query: str = "") -> object:
    from fracm.guard import access_context  # noqa: PLC0415

    captured: list[object] = []

    async def capture(scope: Scope, receive: Receive, send: Send) -> None:
        del receive
        context = access_context(scope)
        for constraint in context.required:
            context.acknowledge(constraint)
        captured.append(context)
        await send({"type": "http.response.start", "status": 204, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    app.middleware.app = capture  # type: ignore[attr-defined]
    status, _ = await _serve(app, token, f"{path}?{query}" if query else path)
    assert status == 204
    return captured[0]


@pytest.mark.smart("SMART-GUARD-08")
async def test_access_context_for_each_kind_of_token() -> None:
    from fracm.guard import AccessContext  # noqa: PLC0415

    f = await token_factory()
    app = guarded_app(f)
    ehr = await f.user(
        "launch patient/*.rs openid fhirUser",
        patient="p1",
        encounter="e1",
        fhir_user="Practitioner/dr",
        fhir_context=({"reference": "Appointment/9"},),
    )
    context = await _context_of(app, ehr, "/r4/Observation", "code=x")
    assert isinstance(context, AccessContext)
    assert (context.client_id, context.subject, context.patient, context.encounter) == (
        "app",
        "alice",
        "p1",
        "e1",
    )
    assert context.fhir_user == "Practitioner/dr"
    assert [i.reference for i in context.fhir_context] == ["Appointment/9"]
    assert context.request.params == (("code", "x"), ("subject", "Patient/p1"))
    assert context.expires_at > f.clock.now()
    backend = await _context_of(app, await f.backend("system/*.rs"), "/r4/Observation")
    assert isinstance(backend, AccessContext)
    assert (backend.client_id, backend.subject, backend.patient, backend.fhir_user) == (
        "svc",
        "svc",
        None,
        None,
    )


async def test_one_event_per_decision() -> None:
    f = await token_factory()
    recorder = Recorder()
    app = guarded_app(f, events=[recorder])
    patient = await f.user("patient/*.rs fhirUser", patient="p1", fhir_user="Patient/p1")
    backend = await f.backend("system/*.rs")
    await _context_of(app, patient, "/r4/Observation/o1")
    await _context_of(app, backend, "/r4/Observation")
    caps = EnforcementCapabilities(patient_membership=True, search_constraints=True)
    await app.guard.decide(
        HttpRequest("GET", "/r4/Patient/p2", "", {"authorization": f"Bearer {patient}"}),
        capabilities=caps,
    )
    summary = [
        (e.type, e.client_id, e.user, e.interaction, e.resource_type, e.reason)
        for e in recorder.events
    ]
    assert summary == [
        (GuardEventType.ALLOWED, "app", "Patient/p1", "read", "Observation", None),
        (GuardEventType.ALLOWED, "svc", None, "search-type", "Observation", None),
        (GuardEventType.REFUSED, "app", "Patient/p1", "read", "Patient", ReasonCode.OTHER_PATIENT),
    ]
    assert patient not in repr(recorder.events)
    assert backend not in repr(recorder.events)


async def test_excluded_paths_pass_through_untouched() -> None:
    """App State mounted under a guarded FHIR base (feature 006 research R10)."""
    from fracm.config import GuardEndpoint  # noqa: PLC0415
    from tests.support.clients import R4  # noqa: PLC0415
    from tests.support.guard import guard_settings  # noqa: PLC0415

    settings = guard_settings(endpoints=(GuardEndpoint(base_url=R4, excluded_paths=("Basic",)),))
    app = guarded_app(await token_factory(), settings=settings)
    seen: list[tuple[str, bytes]] = []

    async def downstream(scope: Scope, receive: Receive, send: Send) -> None:
        message = await receive()
        seen.append((str(scope["path"]), cast("bytes", message.get("body", b""))))
        await send({"type": "http.response.start", "status": 204, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    app.middleware.app = downstream
    caps = EnforcementCapabilities()
    for path in ("/r4/Basic", "/r4/Basic/1"):
        assert await app.guard.decide(HttpRequest("GET", path, "", {}), capabilities=caps) is None
    status, _ = await _serve(app, "no-token", "/r4/Basic?code=x")
    assert status == 204
    assert seen == [("/r4/Basic", b"")]
    for path in ("/r4/BasicX", "/r4/Observation", "/r4/Patient/p1/Basic"):
        guarded = await app.guard.decide(HttpRequest("GET", path, "", {}), capabilities=caps)
        assert guarded is not None
