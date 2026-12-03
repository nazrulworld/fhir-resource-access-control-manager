# Contract: Python API

New public names (exported through `__all__`). Signatures are keyword-only where shown. All
services are framework-free and async; routers are thin.

## `fracm.tokens`

```python
class TokenService:  # extended
    async def issue_for_client(
        self, client: Client, *, aud: str, scopes: ScopeSet, syntax: ScopeSyntax | None = None
    ) -> IssuedTokens: ...
    async def revoke_access_token(self, jti: str) -> bool: ...
    async def revoke_grant(self, family_id: UUID) -> bool: ...   # family + its access tokens

TokenTypeHint = Literal["access_token", "refresh_token"]

class TokenInspector:
    def __init__(self, *, settings: AuthorizationServerSettings, keys: KeyProvider,
                 sessions: SessionProvider, clock: Clock | None = None) -> None: ...
    async def inspect(self, token: str, *, hint: str | None = None) -> InspectedToken | None: ...

@dataclass(frozen=True) class InspectedAccessToken: ...   # data-model.md §4
@dataclass(frozen=True) class InspectedRefreshToken: ...
InspectedToken = InspectedAccessToken | InspectedRefreshToken
```

## `fracm.token_endpoint`

```python
class ClientCredentialsGrant:
    def __init__(self, *, settings: AuthorizationServerSettings, tokens: TokenService,
                 negotiation_policy: NegotiationPolicy = NegotiationPolicy.LENIENT,
                 events: Sequence[AuthorizationEventListener] = (),
                 clock: Clock | None = None) -> None: ...
    async def handle(self, form: Mapping[str, str], client: Client) -> IssuedTokens: ...

class GrantHandler:  # extended, backwards compatible
    def __init__(self, *, authz: AuthorizationService, tokens: TokenService,
                 client_credentials: ClientCredentialsGrant | None = None) -> None: ...
```

Without `client_credentials`, `grant_type=client_credentials` stays `unsupported_grant_type`.

## `fracm.resource_servers`

```python
class ResourceServerStatus(StrEnum): ACTIVE = "active"; DISABLED = "disabled"

@dataclass(frozen=True) class ResourceServer: ...        # data-model.md §2
@dataclass(frozen=True) class ResourceServerDraft: name: str; fhir_base_urls: frozenset[str]
@dataclass(frozen=True) class IssuedCredential: resource_server: ResourceServer; credential: str

class ResourceServerService:
    def __init__(self, *, settings: AuthorizationServerSettings, sessions: SessionProvider,
                 clock: Clock | None = None) -> None: ...
    async def register(self, draft: ResourceServerDraft) -> IssuedCredential: ...
    async def get(self, rs_id: str) -> ResourceServer: ...              # ResourceServerNotFound
    async def list(self) -> list[ResourceServer]: ...
    async def update(self, rs_id: str, *, name: str | None = None,
                     fhir_base_urls: frozenset[str] | None = None,
                     expected_version: int) -> ResourceServer: ...
    async def rotate_credential(self, rs_id: str, *, grace: timedelta = timedelta(hours=24)
                                ) -> IssuedCredential: ...
    async def set_status(self, rs_id: str, status: ResourceServerStatus) -> ResourceServer: ...
    async def delete(self, rs_id: str) -> None: ...
    async def authenticate(self, authorization: str | None) -> ResourceServer: ...
        # raises ResourceServerAuthenticationError; parses Basic or Bearer

class ResourceServerAuthenticator(Protocol):
    async def authenticate(self, authorization: str | None) -> ResourceServer: ...
```

Errors: `ResourceServerNotFound`, `ResourceServerValidationError` (codes
`unknown-fhir-base-url`, `empty-fhir-base-urls`, `invalid-name`, `invalid-grace`),
`ResourceServerConflict`, `ResourceServerAuthenticationError` — all subclasses of
`fracm.errors.FracmError`.

## `fracm.introspection`

```python
@dataclass(frozen=True) class IntrospectionResult:
    active: bool
    claims: Mapping[str, JsonValue]
    def to_body(self) -> bytes: ...          # inactive → b'{"active":false}'

INACTIVE: Final[IntrospectionResult]

class IntrospectionService:
    def __init__(self, *, settings: AuthorizationServerSettings, inspector: TokenInspector,
                 events: Sequence[AuthorizationEventListener] = (),
                 clock: Clock | None = None) -> None: ...
    async def introspect(self, token: str, *, hint: str | None,
                         caller: ResourceServer) -> IntrospectionResult: ...

def introspection_router(service: IntrospectionService, authenticator: ResourceServerAuthenticator,
                         *, path: str = "/introspect") -> APIRouter: ...
```

## `fracm.revocation`

```python
class RevocationService:
    def __init__(self, *, inspector: TokenInspector, tokens: TokenService,
                 events: Sequence[AuthorizationEventListener] = (),
                 clock: Clock | None = None) -> None: ...
    async def revoke(self, token: str, *, hint: str | None, client: Client) -> None: ...
        # never raises for token outcomes (RFC 7009 §2.2)

@dataclass(frozen=True) class GrantView: ...             # data-model.md §6
@dataclass(frozen=True) class GrantFilter:
    grant_id: str | None = None; user_id: str | None = None; client_id: str | None = None
    # __post_init__ raises InvalidGrantFilter unless one allowed combination is set

class GrantAdministration:
    def __init__(self, *, sessions: SessionProvider,
                 events: Sequence[AuthorizationEventListener] = (),
                 clock: Clock | None = None) -> None: ...
    async def list_grants(self, *, user_id: str, client_id: str | None = None) -> list[GrantView]: ...
    async def revoke(self, filter: GrantFilter, *, actor: str | None) -> int: ...  # GrantNotFound

def revocation_router(service: RevocationService, client_auth: ClientAuthenticator,
                      *, path: str = "/revoke") -> APIRouter: ...
```

## `fracm.admin`

```python
def admin_router(
    clients: ClientService,
    registration: RegistrationService | None,
    *,
    authorize: AdminAuthorizer,
    resource_servers: ResourceServerService | None = None,   # new, optional
    grants: GrantAdministration | None = None,               # new, optional
) -> APIRouter: ...
```

## `fracm.server`

```python
def smart_server(..., resource_servers: ResourceServerService | None = None,
                 negotiation_policy: NegotiationPolicy = NegotiationPolicy.LENIENT) -> SmartServer

@dataclass
class SmartServer:  # new attributes
    inspector: TokenInspector
    revocation: RevocationService
    grants: GrantAdministration
    resource_servers: ResourceServerService | None   # set when introspection_endpoint is set
```

Routers are added when the corresponding URL is configured: `introspection_endpoint` →
`introspection_router`, `revocation_endpoint` → `revocation_router`. The client-credentials
grant is wired when `backend_services_enabled` is true.

## `fracm.authz.events`

`AuthorizationEventType` gains `TOKEN_INTROSPECTED`, `TOKEN_REVOKED`, `GRANTS_REVOKED`
(data-model.md §9). Additive; existing values unchanged.

## Compatibility

All additions are optional parameters or new names; feature 003 call sites and settings stay
valid. CHANGELOG entry under *Added*.
