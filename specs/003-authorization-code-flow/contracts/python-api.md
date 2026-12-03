# Contract: Python API

```python
# ---- fracm.keys ----
class KeyProvider(Protocol):
    async def signing_key(self) -> SigningKey: ...                 # active key (kid, alg, sign())
    async def public_keys(self) -> Sequence[PublicJwk]: ...        # next + active + retiring
class DatabaseKeyProvider(KeyProvider):
    def __init__(self, *, settings: KeySettings, sessions: SessionProvider, clock: Clock | None = None) -> None: ...
    async def ensure_current(self) -> None: ...                    # startup + timer; fail closed
    async def rotate(self) -> None: ...
    async def rewrap(self) -> int: ...                             # re-encrypt under the active master key
class StaticKeyProvider(KeyProvider): ...                          # PEM/JWK supplied; no rotation
def jwks_router(keys: KeyProvider, *, path: str = "/jwks") -> APIRouter: ...

# ---- fracm.tokens ----
class TokenService:
    async def issue_for_code(self, grant: RedeemedCode, *, client: Client) -> IssuedTokens: ...
    async def refresh(self, refresh_token: str, *, client: Client, scope: str | None) -> IssuedTokens: ...
    async def revoke_for_code(self, code_id: UUID) -> int: ...
    async def end_session(self, session_id: UUID) -> int: ...       # revokes online families

# ---- fracm.authz ----
class AuthorizationService:
    def __init__(self, *, settings, clients: ClientService, sessions: SessionProvider, tokens: TokenService,
                 authenticator: UserAuthenticator, directory: UserDirectory,
                 consent: ConsentPolicy | None = None, scope_policy: ScopePolicy | None = None,
                 events: Sequence[AuthorizationEventListener] = (), clock: Clock | None = None) -> None: ...
    async def start(self, params: Mapping[str, str], *, request: RequestContext) -> AuthorizationStep: ...
    async def submit_login(self, tx: UUID, form: Mapping[str, str], *, request: RequestContext) -> AuthorizationStep: ...
    async def select_patient(self, tx: UUID, patient_id: str, *, request: RequestContext) -> AuthorizationStep: ...
    async def submit_consent(self, tx: UUID, approved: Collection[str], approve: bool) -> AuthorizationStep: ...
    async def redeem_code(self, code: str, *, client: Client, redirect_uri: str, code_verifier: str) -> RedeemedCode: ...
# RequestContext: framework-free snapshot of the browser request (cookies, headers, remote address,
#   locale) built by the routers, so the service never imports Starlette.
# AuthorizationStep = Redirect(url) | ErrorPage(error, description) | ShowLogin(tx, ...) | ShowPatientPicker(...) | ShowConsent(...)

class LaunchService:
    async def create(self, client_id: str, context: LaunchContext, *, user_id: str | None = None,
                     ttl: timedelta | None = None) -> IssuedLaunch: ...
class ConsentService:
    async def revoke(self, user_id: str, client_id: str | None = None) -> int: ...

# hooks (Protocols): UserAuthenticator, UserDirectory, ConsentPolicy, ScopePolicy, LaunchAuthorizer
class DevUserAuthenticator(UserAuthenticator): ...                  # refuses unless explicitly allowed + loopback issuer

# ---- fracm.token_endpoint ----
class ClientAuthenticator:
    async def authenticate(self, request_form: Mapping[str, str], authorization: str | None) -> Client: ...  # InvalidClient
class GrantHandler:                                                   # grant_type dispatch (extensible in US5)
    def __init__(self, *, authz: AuthorizationService, tokens: TokenService) -> None: ...
def token_router(grants: GrantHandler, client_auth: ClientAuthenticator, *, path: str = "/token") -> APIRouter: ...

# ---- fracm.ui ----
class UiState:                                                       # holds the UiRuntime; await .load() at startup
def ui_router(authz: AuthorizationService, ui: UiState, *, prefix: str = "/authorize") -> APIRouter: ...
#   GET|POST {prefix} (authorization endpoint) + {prefix}/login|patient|consent|logout + {prefix}/static/*
def launch_router(launches: LaunchService, *, authorize: AdminAuthorizer, path: str = "/launches") -> APIRouter: ...
def describe_scopes(scopes: ScopeSet, *, locale: str) -> list[ScopeDescription]: ...

# ---- convenience ----
def smart_server(*, settings, sessions, keys, authenticator, directory, ...) -> SmartServer: ...
#   discovery + jwks + authorize/ui + token wired with one call; SmartServer.routers, .startup(), .lifespan
```

Errors follow the existing hierarchy (`FracmError`):

| Error | Meaning |
|---|---|
| `AuthorizationError(error, description, redirectable: bool)` | An `/authorize` failure, redirected or shown as a page |
| `TokenEndpointError(error, description, status)` | A `/token` failure |
| `InvalidClient` | Client authentication failed |
| `KeyProviderError` | The key provider cannot produce or decrypt keys (fail closed) |
