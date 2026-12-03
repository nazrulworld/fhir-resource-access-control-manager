# Contract: Python API (`fracm.guard`)

All names exported through `__all__`. Framework-free; the middleware is raw ASGI.

## Wiring

```python
from fracm.guard import GuardMiddleware, EnforcementCapabilities, access_context

app = FastAPI()                      # or any ASGI FHIR application
app.add_middleware(                  # Starlette-style; or GuardMiddleware(app, ...) directly
    GuardMiddleware,
    guard=Guard(settings=guard_settings, validator=InProcessValidator(inspector)),  # or server.guard()
    capabilities=EnforcementCapabilities(patient_membership=True, search_constraints=True),
)

@app.get("/fhir/Observation/{id}")
async def read(id: str, request: Request):
    ctx = access_context(request.scope)          # raises GuardNotRun if the guard did not run
    for c in ctx.required:
        apply_to_query(c)                         # integrator's data access
        ctx.acknowledge(c)
```

## Core

```python
class Guard:
    settings: GuardSettings
    def __init__(self, *, settings: GuardSettings, validator: TokenValidator,
                 operation_policy: OperationPolicy | None = None,
                 user_access_policy: UserAccessPolicy | None = None,
                 shared_resource_policy: SharedResourcePolicy | None = None,
                 request_parser: RequestParser = parse_fhir_request,
                 events: Sequence[GuardEventListener] = (),
                 clock: Clock | None = None) -> None: ...
    def endpoint_for(self, path: str) -> GuardEndpoint | None: ...
    async def decide(self, request: HttpRequest, *,
                     capabilities: EnforcementCapabilities) -> GuardDecision | None: ...
        # None: the path is under no guarded FHIR base URL
    async def constraint_not_applied(self, context: AccessContext) -> None: ...

@dataclass(frozen=True)
class HttpRequest: method: str; path: str; query: str; headers: Mapping[str, str]; body: bytes | None
GuardDecision = Allow | Refuse   # Allow(context, query, body) / Refuse(status, issue, reason, challenge, retry_after)

def parse_fhir_request(method: str, path: str, query: str, *, endpoint: GuardEndpoint,
                       form: Mapping[str, str] | None = None, body: bytes | None = None,
                       headers: Mapping[str, str] | None = None) -> FhirRequest: ...   # MalformedRequest

class RequestParser(Protocol):   # FR-020: same signature as parse_fhir_request
    ...

class GuardMiddleware:   # raw ASGI
    def __init__(self, app: ASGIApp, *, guard: Guard,
                 capabilities: EnforcementCapabilities | None = None) -> None: ...

def access_context(scope: Mapping[str, object]) -> AccessContext: ...   # GuardNotRun
```

*Changed during implementation*: `decide` takes the raw `HttpRequest` (token extraction and
parsing happen inside), and the parser also receives `body` (batch vs transaction) and
`headers` (conditional create).

## Token validation

```python
class TokenValidator(Protocol):
    async def validate(self, token: str, *, audience: str) -> ValidatedToken: ...
        # raises TokenRejected or AuthorizationServerUnavailable

class InProcessValidator:     # wraps fracm.tokens.TokenInspector (feature 004)
    def __init__(self, inspector: TokenInspector, *, clock: Clock | None = None) -> None: ...
class IntrospectionValidator:
    def __init__(self, *, settings: GuardSettings,
                 transport: httpx.AsyncBaseTransport | None = None,
                 clock: Clock | None = None) -> None: ...
class LocalJwtValidator:
    def __init__(self, *, settings: GuardSettings, keys: KeyProvider | None = None,
                 fetcher: JwksFetcher | None = None, clock: Clock | None = None) -> None: ...
```

## Policies (fail closed by default)

```python
class OperationPolicy(Protocol):
    async def decide(self, request: FhirRequest, token: ValidatedToken) -> PolicyDecision: ...
class UserAccessPolicy(Protocol):
    async def decide(self, request: FhirRequest, token: ValidatedToken) -> PolicyDecision: ...
class SharedResourcePolicy(Protocol):
    async def decide(self, request: FhirRequest, token: ValidatedToken) -> PolicyDecision: ...

@dataclass(frozen=True)
class PolicyDecision:
    allowed: bool
    required: tuple[RequiredConstraint, ...] = ()
```

## Context types

See data-model.md §4–§5: `AccessContext`, `PatientMembership`, `SearchConstraint`,
`EnforcementCapabilities`, `GuardNotRun`.

## Conformance kit (`fracm.guard.testing`, FR-022)

```python
class ReferenceFhirServer:          # in-memory ASGI FHIR server, both capabilities enforced
    capabilities: EnforcementCapabilities
    def __init__(self, *, endpoint: GuardEndpoint) -> None: ...
    def seed(self, resources: Iterable[Mapping[str, JsonValue]]) -> None: ...

class Seeder(Protocol):
    async def seed(self, resources: Sequence[Mapping[str, JsonValue]]) -> None: ...
class TokenSource(Protocol):
    async def token(self, scope: str, *, patient: str) -> str: ...

async def run_conformance(app: ASGIApp, *, seeder: Seeder, tokens: TokenSource,
                          base_url: str, scenarios: Sequence[Scenario] = SCENARIOS
                          ) -> ConformanceReport: ...
# ConformanceReport.failures: tuple[ScenarioFailure, ...]; .passed: bool; FIXTURES, SCENARIOS
```

## Wiring helper on `fracm.server`

```python
SmartServer.guard(endpoints: Sequence[GuardEndpoint] | None = None, **policies) -> Guard
    # in-process validation against the server's own TokenInspector
```

## Events

`GuardEventType`, `GuardEvent`, `GuardEventListener` (data-model.md §8).
