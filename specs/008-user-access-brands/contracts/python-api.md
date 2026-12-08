# Python API: `fracm.brands`

Every name below is exported from `fracm.brands.__all__` unless another module is given.
User-access brands are STU in SMART v2.2.0, not experimental, so nothing here carries an
experimental marking.

## Model (pure; no FastAPI, SQLAlchemy or pydantic)

```python
class BrandStatus(StrEnum): ACTIVE = "active"; INACTIVE = "inactive"
class EndpointStatus(StrEnum): ACTIVE; SUSPENDED; ERROR; OFF; ENTERED_IN_ERROR; TEST
class BrandCategory(StrEnum):            # user-access-category value set
    PROVIDER = "prov"; INSURANCE = "ins"; LABORATORY = "laboratory"; IMAGING = "imaging"
    PHARMACY = "pharmacy"; NETWORK = "health-information-network"
    AGGREGATOR = "health-data-aggregator"
    @property
    def display(self) -> str: ...
class DataAbsentReason(StrEnum): ASKED_UNKNOWN = "asked-unknown"; ASKED_DECLINED = "asked-declined"

@dataclass(frozen=True, slots=True)
class Absent: reason: DataAbsentReason
@dataclass(frozen=True, slots=True)
class Identifier: value: str; system: str | None = None
@dataclass(frozen=True, slots=True)
class Address: lines: tuple[str, ...] = (); city: str | None = None; state: str | None = None
               postal_code: str | None = None; country: str | None = None
@dataclass(frozen=True, slots=True)
class Logo: url: str; license_url: str | None = None
@dataclass(frozen=True, slots=True)
class Portal: endpoints: tuple[str, ...]; name: str | Absent | None = None
              description: str | None = None; url: str | Absent | None = None
              logo: Logo | None = None
@dataclass(frozen=True, slots=True)
class Brand: bundle_id: str; id: str; name: str; website: str | Absent
             status: BrandStatus = BrandStatus.ACTIVE; aliases: tuple[str, ...] = ()
             identifiers: tuple[Identifier, ...] = (); addresses: tuple[Address, ...] = ()
             categories: tuple[BrandCategory, ...] = (); logo: Logo | None = None
             related_bundles: tuple[str, ...] = (); part_of: str | None = None
             portals: tuple[Portal, ...] = (); extra_endpoints: tuple[str, ...] = ()
             version: int = 0; created_at: datetime | None = None
             updated_at: datetime | None = None
    @property
    def endpoint_ids(self) -> tuple[str, ...]: ...   # derived Organization.endpoint (R8)
@dataclass(frozen=True, slots=True)
class BrandEndpoint: bundle_id: str; id: str; configuration_urls: tuple[str, ...]
                     status: EndpointStatus = EndpointStatus.ACTIVE
                     served_base_url: str | None = None; address: str | None = None
                     fhir_versions: tuple[str, ...] = (); name: str | None = None
                     version: int = 0; created_at: datetime | None = None
                     updated_at: datetime | None = None
@dataclass(frozen=True, slots=True)
class BrandBundle: id: str; name: str; url: str | None = None; resource_base: str | None = None
                   changed_at: datetime | None = None; version: int = 0
                   created_at: datetime | None = None; updated_at: datetime | None = None
@dataclass(frozen=True, slots=True)
class DiscoveryLink: fhir_base_url: str; bundle_id: str; identifier: Identifier | None = None
                     version: int = 0; updated_at: datetime | None = None
@dataclass(frozen=True, slots=True)
class BrandData: revision: int; bundles: tuple[BrandBundle, ...]; brands: tuple[Brand, ...]
                 endpoints: tuple[BrandEndpoint, ...]; links: tuple[DiscoveryLink, ...]
```

`fracm.brands.codec` converts each entity to and from the admin JSON representation:
`to_json(entity) -> dict[str, JsonValue]`, and `brand_from_json`, `endpoint_from_json`,
`bundle_from_json` and `link_from_json`. Malformed input raises `BrandDataError` carrying
`issues`. The admin API, the seed and the SQL `document` column all use this codec.

## Rules and rendering (pure)

```python
class Severity(StrEnum): ERROR = "error"; WARNING = "warning"
@dataclass(frozen=True, slots=True)
class BrandIssue: code: str; path: str; message: str; severity: Severity

@dataclass(frozen=True, slots=True)
class ServedEndpoint:                     # what rules/render need from settings
    base_url: str; fhir_version: FhirVersion; has_static_brand_fields: bool

def validate(data: BrandData, *, served: Sequence[ServedEndpoint],
             published_statuses: frozenset[str], base_url: str,
             allow_http_loopback: bool = False) -> list[BrandIssue]: ...     # data-model §3
def published_view(data: BrandData, published_statuses: frozenset[str]) -> BrandData: ...
def bundle_url(bundle: BrandBundle, base_url: str) -> str: ...
def render_bundle(data: BrandData, bundle_id: str, *, served: Sequence[ServedEndpoint],
                  base_url: str) -> dict[str, JsonValue]: ...        # published view in, FHIR out
def serialise(resource: Mapping[str, JsonValue]) -> bytes: ...   # canonical bytes (R2)
FHIR_VERSION_CODES: Mapping[FhirVersion, str]   # R4 -> "4.0.1", R5 -> "5.0.0"
```

## Store (replaceable; FR-027)

```python
@dataclass(frozen=True, slots=True)
class PutBundle: bundle: BrandBundle; expected_version: int | None   # None = create
@dataclass(frozen=True, slots=True)
class DeleteBundle: bundle_id: str; expected_version: int
@dataclass(frozen=True, slots=True)
class PutBrand: brand: Brand; expected_version: int | None
@dataclass(frozen=True, slots=True)
class DeleteBrand: bundle_id: str; brand_id: str; expected_version: int
@dataclass(frozen=True, slots=True)
class PutEndpoint: endpoint: BrandEndpoint; expected_version: int | None
@dataclass(frozen=True, slots=True)
class DeleteEndpoint: bundle_id: str; endpoint_id: str; expected_version: int
@dataclass(frozen=True, slots=True)
class PutLink: link: DiscoveryLink; expected_version: int | None
@dataclass(frozen=True, slots=True)
class DeleteLink: fhir_base_url: str; expected_version: int
BrandChange: TypeAlias = PutBundle | DeleteBundle | PutBrand | DeleteBrand | PutEndpoint | ...

class BrandStore(Protocol):
    # Obligations for every implementation, including integrator stores (FR-029, FR-003):
    # - revision() MUST return a different value after any change to the data load() returns,
    #   whether made through commit() or directly in the backing storage. The publisher skips
    #   loading while the revision is unchanged, so a change without a new revision is never
    #   published.
    # - Every change MUST also set changed_at on each bundle it touches (data-model.md §4);
    #   it becomes Bundle.timestamp.
    async def revision(self) -> int: ...
    async def load(self) -> BrandData: ...
    async def commit(self, changes: Sequence[BrandChange], *, expected_revision: int,
                     now: datetime) -> int: ...
        # atomic: all or nothing. Sets version (+1 or 1), timestamps, and changed_at of every
        # touched bundle; returns the new revision.
        # Raises BrandStoreConflict (revision moved), BrandVersionConflict(kind, id) (stale
        # expected_version), BrandNotFound(kind, id), BrandAlreadyExists(kind, id),
        # BundleNotEmpty(bundle_id).

class InMemoryBrandStore: ...
class SqlBrandStore:                       # fracm.db.repositories.brands
    def __init__(self, engine: AsyncEngine) -> None: ...
```

## Publisher

```python
@dataclass(frozen=True, slots=True)
class PublishedBundle: bundle_id: str; url: str; body: bytes; gzip_body: bytes
                       etag: str; timestamp: datetime
@dataclass(frozen=True, slots=True)
class PublishedSnapshot: generation: int; revision: int
                         bundles: Mapping[str, PublishedBundle]        # by bundle id
                         links: Mapping[str, tuple[str, Identifier | None]]
                         # fhir_base_url -> (bundle url, identifier)
                         warnings: tuple[BrandIssue, ...]

class BrandPublisher:
    def __init__(self, *, settings: AuthorizationServerSettings, store: BrandStore,
                 events: Sequence[BrandEventListener] = (), clock: Clock | None = None) -> None: ...
    @property
    def snapshot(self) -> PublishedSnapshot: ...      # raises BrandPublicationError before the first success
    async def refresh(self, *, force: bool = False) -> bool: ...
        # True when a new snapshot was published; on invalid data keeps the old one (or none
        # before the first success), emits BrandPublicationFailed and returns False
        async def maybe_refresh(self) -> None: ...        # refresh() at most once per
        # settings.brands.revision_check_interval; single flight; called before serving
    async def refresh_forever(self) -> None: ...      # every settings.brands.refresh_interval
```

## Service (admin operations; framework-free)

```python
class BrandService:
    def __init__(self, *, publisher: BrandPublisher, store: BrandStore,
                 events: Sequence[BrandEventListener] = (), clock: Clock | None = None) -> None: ...
    async def seed_if_empty(self, seed: BrandSeed | None) -> bool: ...   # clarification Q2
    async def list_bundles(self) -> list[BrandBundle]: ...
    async def get_bundle(self, bundle_id: str) -> BrandBundle: ...
    async def put_bundle(self, bundle: BrandBundle, *, expected_version: int | None,
                         admin: str | None = None) -> BrandBundle: ...
    async def delete_bundle(self, bundle_id: str, *, expected_version: int,
                            admin: str | None = None) -> None: ...
    # same shape for brands (list_brands(bundle_id), get_brand, put_brand, delete_brand),
    # endpoints (list/get/put/delete_endpoint) and links (list/get/put/delete_link)
    async def preview(self, bundle_id: str) -> tuple[dict[str, JsonValue], list[BrandIssue]]: ...
```

Each write follows the same steps:
1. Load the snapshot.
2. Apply the change in memory and run `validate`. Errors raise
   `BrandValidationError(issues)`, and nothing is stored.
3. `commit(expected_revision=snapshot.revision)`. On `BrandStoreConflict`, retry the whole
   write up to 3 times, then raise.
4. `publisher.refresh()`.
5. Emit `BrandDataChanged`.

## Events

```python
@dataclass(frozen=True, slots=True)
class BrandPublished: generation: int; bundle_ids: tuple[str, ...]
@dataclass(frozen=True, slots=True)
class BrandPublicationFailed: issues: tuple[BrandIssue, ...]   # codes/paths only in logs
@dataclass(frozen=True, slots=True)
class BrandDataChanged: kind: Literal["bundle", "brand", "endpoint", "link"]
                        bundle_id: str | None; entity_id: str
                        action: Literal["created", "updated", "deleted"]; admin: str | None
BrandEvent: TypeAlias = BrandPublished | BrandPublicationFailed | BrandDataChanged
class BrandEventListener(Protocol):
    async def __call__(self, event: BrandEvent) -> None: ...
```

## Errors (all subclass `fracm.errors.FracmError`)

`BrandDataError(issues)`, `BrandValidationError(issues)`, `BrandNotFound(kind, id)`,
`BrandAlreadyExists(kind, id)`, `BrandVersionConflict(kind, id)`, `BrandIfMatchRequired(kind, id)`, `BrandStoreConflict`,
`BundleNotEmpty(bundle_id)`, `BrandPublicationError(issues)`.

## Settings (`fracm.config`)

`BrandSettings` and `BrandSeed` (data-model §5) are added. `AuthorizationServerSettings` gains
`brands: BrandSettings = BrandSettings()`. When `brands.enabled` and `brands.seed` is set,
`_validate` runs `fracm.brands.rules.validate` on the seed, and every error is a
`ConfigurationError` entry prefixed `brands.seed`.

## HTTP wiring

```python
# fracm.brands.router
def brand_bundle_router(publisher: BrandPublisher) -> APIRouter: ...
    # GET/HEAD/OPTIONS {path of brands.base_url}/{bundle_id}.json
def brand_bundle_route(publisher: BrandPublisher, bundle_id: str, *, path: str) -> APIRouter: ...
    # explicit mount for a bundle with its own url (FR-001)

# fracm.discovery
def build_smart_configuration(settings, endpoint, *,
                              brand_link: tuple[str, Identifier | None] | None = None) -> dict: ...
def discovery_router(settings, *, path_prefix: str = "",
                     brands: BrandPublisher | None = None) -> APIRouter: ...

# fracm.admin
def admin_router(..., brands: BrandService | None = None) -> APIRouter: ...

# fracm.server
def smart_server(..., brand_store: BrandStore | None = None,
                 brand_events: Sequence[BrandEventListener] = ()) -> SmartServer: ...
    # brands.enabled without brand_store -> ConfigurationError (no silent memory default)
SmartServer.brands: BrandService | None
SmartServer.brand_publisher: BrandPublisher | None
        # startup(): seed_if_empty, then the first refresh; a failure leaves bundles at 503 and
    # discovery without brand fields (seed errors are ConfigurationErrors at settings build)
    # lifespan: refresh_forever alongside the key check
```
