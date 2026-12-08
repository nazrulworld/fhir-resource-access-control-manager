"""Server configuration: the single source for discovery, validation and policy (FR-001…FR-010).

All models are frozen. A single after-validator on :class:`AuthorizationServerSettings` checks
every consistency rule and raises one :class:`ConfigurationError` listing **all** problems.

Example:
    >>> s = AuthorizationServerSettings(
    ...     token_endpoint="https://auth.example.org/token",
    ...     capabilities={"client-confidential-asymmetric"},
    ...     backend_services_enabled=True,
    ...     endpoints=[FhirEndpointSettings(base_url="https://ehr.example.org/fhir")],
    ... )
    >>> s.grant_types_supported(s.endpoints[0])
    ('client_credentials',)
"""

from __future__ import annotations

import base64
import binascii
from datetime import timedelta
from typing import TYPE_CHECKING, Final, Literal, Self, cast
from urllib.parse import unquote, urlsplit, urlunsplit

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    SecretStr,
    field_validator,
    model_validator,
)

from fracm.config.capabilities import (
    CLIENT_CAPABILITIES,
    LAUNCH_CAPABILITIES,
    Capability,
    parse_capability,
)
from fracm.config.errors import ConfigurationError
from fracm.fhir import FhirVersion
from fracm.oauth import ClientType, GrantType, TokenEndpointAuthMethod
from fracm.scopes import ParseOptions, ScopeSet, parse_scopes

if TYPE_CHECKING:
    from collections.abc import Iterable

__all__ = [
    "APP_STATE_SUBJECT_TYPES",
    "OPEN_PROFILE",
    "SIGNING_ALGORITHMS",
    "STANDARD_DISCOVERY_FIELDS",
    "AppStateSettings",
    "AssociatedEndpoint",
    "AuthorizationServerSettings",
    "BrandSeed",
    "BrandSettings",
    "FhirEndpointSettings",
    "GuardEndpoint",
    "GuardSettings",
    "GuardValidation",
    "JwksFetchSettings",
    "KeySettings",
    "PolicyProfile",
    "RegistrationSettings",
    "SessionSettings",
    "TokenSettings",
    "TrustedIssuer",
    "UiSettings",
    "normalize_base_url",
]

_FROZEN = ConfigDict(frozen=True, extra="forbid", arbitrary_types_allowed=True)

SIGNING_ALGORITHMS: Final = frozenset(
    {"RS256", "RS384", "RS512", "PS256", "PS384", "PS512", "ES256", "ES384", "ES512"}
)
"""Algorithms allowed for ``private_key_jwt`` and software statements."""

STANDARD_DISCOVERY_FIELDS: Final = frozenset(
    {
        "issuer",
        "jwks_uri",
        "authorization_endpoint",
        "grant_types_supported",
        "token_endpoint",
        "token_endpoint_auth_methods_supported",
        "token_endpoint_auth_signing_alg_values_supported",
        "registration_endpoint",
        "smart_app_state_endpoint",
        "associated_endpoints",
        "user_access_brand_bundle",
        "user_access_brand_identifier",
        "scopes_supported",
        "response_types_supported",
        "management_endpoint",
        "introspection_endpoint",
        "revocation_endpoint",
        "capabilities",
        "code_challenge_methods_supported",
    }
)
"""Fields defined by conformance.html. Extensions must not use these names."""

_DERIVED_AUTH_METHODS: Final = {
    Capability.CLIENT_PUBLIC: TokenEndpointAuthMethod.NONE,
    Capability.CLIENT_CONFIDENTIAL_SYMMETRIC: TokenEndpointAuthMethod.CLIENT_SECRET_BASIC,
    Capability.CLIENT_CONFIDENTIAL_ASYMMETRIC: TokenEndpointAuthMethod.PRIVATE_KEY_JWT,
}
_EXTRA_AUTH_REQUIRES: Final = {
    TokenEndpointAuthMethod.CLIENT_SECRET_POST.value: Capability.CLIENT_CONFIDENTIAL_SYMMETRIC,
    "client_secret_jwt": Capability.CLIENT_CONFIDENTIAL_SYMMETRIC,
}
_LOOPBACK_HOSTS: Final = frozenset({"localhost", "127.0.0.1", "::1"})


def normalize_base_url(url: str) -> str:
    """Lowercase the scheme and host, and drop a trailing slash, query and fragment."""
    parts = urlsplit(url.strip())
    path = parts.path.rstrip("/")
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), path, "", ""))


def _url_problem(name: str, url: str, *, allow_http_loopback: bool) -> str | None:
    parts = urlsplit(url)
    if parts.scheme == "https" and parts.netloc:
        return None
    if allow_http_loopback and parts.scheme == "http" and (parts.hostname or "") in _LOOPBACK_HOSTS:
        return None
    return f"{name} must be an absolute https URL: {url!r}"


class AssociatedEndpoint(BaseModel):
    """An endpoint that shares this server's authorization (experimental)."""

    model_config = _FROZEN

    url: str
    """Absolute URL of the associated endpoint."""
    capabilities: tuple[str, ...]
    """SMART capabilities the endpoint offers, for example ``smart-app-state``."""


class PolicyProfile(BaseModel):
    """Rules that authorize, narrow and default dynamic registrations (FR-025).

    Attributes:
        client_types: The client types that may be registered.
        grant_types: The grant types that may be registered. Others are removed.
        scope_ceiling: The broadest scopes that may be granted. None means no ceiling.
        audience_ceiling: The FHIR base URLs that may be granted. None means all.
        secret_lifetime: The lifetime of issued client secrets. None means they never expire.
        require: Metadata fields that must be present.
        defaults: Metadata values filled in when absent.
    """

    model_config = _FROZEN

    client_types: frozenset[ClientType] = frozenset(ClientType)
    grant_types: frozenset[GrantType] = frozenset(GrantType)
    scope_ceiling: ScopeSet | None = None
    audience_ceiling: frozenset[str] | None = None
    secret_lifetime: timedelta | None = None
    require: frozenset[str] = frozenset()
    defaults: dict[str, JsonValue] = Field(default_factory=dict)

    @field_validator("scope_ceiling", mode="before")
    @classmethod
    def _parse_ceiling(cls, value: object) -> object:
        return parse_scopes(value) if isinstance(value, str) else value

    @field_validator("audience_ceiling", mode="before")
    @classmethod
    def _normalize_audiences(cls, value: object) -> object:
        if isinstance(value, set | frozenset | list | tuple):
            items = cast("Iterable[object]", value)
            return frozenset(normalize_base_url(str(v)) for v in items)
        return value


OPEN_PROFILE: Final = PolicyProfile(
    client_types=frozenset({ClientType.PUBLIC}),
    grant_types=frozenset({GrantType.AUTHORIZATION_CODE, GrantType.REFRESH_TOKEN}),
    scope_ceiling=parse_scopes(
        "launch launch/patient openid fhirUser offline_access online_access patient/*.rs"
    ),
)
"""The restrictive profile for open registration (research R7)."""


class TrustedIssuer(BaseModel):
    """A trusted issuer of software statements (RFC 7591 §2.3).

    Exactly one of ``jwks`` and ``jwks_uri`` must be set.
    """

    model_config = _FROZEN

    iss: str
    """The ``iss`` claim of software statements this issuer signs."""
    jwks: dict[str, JsonValue] | None = None
    """The issuer's public JWK Set, inline."""
    jwks_uri: str | None = None
    """URL of the issuer's public JWK Set, fetched with the SSRF-safe fetcher."""
    algorithms: tuple[str, ...] = ("RS384", "ES384")
    """Signature algorithms accepted for this issuer's statements."""
    profile: str = "default"
    """Name of the :class:`PolicyProfile` applied to registrations carrying its statements."""


class JwksFetchSettings(BaseModel):
    """Limits for fetching client JWK Sets (FR-029, FR-030)."""

    model_config = _FROZEN

    default_ttl: int = Field(default=300, ge=0)
    """Cache lifetime in seconds when the response has no caching headers."""
    max_ttl: int = Field(default=3600, ge=0)
    """Upper bound for any cache lifetime, in seconds."""
    min_refetch_interval: int = Field(default=60, ge=0)
    """Minimum seconds between refetches triggered by an unknown ``kid``."""
    timeout: float = Field(default=5.0, gt=0)
    """Request timeout in seconds."""
    max_bytes: int = Field(default=65536, gt=0)
    """Maximum response size."""
    allow_private_networks: bool = False
    """Allow loopback, private and link-local destinations (development only)."""


class RegistrationSettings(BaseModel):
    """Dynamic client registration settings (FR-021…FR-027, FR-024 access models)."""

    model_config = _FROZEN

    enabled: bool = False
    """Serve RFC 7591/7592 dynamic client registration."""
    initial_access_tokens: bool = True
    """Require an initial access token, issued through the admin API, to register."""
    open_registration: bool = False
    """Also accept registrations without an initial access token, limited by ``open_profile``."""
    open_profile: str = "open"
    """Name of the profile applied to open registrations."""
    trusted_statement_issuers: tuple[TrustedIssuer, ...] = ()
    """Issuers whose software statements are accepted (RFC 7591 §2.3)."""
    profiles: dict[str, PolicyProfile] = Field(
        default_factory=lambda: {"default": PolicyProfile(), "open": OPEN_PROFILE}
    )
    """Named policy profiles. Each initial access token and trusted issuer names one."""
    registration_access_token_rotation: bool = False
    """Issue a new registration access token on every RFC 7592 read or update."""


class FhirEndpointSettings(BaseModel):
    """One FHIR base URL served by this deployment (FR-033).

    Attributes:
        base_url: The FHIR base URL, normalised.
        capabilities: Overrides the deployment-wide capabilities when set.
        scopes_supported: The scopes advertised in discovery. A string is parsed with
            :func:`fracm.scopes.parse_scopes`.
        fhir_version: The FHIR release served.
        user_access_brand_bundle: URL of the brand bundle, when configured.
        user_access_brand_identifier: The primary brand identifier (a FHIR Identifier).
        associated_endpoints: Endpoints sharing this server's authorization (experimental).
        extensions: Additional discovery fields. Keys must not collide with standard fields.
    """

    model_config = _FROZEN

    base_url: str
    capabilities: frozenset[str] | None = None
    scopes_supported: ScopeSet | None = None
    fhir_version: FhirVersion = FhirVersion.R4
    user_access_brand_bundle: str | None = None
    user_access_brand_identifier: dict[str, str] | None = None
    associated_endpoints: tuple[AssociatedEndpoint, ...] = ()
    extensions: dict[str, JsonValue] = Field(default_factory=dict)

    @field_validator("base_url", mode="after")
    @classmethod
    def _normalize(cls, value: str) -> str:
        return normalize_base_url(value)

    @model_validator(mode="before")
    @classmethod
    def _parse_scopes(cls, data: object) -> object:
        """Parse a ``scopes_supported`` string against this endpoint's FHIR version."""
        if not isinstance(data, dict):
            return data
        values = cast("dict[str, object]", data)
        raw = values.get("scopes_supported")
        if not isinstance(raw, str):
            return values
        version = FhirVersion(str(values.get("fhir_version", FhirVersion.R4)))
        options = ParseOptions(fhir_version=version)
        return {**values, "scopes_supported": parse_scopes(raw, options=options)}

    @property
    def path(self) -> str:
        """Return the path component of ``base_url`` (empty for a root URL)."""
        return urlsplit(self.base_url).path


_DAY = 86400


class TokenSettings(BaseModel):
    """Token lifetimes and algorithms (feature 003, data-model.md §1). Durations are seconds."""

    model_config = _FROZEN

    access_token_lifetime: int = Field(default=3600, ge=60, le=86400)
    """Lifetime of access tokens from the authorization code and refresh grants."""
    id_token_lifetime: int = Field(default=300, ge=60, le=3600)
    """Lifetime of OpenID Connect ID tokens."""
    code_lifetime: int = Field(default=60, ge=10, le=60)
    """Authorization code lifetime. It may be lowered but never exceed 60 s (FR-013)."""
    offline_refresh_lifetime: int = Field(default=90 * _DAY, ge=3600)
    """Absolute lifetime of an ``offline_access`` refresh token family."""
    offline_refresh_idle: int = Field(default=30 * _DAY, ge=60)
    """An ``offline_access`` refresh token unused for this long expires."""
    access_token_alg: Literal["RS256"] = "RS256"
    """Signature algorithm of access and ID tokens."""
    assertion_max_lifetime: int = Field(default=300, ge=10, le=300)
    """Maximum ``exp`` horizon of ``private_key_jwt`` assertions (the IG fixes 5 minutes)."""
    backend_access_token_lifetime: int = Field(default=300, ge=60, le=300)
    """Lifetime of ``client_credentials`` access tokens. It may be lowered but never exceed
    300 s (backend-services.html#response; Constitution V)."""


class SessionSettings(BaseModel):
    """Authorization session, transaction, launch and consent lifetimes. Durations are seconds."""

    model_config = _FROZEN

    idle_timeout: int = Field(default=1800, ge=60)
    """A sign-in session unused for this long ends; this also bounds ``online_access`` tokens."""
    absolute_timeout: int = Field(default=12 * 3600, ge=300)
    """A sign-in session ends this long after sign-in, however active."""
    transaction_lifetime: int = Field(default=600, ge=60, le=3600)
    """Time a user has to finish one authorization request (sign-in, patient choice, consent)."""
    launch_lifetime: int = Field(default=300, ge=10, le=3600)
    """Lifetime of an EHR ``launch`` value; each value is single-use."""
    consent_lifetime: int = Field(default=90 * _DAY, ge=60)
    """How long a remembered consent lets later requests skip the consent page."""
    cookie_secure: bool = True
    """Mark cookies ``Secure``. Forced off only when ``allow_http_loopback`` is set."""


class KeySettings(BaseModel):
    """Settings of the built-in :class:`fracm.keys.DatabaseKeyProvider` (FR-020b)."""

    model_config = _FROZEN

    rotation_interval: int = Field(default=90 * _DAY, ge=3600)
    """Seconds between signing-key rotations; the next key is published in advance."""
    rsa_bits: int = Field(default=3072, ge=3072)
    """Size of generated RSA signing keys."""
    master_keys: dict[str, SecretStr]
    """Master key id → base64 of 32 bytes. Old ids still decrypt; the active one encrypts."""
    active_master_key_id: str
    """Id in ``master_keys`` of the key that encrypts new signing keys."""

    @model_validator(mode="after")
    def _check_master_keys(self) -> Self:
        problems = [
            f"master key {kid!r} must be base64 of exactly 32 bytes"
            for kid, value in sorted(self.master_keys.items())
            if len(_b64(value.get_secret_value())) != 32
        ]
        if self.active_master_key_id not in self.master_keys:
            problems.append(f"active_master_key_id {self.active_master_key_id!r} is not configured")
        if problems:
            raise ConfigurationError(tuple(problems))
        return self

    def master_key(self, key_id: str) -> bytes:
        """Return the decoded master key ``key_id``. Raises ``KeyError`` if unknown."""
        return _b64(self.master_keys[key_id].get_secret_value())


def _b64(value: str) -> bytes:
    try:
        return base64.b64decode(value, validate=True)
    except (binascii.Error, ValueError):
        return b""


class UiSettings(BaseModel):
    """The default UI: locales, theming and overrides (FR-024a/b)."""

    model_config = _FROZEN

    default_locale: str = "en"
    """Locale used when neither ``ui_locales`` nor ``Accept-Language`` matches."""
    locales: tuple[str, ...] = ("en",)
    """Locales the pages are offered in; each needs a catalogue under ``fracm/ui/locales``."""
    product_name: str = Field(default="fracm", max_length=100)
    """Name shown in page titles and headers."""
    logo_url: str | None = None
    """URL of a logo shown in the page header."""
    theme: dict[str, str] = Field(default_factory=dict)
    """CSS custom properties. Every key must start with ``--fracm-``."""
    extra_stylesheet: str | None = None
    """URL of a stylesheet loaded after the built-in one."""
    template_dirs: tuple[str, ...] = ()
    """Directories searched before the built-in templates (override any page or partial)."""
    allow_insecure_dev_authenticator: bool = False
    """Allow :class:`fracm.authz.DevUserAuthenticator` (loopback issuer only; development only)."""

    @field_validator("theme", mode="after")
    @classmethod
    def _theme_keys(cls, value: dict[str, str]) -> dict[str, str]:
        bad = sorted(k for k in value if not k.startswith("--fracm-"))
        if bad:
            msg = f"theme keys must start with '--fracm-': {bad}"
            raise ValueError(msg)
        unsafe = sorted(k for k, v in value.items() if any(c in v for c in ";{}<>"))
        if unsafe:
            msg = f"theme values must not contain ';{{}}<>': {unsafe}"
            raise ValueError(msg)
        return value


# --- App State (feature 006, experimental, data-model.md §4) -------------------------------------

APP_STATE_SUBJECT_TYPES: Final = frozenset(
    {"Patient", "Practitioner", "PractitionerRole", "RelatedPerson", "Person"}
)
"""Subject types every App State endpoint SHALL support (app-state.html)."""

_APP_STATE_MIN_BODY: Final = 256 * 1024


class AppStateSettings(BaseModel):
    """SMART App State, **experimental** (app-state.html; feature 006 FR-001, FR-016, FR-018).

    Attributes:
        enabled: Serve App State and advertise ``smart-app-state``.
        url: Absolute URL of the App State base when it is mounted at its own address
            (advertised in ``associated_endpoints``). None mounts it under the FHIR base URL.
        fhir_base_urls: The FHIR base URLs whose tokens App State accepts and whose discovery
            advertises it. Empty means every configured endpoint.
        max_body_bytes: Largest accepted create or update body (at least 256 KB).
        max_records_per_subject: Records an app may hold per subject (at least 1).
        max_global_records: Global (subject-less) records an app may hold (at least 1).
        subject_types: Supported subject resource types (must include the five the page names).
        extension_value_types: Allowed extension value elements (must include ``valueString``).
        retention_grace: How long records of a code no app is trusted with are kept.
    """

    model_config = _FROZEN

    enabled: bool = False
    url: str | None = None
    fhir_base_urls: tuple[str, ...] = ()
    max_body_bytes: int = Field(default=_APP_STATE_MIN_BODY, ge=_APP_STATE_MIN_BODY)
    max_records_per_subject: int = Field(default=100, ge=1)
    max_global_records: int = Field(default=100, ge=1)
    subject_types: frozenset[str] = APP_STATE_SUBJECT_TYPES
    extension_value_types: frozenset[str] = frozenset({"valueString"})
    retention_grace: timedelta = timedelta(days=30)

    @field_validator("fhir_base_urls", mode="after")
    @classmethod
    def _normalize_bases(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return tuple(normalize_base_url(v) for v in value)

    @model_validator(mode="after")
    def _validate(self) -> Self:
        problems: list[str] = []
        missing = APP_STATE_SUBJECT_TYPES - self.subject_types
        if missing:
            problems.append(f"app_state.subject_types must include {sorted(missing)}")
        if "valueString" not in self.extension_value_types:
            problems.append("app_state.extension_value_types must include valueString")
        bad = sorted(t for t in self.extension_value_types if not t.startswith("value"))
        if bad:
            problems.append(f"app_state.extension_value_types: not value elements {bad}")
        if self.retention_grace < timedelta(0):
            problems.append("app_state.retention_grace must not be negative")
        if problems:
            raise ConfigurationError(tuple(problems))
        return self


_BRAND_STATUSES: Final = frozenset(
    {"active", "inactive", "suspended", "error", "off", "entered-in-error", "test"}
)


class BrandSeed(BaseModel):
    """Brand data loaded into an empty brand store at startup (feature 008 clarification Q2).

    The shape is the admin API's (contracts/admin-api.md): ``bundles`` are ``BrandBundleIn``
    objects with ``brands`` (``BrandIn``) and ``endpoints`` (``EndpointIn``), and ``links`` are
    ``LinkIn`` objects. A seed can therefore be exported from one environment and loaded into
    another. It is validated with the rest of the settings.
    """

    model_config = _FROZEN

    bundles: tuple[dict[str, JsonValue], ...] = ()
    """``BrandBundleIn`` objects, each with ``brands`` and ``endpoints`` lists."""
    links: tuple[dict[str, JsonValue], ...] = ()
    """``LinkIn`` objects: each served FHIR endpoint's bundle and primary brand identifier."""


class BrandSettings(BaseModel):
    """SMART user-access brands (brands.html, STU; feature 008 data-model.md §5).

    Attributes:
        enabled: Publish Brand Bundles and derive discovery brand fields from them.
        base_url: Absolute https URL under which bundles are served as ``{base_url}/{id}.json``;
            its path is the router prefix. Required when enabled.
        max_age: ``Cache-Control: max-age`` of bundle responses; None uses
            ``discovery_max_age``.
        refresh_interval: How often the background task re-checks the store (at least 10 s).
        revision_check_interval: How long a request may serve a snapshot before checking the
            store revision again (0-60 s; 0 checks on every request; FR-029).
        published_statuses: Brand and endpoint statuses that are published; must include
            ``active``.
        seed: Data loaded into an empty store at startup; ignored once the store holds data.
    """

    model_config = _FROZEN

    enabled: bool = False
    base_url: str | None = None
    max_age: int | None = Field(default=None, ge=0)
    refresh_interval: timedelta = timedelta(seconds=300)
    revision_check_interval: timedelta = timedelta(seconds=1)
    published_statuses: frozenset[str] = frozenset({"active"})
    seed: BrandSeed | None = None

    @model_validator(mode="after")
    def _validate(self) -> Self:
        problems: list[str] = []
        if self.refresh_interval < timedelta(seconds=10):
            problems.append("brands.refresh_interval must be at least 10 seconds")
        if not timedelta(0) <= self.revision_check_interval <= timedelta(seconds=60):
            problems.append("brands.revision_check_interval must be between 0 and 60 seconds")
        if "active" not in self.published_statuses:
            problems.append("brands.published_statuses must include 'active'")
        unknown = sorted(self.published_statuses - _BRAND_STATUSES)
        if unknown:
            problems.append(f"brands.published_statuses: unknown statuses {unknown}")
        if self.enabled and self.base_url is None:
            problems.append("brands.enabled requires brands.base_url")
        if problems:
            raise ConfigurationError(tuple(problems))
        return self


class AuthorizationServerSettings(BaseModel):
    """The authorization server shared by one or more FHIR endpoints (FR-001…FR-010, FR-033)."""

    model_config = _FROZEN

    token_endpoint: str
    """Absolute URL of the token endpoint."""
    issuer: str | None = None
    """Issuer identifier of tokens; required for OpenID Connect (``sso-openid-connect``)."""
    authorization_endpoint: str | None = None
    """Absolute URL of the authorization endpoint; required for launch capabilities."""
    jwks_uri: str | None = None
    """Absolute URL where the token-signing public keys are published."""
    registration_endpoint: str | None = None
    """Absolute URL of dynamic client registration, advertised in discovery."""
    introspection_endpoint: str | None = None
    """Absolute URL of RFC 7662 token introspection; set it only when the endpoint is mounted."""
    revocation_endpoint: str | None = None
    """Absolute URL of RFC 7009 token revocation; set it only when the endpoint is mounted."""
    management_endpoint: str | None = None
    """URL where users manage their authorizations, advertised in discovery."""
    capabilities: frozenset[str] = frozenset()
    """SMART capabilities of every FHIR endpoint, unless the endpoint overrides them."""
    backend_services_enabled: bool = False
    """Accept the ``client_credentials`` grant for backend services."""
    token_endpoint_auth_signing_alg_values_supported: tuple[str, ...] = ("RS384", "ES384")
    """Algorithms accepted for ``private_key_jwt`` client assertions."""
    extra_grant_types: tuple[str, ...] = ()
    """Grant types advertised in addition to those derived from the capabilities."""
    extra_auth_methods: tuple[str, ...] = ()
    """Client authentication methods advertised in addition to the derived ones."""
    response_types_supported: tuple[str, ...] = ("code",)
    """Accepted ``response_type`` values."""
    discovery_max_age: int = Field(default=3600, ge=0)
    """``Cache-Control: max-age`` of the discovery document, in seconds."""
    endpoints: tuple[FhirEndpointSettings, ...] = Field(min_length=1)
    """The FHIR base URLs this server authorizes access to."""
    registration: RegistrationSettings = Field(default_factory=RegistrationSettings)
    """Dynamic client registration."""
    jwks_fetch: JwksFetchSettings = Field(default_factory=JwksFetchSettings)
    """Limits for fetching client JWK Sets."""
    allow_http_loopback: bool = False
    """Accept ``http://localhost`` URLs (development only; the IG requires TLS)."""
    allow_non_system_scopes_for_backend: bool = False
    """Let backend-services clients hold ``patient/`` or ``user/`` scopes."""
    tokens: TokenSettings = Field(default_factory=TokenSettings)
    """Token lifetimes and algorithms."""
    session: SessionSettings = Field(default_factory=SessionSettings)
    """Sign-in session, transaction, launch and consent lifetimes."""
    keys: KeySettings | None = None
    """Required only by :class:`fracm.keys.DatabaseKeyProvider`."""
    ui: UiSettings = Field(default_factory=UiSettings)
    """The default sign-in, patient-picker and consent pages."""
    app_state: AppStateSettings = Field(default_factory=AppStateSettings)
    """SMART App State (experimental, feature 006)."""
    brands: BrandSettings = Field(default_factory=BrandSettings)
    """SMART user-access brands (feature 008)."""

    @property
    def cookie_secure(self) -> bool:
        """Return whether cookies are marked ``Secure`` (never in http loopback development)."""
        return self.session.cookie_secure and not self.allow_http_loopback

    # ------------------------------------------------------------------ derived values
    def configured_capabilities(self, endpoint: FhirEndpointSettings) -> frozenset[str]:
        """Return the capabilities configured for ``endpoint`` (without derived ones)."""
        caps = endpoint.capabilities if endpoint.capabilities is not None else self.capabilities
        return frozenset(caps)

    def effective_capabilities(self, endpoint: FhirEndpointSettings) -> frozenset[str]:
        """Return the endpoint's capabilities, falling back to the deployment default.

        ``smart-app-state`` is added for endpoints App State serves when it is enabled.
        """
        caps = self.configured_capabilities(endpoint)
        if self.serves_app_state(endpoint):
            caps |= {Capability.SMART_APP_STATE.value}
        return caps

    @property
    def app_state_bases(self) -> tuple[str, ...]:
        """Return the FHIR base URLs App State serves (empty when it is disabled)."""
        if not self.app_state.enabled:
            return ()
        return self.app_state.fhir_base_urls or tuple(e.base_url for e in self.endpoints)

    def serves_app_state(self, endpoint: FhirEndpointSettings) -> bool:
        """Return whether App State is enabled for ``endpoint`` (experimental)."""
        return endpoint.base_url in self.app_state_bases

    def associated_endpoints(
        self, endpoint: FhirEndpointSettings
    ) -> tuple[AssociatedEndpoint, ...]:
        """Return the endpoint's associated endpoints, plus App State's own address.

        When App State serves ``endpoint`` at its own ``url`` (feature 006 FR-001), that URL is
        listed with ``smart-app-state``, merged into a configured entry for the same URL.
        """
        entries = list(endpoint.associated_endpoints)
        url = self.app_state.url
        if url is None or not self.serves_app_state(endpoint):
            return tuple(entries)
        cap = Capability.SMART_APP_STATE.value
        for i, entry in enumerate(entries):
            if entry.url == url:
                merged = tuple(sorted({*entry.capabilities, cap}))
                entries[i] = AssociatedEndpoint(url=url, capabilities=merged)
                return tuple(entries)
        return (*entries, AssociatedEndpoint(url=url, capabilities=(cap,)))

    def grant_types_supported(self, endpoint: FhirEndpointSettings) -> tuple[str, ...]:
        """Return the sorted grant types for ``endpoint`` (data-model.md §1)."""
        caps = self.effective_capabilities(endpoint)
        grants = set(self.extra_grant_types)
        if caps & LAUNCH_CAPABILITIES:
            grants.add(GrantType.AUTHORIZATION_CODE)
        if caps & {Capability.PERMISSION_OFFLINE, Capability.PERMISSION_ONLINE}:
            grants.add(GrantType.REFRESH_TOKEN)
        if self.backend_services_enabled:
            grants.add(GrantType.CLIENT_CREDENTIALS)
        return tuple(sorted(str(g) for g in grants))

    def token_endpoint_auth_methods_supported(
        self, endpoint: FhirEndpointSettings
    ) -> tuple[str, ...]:
        """Return the sorted client authentication methods for ``endpoint``."""
        caps = self.effective_capabilities(endpoint)
        methods = {str(m) for c, m in _DERIVED_AUTH_METHODS.items() if c in caps}
        methods.update(self.extra_auth_methods)
        return tuple(sorted(methods))

    @property
    def code_challenge_methods_supported(self) -> tuple[str, ...]:
        """Return the PKCE methods. Always ``("S256",)``: SMART forbids ``plain``."""
        return ("S256",)

    def endpoint_for(self, base_url: str) -> FhirEndpointSettings | None:
        """Return the endpoint whose normalised base URL equals ``base_url``, if any."""
        wanted = normalize_base_url(base_url)
        return next((e for e in self.endpoints if e.base_url == wanted), None)

    # ------------------------------------------------------------------ validation
    @model_validator(mode="after")
    def _validate(self) -> Self:
        problems = [
            *self._url_problems(),
            *self._endpoint_problems(),
            *self._global_problems(),
            *self._brand_seed_problems(),
        ]
        if problems:
            raise ConfigurationError(tuple(problems))
        return self

    def _url_problems(self) -> list[str]:
        urls = {
            "token_endpoint": self.token_endpoint,
            "issuer": self.issuer,
            "authorization_endpoint": self.authorization_endpoint,
            "jwks_uri": self.jwks_uri,
            "registration_endpoint": self.registration_endpoint,
            "introspection_endpoint": self.introspection_endpoint,
            "revocation_endpoint": self.revocation_endpoint,
            "management_endpoint": self.management_endpoint,
        }
        urls["app_state.url"] = self.app_state.url
        urls["brands.base_url"] = self.brands.base_url
        for endpoint in self.endpoints:
            urls[f"endpoint {endpoint.base_url!r} base_url"] = endpoint.base_url
            urls[f"endpoint {endpoint.base_url!r} user_access_brand_bundle"] = (
                endpoint.user_access_brand_bundle
            )
        return [
            problem
            for name, url in urls.items()
            if url is not None
            and (problem := _url_problem(name, url, allow_http_loopback=self.allow_http_loopback))
        ]

    def _endpoint_problems(self) -> list[str]:
        problems: list[str] = []
        seen: set[str] = set()
        for endpoint in self.endpoints:
            label = f"endpoint {endpoint.base_url!r}"
            if endpoint.base_url in seen:
                problems.append(f"{label}: duplicate base_url")
            seen.add(endpoint.base_url)
            caps = self.effective_capabilities(endpoint)
            problems.extend(f"{label}: {p}" for p in self._capability_problems(caps))
            if endpoint.scopes_supported is not None:
                problems.extend(
                    f"{label}: invalid scope {issue.token!r} in scopes_supported ({issue.code})"
                    for issue in endpoint.scopes_supported.errors
                )
            problems.extend(
                f"{label}: extension field {key!r} collides with a standard discovery field"
                for key in sorted(endpoint.extensions)
                if key in STANDARD_DISCOVERY_FIELDS
            )
        return problems

    def _capability_problems(self, caps: frozenset[str]) -> list[str]:
        problems: list[str] = []
        for cap in sorted(caps):
            try:
                parse_capability(cap)
            except ValueError as exc:
                problems.append(str(exc))
        if not caps & CLIENT_CAPABILITIES:
            problems.append("enable at least one client-* capability")
        if caps & LAUNCH_CAPABILITIES and self.authorization_endpoint is None:
            problems.append("launch-ehr/launch-standalone require authorization_endpoint")
        if Capability.SSO_OPENID_CONNECT in caps:
            if self.issuer is None:
                problems.append("sso-openid-connect requires issuer")
            if self.jwks_uri is None:
                problems.append("sso-openid-connect requires jwks_uri")
        if Capability.CLIENT_CONFIDENTIAL_ASYMMETRIC in caps and not (
            {"RS384", "ES384"} & set(self.token_endpoint_auth_signing_alg_values_supported)
        ):
            problems.append(
                "private_key_jwt requires RS384 or ES384 in "
                "token_endpoint_auth_signing_alg_values_supported"
            )
        for extra in self.extra_auth_methods:
            needed = _EXTRA_AUTH_REQUIRES.get(extra)
            if needed is not None and needed not in caps:
                problems.append(f"extra auth method {extra!r} requires {needed}")
        return problems

    def _global_problems(self) -> list[str]:
        problems: list[str] = []
        all_caps = set[str]().union(*(self.effective_capabilities(e) for e in self.endpoints))
        if self.backend_services_enabled and (
            Capability.CLIENT_CONFIDENTIAL_ASYMMETRIC not in all_caps
        ):
            problems.append(
                "backend_services_enabled requires an endpoint with client-confidential-asymmetric"
            )
        unknown_algs = set(self.token_endpoint_auth_signing_alg_values_supported) - (
            SIGNING_ALGORITHMS
        )
        if unknown_algs:
            problems.append(f"unsupported signing algorithms: {sorted(unknown_algs)}")
        problems.extend(
            f"extra_grant_types: {g!r} is derived from capabilities and cannot be added"
            for g in self.extra_grant_types
            if g in {str(v) for v in GrantType}
        )
        problems.extend(
            f"extra_auth_methods: {m!r} is derived from capabilities and cannot be added"
            for m in self.extra_auth_methods
            if m in {str(v) for v in _DERIVED_AUTH_METHODS.values()}
        )
        if self.tokens.offline_refresh_idle > self.tokens.offline_refresh_lifetime:
            problems.append("tokens.offline_refresh_idle must not exceed offline_refresh_lifetime")
        if self.session.idle_timeout > self.session.absolute_timeout:
            problems.append("session.idle_timeout must not exceed session.absolute_timeout")
        if self.ui.default_locale not in self.ui.locales:
            problems.append(f"ui.default_locale {self.ui.default_locale!r} is not in ui.locales")
        if self.response_types_supported != ("code",):
            problems.append("response_types_supported must be exactly ['code']")
        problems.extend(self._registration_problems())
        known = {e.base_url for e in self.endpoints}
        problems.extend(
            f"app_state.fhir_base_urls: unknown endpoint {url!r}"
            for url in self.app_state.fhir_base_urls
            if url not in known
        )
        return problems

    def _brand_seed_problems(self) -> list[str]:
        """Validate ``brands.seed`` against the brand rules (feature 008 FR-028)."""
        brands = self.brands
        if not brands.enabled or brands.seed is None or brands.base_url is None:
            return []
        # Imported here: fracm.brands imports this module.
        from fracm.brands.codec import seed_from_json  # noqa: PLC0415
        from fracm.brands.errors import BrandDataError  # noqa: PLC0415
        from fracm.brands.rules import served_endpoints, validate  # noqa: PLC0415

        try:
            seed = seed_from_json(brands.seed.model_dump(mode="json"))
        except BrandDataError as exc:
            return [f"brands.seed {i.path}: {i.code}" for i in exc.issues]
        issues = validate(
            seed.as_data(),
            served=served_endpoints(self.endpoints),
            published_statuses=brands.published_statuses,
            base_url=brands.base_url,
            allow_http_loopback=self.allow_http_loopback,
        )
        return [f"brands.seed {i.path}: {i.code}" for i in issues if i.severity == "error"]

    def _registration_problems(self) -> list[str]:
        reg = self.registration
        problems: list[str] = []
        if reg.enabled and self.registration_endpoint is None:
            problems.append("registration.enabled requires registration_endpoint")
        needed = {"default", reg.open_profile} | {i.profile for i in reg.trusted_statement_issuers}
        problems.extend(
            f"registration profile {name!r} is not defined"
            for name in sorted(needed - set(reg.profiles))
        )
        for issuer in reg.trusted_statement_issuers:
            if (issuer.jwks is None) == (issuer.jwks_uri is None):
                problems.append(
                    f"trusted issuer {issuer.iss!r}: set exactly one of jwks and jwks_uri"
                )
            bad = set(issuer.algorithms) - SIGNING_ALGORITHMS
            if bad:
                problems.append(
                    f"trusted issuer {issuer.iss!r}: unsupported algorithms {sorted(bad)}"
                )
        for name, profile in sorted(reg.profiles.items()):
            if profile.scope_ceiling is not None:
                problems.extend(
                    f"registration profile {name!r}: invalid scope {issue.token!r}"
                    for issue in profile.scope_ceiling.errors
                )
            if profile.audience_ceiling is not None:
                known = {e.base_url for e in self.endpoints}
                problems.extend(
                    f"registration profile {name!r}: unknown audience {aud!r}"
                    for aud in sorted(profile.audience_ceiling - known)
                )
        return problems


# --- resource-server guard (feature 005, data-model.md §1) --------------------------------------

_MIB = 1024 * 1024

GuardValidation = Literal["in-process", "introspection", "local-jwt"]
"""How the guard validates tokens (research R4). There is deliberately no default."""


class GuardEndpoint(BaseModel):
    """A FHIR base URL protected by the guard.

    Attributes:
        base_url: The FHIR base URL, normalised.
        fhir_version: The FHIR release served.
        excluded_paths: Paths under the base URL that the guard passes through untouched,
            relative and without a leading slash (for example ``("Basic",)`` when App State is
            mounted under the FHIR base, feature 006 research R10). The handler behind them
            must enforce its own access control.
    """

    model_config = _FROZEN

    base_url: str
    fhir_version: FhirVersion = FhirVersion.R4
    excluded_paths: tuple[str, ...] = ()

    @field_validator("base_url", mode="after")
    @classmethod
    def _normalize(cls, value: str) -> str:
        return normalize_base_url(value)

    @field_validator("excluded_paths", mode="after")
    @classmethod
    def _check_excluded(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        for path in value:
            segments = path.split("/")
            if any(s in {"", ".", ".."} or "%" in s for s in segments):
                msg = (
                    f"excluded path {path!r} must be relative, without empty, '.', '..' "
                    "or encoded segments"
                )
                raise ValueError(msg)
        return value

    def excludes(self, path: str) -> bool:
        """Return whether ``path`` (a full request path under this base) is excluded."""
        if path != self.path and not path.startswith(f"{self.path}/"):
            return False
        rest = path[len(self.path) :].removeprefix("/")
        segments = [unquote(s) for s in rest.split("/")]
        if any(s in {".", ".."} or "/" in s for s in segments) or "" in segments[:-1]:
            return False  # never exclude a path that could resolve elsewhere; guard it
        return any(rest == e or rest.startswith(f"{e}/") for e in self.excluded_paths)

    @property
    def path(self) -> str:
        """Return the path component of ``base_url`` (empty for a root URL)."""
        return urlsplit(self.base_url).path


class GuardSettings(BaseModel):
    """Configuration of the resource-server guard (feature 005, FR-001 to FR-006, FR-019).

    It is independent of :class:`AuthorizationServerSettings`, because the guard may run in a
    FHIR server without the authorization server.
    """

    model_config = _FROZEN

    issuer: str
    """Issuer of the access tokens the guard accepts."""
    endpoints: tuple[GuardEndpoint, ...] = Field(min_length=1)
    """The FHIR base URLs the guard protects."""
    validation: GuardValidation
    """How tokens are validated: ``in-process``, ``introspection`` or ``local-jwt``."""
    introspection_endpoint: str | None = None
    """Introspection URL; required for ``introspection`` validation."""
    resource_server_credential: SecretStr | None = None
    """This FHIR server's credential for introspection; required for ``introspection``."""
    jwks_uri: str | None = None
    """Token-signing keys of the authorization server, for ``local-jwt`` validation."""
    introspection_cache_seconds: int = Field(default=0, ge=0, le=60)
    """Reuse an active introspection answer for at most this long (FR-003; 0 = never)."""
    leeway_seconds: int = Field(default=0, ge=0, le=60)
    """Accept tokens this long after ``exp`` (local JWT validation only)."""
    timeout_seconds: float = Field(default=2.0, gt=0, le=30)
    """Timeout of calls to the authorization server; on timeout the guard answers 503."""
    max_body_bytes: int = Field(default=10 * _MIB, ge=1024)
    """Largest request body the guard reads to check writes; larger bodies are refused."""
    allow_query_token: bool = False
    """Accept ``access_token`` in the query string (RFC 6750 §2.3; discouraged)."""
    allow_form_token: bool = False
    """Accept ``access_token`` in a form body (RFC 6750 §2.2)."""
    allow_http_loopback: bool = False
    """Accept ``http://localhost`` URLs (development only)."""

    def endpoint_for_path(self, path: str) -> GuardEndpoint | None:
        """Return the endpoint whose base path is ``path`` or a prefix of it, if any.

        The longest matching base path wins, so nested base URLs are told apart.
        """
        matches = [
            e
            for e in self.endpoints
            if path == e.path or path.startswith(f"{e.path}/") or (not e.path and path)
        ]
        return max(matches, key=lambda e: len(e.path), default=None)

    @model_validator(mode="after")
    def _validate(self) -> Self:
        problems: list[str] = []
        urls = {"issuer": self.issuer}
        urls |= {
            name: value
            for name, value in (
                ("introspection_endpoint", self.introspection_endpoint),
                ("jwks_uri", self.jwks_uri),
            )
            if value is not None
        }
        urls |= {f"endpoint {e.base_url!r}": e.base_url for e in self.endpoints}
        problems += [
            problem
            for name, url in urls.items()
            if (problem := _url_problem(name, url, allow_http_loopback=self.allow_http_loopback))
        ]
        seen = [e.base_url for e in self.endpoints]
        problems += [
            f"duplicate endpoint {u!r}" for u in sorted({u for u in seen if seen.count(u) > 1})
        ]
        if self.validation == "introspection":
            if self.introspection_endpoint is None:
                problems.append("validation 'introspection' requires introspection_endpoint")
            if self.resource_server_credential is None:
                problems.append("validation 'introspection' requires resource_server_credential")
        if problems:
            raise ConfigurationError(tuple(problems))
        return self
