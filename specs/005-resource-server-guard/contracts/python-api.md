# Contract: Python API (`fracm.guard`)

All names exported through `__all__`. Framework-free; the middleware is raw ASGI.

## Wiring

```python
from fracm.guard import GuardMiddleware, EnforcementCapabilities, access_context

app = FastAPI()                      # or any ASGI FHIR application
app.add_middleware(                  # Starlette-style; or GuardMiddleware(app, ...) directly
    GuardMiddleware,
    guard=Guard(settings=guard_settings, validator=InProcessValidator(inspector)),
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
    def __init__(self, *, settings: GuardSettings, validator: TokenValidator,
                 operation_policy: OperationPolicy | None = None,
                 user_access_policy: UserAccessPolicy | None = None,
                 shared_resource_policy: SharedResourcePolicy | None = None,
                 request_parser: RequestParser = parse_fhir_request,
                 events: Sequence[GuardEventListener] = (),
                 clock: Clock | None = None) -> None: ...
    async def decide(self, request: FhirRequest, *, authorization: str | None,
                     body: bytes | None, content_type: str | None,
                     capabilities: EnforcementCapabilities) -> GuardDecision: ...

def parse_fhir_request(method: str, path: str, query: str, *, endpoint: GuardEndpoint,
                       form: Mapping[str, str] | None = None) -> FhirRequest: ...   # MalformedRequest

class RequestParser(Protocol):      # FR-020: replace the request-to-interaction mapping
    def __call__(self, method: str, path: str, query: str, *, endpoint: GuardEndpoint,
                 form: Mapping[str, str] | None = None) -> FhirRequest: ...

class GuardMiddleware:   # ASGI
    def __init__(self, app: ASGIApp, *, guard: Guard,
                 capabilities: EnforcementCapabilities = EnforcementCapabilities()) -> None: ...

def access_context(scope: Mapping[str, object]) -> AccessContext: ...   # GuardNotRun
```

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
    def __init__(self, *, fhir_version: FhirVersion = FhirVersion.R4) -> None: ...
    def seed(self, resources: Iterable[Mapping[str, JsonValue]]) -> None: ...

class Seeder(Protocol):             # integrators load the kit's fixtures into their own store
    async def seed(self, resources: Sequence[Mapping[str, JsonValue]]) -> None: ...

async def run_conformance(app: ASGIApp, *, seeder: Seeder, tokens: TokenFactory,
                          base_url: str) -> ConformanceReport: ...
# ConformanceReport.failures: tuple[ScenarioFailure, ...]; .passed: bool
```

## Wiring helper on `fracm.server`

```python
SmartServer.guard(endpoints: Sequence[GuardEndpoint] | None = None, **policies) -> Guard
    # in-process validation against the server's own TokenInspector
```

## Events

`GuardEventType`, `GuardEvent`, `GuardEventListener` (data-model.md §8).
