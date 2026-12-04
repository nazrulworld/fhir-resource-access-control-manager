# Python API: `fracm.appstate` (experimental)

Every public name below is exported from `fracm.appstate.__all__` and documented as
**experimental** (SMART marks App State experimental; constitution Principle I).

## Model and trust (pure, no FastAPI/SQLAlchemy)

```python
@dataclass(frozen=True, slots=True)
class StateCode:
    system: str
    code: str
    @classmethod
    def parse(cls, value: str) -> StateCode: ...      # "system|code"; ValueError
    def __str__(self) -> str: ...

class TrustContext(StrEnum): PATIENT = "patient"; USER = "user"; GLOBAL = "global"

@dataclass(frozen=True, slots=True)
class StateCodeTrust:
    system: str | None                   # exact system, or
    system_origin: str | None            # every system with this origin (exactly one is set)
    code: str | None                     # None = every code
    contexts: frozenset[TrustContext]
    def matches(self, code: StateCode, context: TrustContext) -> bool: ...   # data-model §3

def effective_trust(client: Client) -> tuple[StateCodeTrust, ...]: ...   # origin default

@dataclass(frozen=True, slots=True)
class AppStateRecord:
    id: str; version: int; code: StateCode; subject: str | None
    resource: Mapping[str, JsonValue]; last_updated: datetime
    @property
    def etag(self) -> str: ...                        # W/"<version>"
```

## Store (replaceable, FR-018)

```python
class AppStateStore(Protocol):
    async def create(self, record: AppStateRecord) -> None: ...
    async def search(self, code: StateCode, subject: str | None) -> list[AppStateRecord]: ...
    async def get(self, record_id: str) -> AppStateRecord | None: ...
    async def update(self, record: AppStateRecord, *, expected_version: int) -> bool: ...
        # atomic compare-and-set; False when missing or not at expected_version
    async def delete(self, record_id: str, *, expected_version: int) -> bool: ...
    async def count(self, subject: str | None, trust: Sequence[StateCodeTrust],
                    context: TrustContext) -> int: ...   # entries applying in `context`
    async def codes(self) -> list[StateCode]: ...     # distinct stored codes
    async def delete_code(self, code: StateCode) -> int: ...
    async def orphans(self) -> Mapping[StateCode, datetime]: ...
    async def mark_orphan(self, code: StateCode, since: datetime) -> None: ...
    async def clear_orphan(self, code: StateCode) -> None: ...

class InMemoryAppStateStore: ...                      # tests, demos
class SqlAppStateStore:                               # fracm.db; PostgreSQL
    def __init__(self, engine: AsyncEngine) -> None: ...
```

## Service (framework-free)

```python
class AppStateService:
    def __init__(self, *, settings: AppStateSettings, store: AppStateStore,
                 validator: TokenValidator, clients: ClientService,
                 events: Sequence[AppStateEventListener] = (),
                 clock: Clock | None = None) -> None: ...
    async def create(self, token: str | None, body: bytes) -> AppStateResult: ...
    async def search(self, token: str | None, query: Sequence[tuple[str, str]]) -> AppStateResult: ...
    async def update(self, token: str | None, record_id: str, body: bytes,
                     if_match: str | None) -> AppStateResult: ...
    async def delete(self, token: str | None, record_id: str, if_match: str | None) -> AppStateResult: ...
    async def cleanup(self) -> CleanupReport: ...     # retention (FR-016); schedule it daily

@dataclass(frozen=True, slots=True)
class AppStateResult:
    status: int
    body: Mapping[str, JsonValue] | None
    headers: Mapping[str, str]

@dataclass(frozen=True, slots=True)
class CleanupReport: marked: int; cleared: int; deleted_codes: int; deleted_records: int
```

## HTTP

```python
def app_state_router(service: AppStateService) -> APIRouter: ...
    # path = path of settings.url, or the FHIR base path when url is None (no separate argument)
```

## Events

```python
class AppStateEventType(StrEnum): CREATED; UPDATED; DELETED; SEARCHED; REFUSED
@dataclass(frozen=True, slots=True)
class AppStateEvent: ...                               # data-model §7
class AppStateEventListener(Protocol):
    async def on_event(self, event: AppStateEvent) -> None: ...
```

## Configuration (`fracm.config`)

```python
class AppStateSettings(BaseModel): ...                 # data-model §4
AuthorizationServerSettings.app_state: AppStateSettings = AppStateSettings()
GuardEndpoint.excluded_paths: tuple[str, ...] = ()      # feature 005 addition (R10)
```

## Feature 005 validator addition (research R3)

```python
class TokenValidator(Protocol):
    async def validate(self, token: str, *, audience: str | None = None,
                       audiences: Collection[str] = ()) -> ValidatedToken: ...
    # exactly one of audience / audiences; returns the token whose audience is the matched one
```

Additive for 005 callers: `audience=` keeps working as a one-element shorthand.

## Client registry (`fracm.clients`)

```python
Client.app_state_trust: tuple[StateCodeTrust, ...] = ()   # admin-only
ClientService.update(..., app_state_trust: Sequence[StateCodeTrust] | None = None)
```

`fracm.admin` schemas accept `app_state_trust` on administrative create/update; RFC 7591
registration rejects it as an unknown privileged field (`invalid_client_metadata`).

## Wiring

```python
SmartServer.app_state: AppStateService | None   # built by smart_server when settings.app_state.enabled
smart_server(..., app_state_store: AppStateStore | None = None)
```

`app_state_store` is required when `settings.app_state.enabled` (ConfigurationError otherwise):
there is no silent in-memory default for production data. Pass `SqlAppStateStore(engine)`,
`InMemoryAppStateStore()` for demos, or an integrator store.

`smart_server` adds `app_state_router` to `routers` and the discovery entries (FR-001).
