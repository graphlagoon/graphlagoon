import json
import logging
import os
from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field
from functools import lru_cache
from typing import Literal, Optional

logger = logging.getLogger(__name__)


class Settings(BaseSettings):
    """Graph Lagoon Studio configuration settings.

    All environment variables use the GRAPH_LAGOON_ prefix to avoid conflicts.
    Example: GRAPH_LAGOON_DATABRICKS_MODE=true
    """

    model_config = SettingsConfigDict(
        env_prefix="GRAPH_LAGOON_",
        env_file=".env",
        env_file_encoding="utf-8",
    )

    # Local sql-warehouse (dev mode)
    sql_warehouse_url: str = Field(
        default="http://localhost:8001",
        description="URL for local sql-warehouse (dev mode)",
    )

    # Database (optional - can be disabled)
    database_url: Optional[str] = Field(
        default="postgresql+asyncpg://sgraph:sgraph@localhost:5432/sgraph",
        description="PostgreSQL connection URL",
    )
    database_enabled: bool = Field(
        default=False, description="Enable database persistence"
    )
    database_pool_size: int = Field(
        default=10,
        description="Max persistent connections kept in the database pool",
    )
    database_max_overflow: int = Field(
        default=20,
        description="Extra connections allowed beyond pool_size under load",
    )
    database_pool_timeout: int = Field(
        default=30,
        description="Seconds to wait for a free connection before failing",
    )
    database_pool_recycle: int = Field(
        default=3600,
        description="Recycle pooled connections older than this many seconds",
    )

    # Lakebase (Databricks-managed PostgreSQL)
    lakebase_enabled: bool = Field(
        default=False,
        description="Enable Databricks Lakebase backend (implies database_enabled=True)",
    )
    lakebase_instance_name: Optional[str] = Field(
        default=None, description="Lakebase database instance name"
    )
    lakebase_database_name: Optional[str] = Field(
        default=None,
        description="Lakebase database name (defaults to instance name if not set)",
    )
    default_postgres_schema: Optional[str] = Field(
        default=None,
        description="PostgreSQL search_path schema for Lakebase (e.g. 'graphlagoon')",
    )

    # Sharing
    allowed_share_domains: Optional[str] = Field(
        default=None,
        description="Comma-separated list of domains allowed for wildcard sharing "
        "(e.g. 'stone.com.br,company.com'). "
        "When set, users can share with *@domain for listed domains.",
    )

    # Superusers
    superuser_emails: Optional[str] = Field(
        default=None,
        description="Comma-separated list of emails granted superuser access "
        "(full read/write/delete/share on all contexts, explorations, and "
        "query templates). E.g. 'admin@company.com,ops@company.com'.",
    )

    # Identity of the people calling the API (docs/guide/configuration.md,
    # "Access Control"). ``header`` trusts X-Forwarded-Email as the proxy set
    # it; ``databricks`` verifies every identity with the workspace.
    auth_mode: Literal["header", "databricks"] = Field(
        default="header",
        description="How people are identified. 'header': trust X-Forwarded-Email "
        "from the authenticating proxy (Databricks Apps, an SSO gateway). "
        "'databricks': verify the Databricks user token behind every identity "
        "(X-Forwarded-Access-Token next to the forwarded e-mail, a Bearer user "
        "token from the CLI, or the session of the app-hosted sign-in) against "
        "the workspace, and bind agent tokens to their owner's login.",
    )
    auth_identity_cache_ttl_seconds: int = Field(
        default=300,
        description="How long a verified identity is cached per token (keyed by the "
        "token's sha256; the token is never stored). Bounds the revocation lag.",
    )
    auth_identity_stale_max_seconds: int = Field(
        default=3600,
        description="How long an already-verified identity keeps serving while the "
        "workspace is unreachable. A cold cache fails closed (503).",
    )
    auth_oauth_client_id: Optional[str] = Field(
        default=None,
        description="OAuth client id of the Databricks App connection used by the "
        "app-hosted sign-in (auth_mode=databricks outside Databricks Apps). "
        "Defaults to DATABRICKS_CLIENT_ID from the environment.",
    )
    auth_oauth_client_secret: Optional[str] = Field(
        default=None,
        description="OAuth client secret of that App connection. Defaults to "
        "DATABRICKS_CLIENT_SECRET from the environment.",
    )
    auth_oauth_redirect_url: Optional[str] = Field(
        default=None,
        description="Redirect URL registered on the App connection. Unset: built "
        "from the request as {scheme}://{host}{prefix}/api/auth/callback.",
    )
    auth_session_secret: Optional[str] = Field(
        default=None,
        description="Secret that signs the sign-in session cookie. Required with "
        "auth_mode=databricks outside dev mode; in dev mode a per-process "
        "secret is generated (sessions end with the process).",
    )
    auth_session_hours: int = Field(
        default=8, description="Lifetime of a sign-in session, in hours"
    )
    # Claims from an identity layer in front of graphlagoon (Entra ID, Okta…),
    # handed over by the host's user_provider as an ExternalIdentity.
    auth_idp_email_must_match: bool = Field(
        default=True,
        description="When the host's user_provider returns an ExternalIdentity "
        "with idp_email, reject the request (401 IDENTITY_MISMATCH) if it differs "
        "from the e-mail graphlagoon uses: the IdP's claims must belong to the "
        "same person.",
    )
    auth_idp_claims_max_age_seconds: int = Field(
        default=28800,
        description="How long a user's last-seen IdP claims keep counting when "
        "that user is not on the request (agent tokens, the admin inspector, "
        "group shares). Older claims count as none.",
    )

    # Frontend defaults
    default_behaviors: Optional[str] = Field(
        default=None,
        description="JSON object of default graph behavior settings for the frontend "
        '(e.g. \'{"mapStylePan": false, "viewMode": "3d"}\'). '
        "Seeds the initial value of the Behaviors panel. Keys are passed through "
        "opaquely and merged over the frontend's own defaults, so any behavior the "
        "frontend supports can be set here without a backend change. Users can still "
        "change them in the panel, and a saved exploration overrides them.",
    )

    # General settings
    dev_mode: bool = Field(default=True, description="Enable development mode")
    port: int = Field(default=8000, description="Server port")
    api_docs_enabled: Optional[bool] = Field(
        default=None,
        description="Serve the OpenAPI spec and Swagger UI ({prefix}/docs, {prefix}/openapi.json, "
        "{prefix}/redoc), behind the same login as the API. Unset: on in dev mode, off otherwise.",
    )
    show_error_details: bool = Field(
        default=True,
        description="Show detailed error info (traceback, exception type) in API error responses",
    )

    # Databricks connection (production mode)
    databricks_mode: bool = Field(
        default=False,
        description="Enable Databricks mode (connect to Databricks SQL Warehouse)",
    )
    databricks_host: Optional[str] = Field(
        default=None,
        description="Databricks host (e.g., adb-123456789.0.azuredatabricks.net)",
    )
    databricks_token: Optional[str] = Field(
        default=None, description="Databricks personal access token"
    )
    databricks_warehouse_id: Optional[str] = Field(
        default=None, description="Databricks SQL warehouse ID"
    )
    databricks_catalog: Optional[str] = Field(
        default=None,
        description="Databricks catalog (required when databricks_mode=True)",
    )
    databricks_schema: Optional[str] = Field(
        default=None,
        description="Databricks schema (required when databricks_mode=True)",
    )
    catalog_schemas: Optional[str] = Field(
        default=None,
        description="Comma-separated catalog.schema pairs (e.g. 'cat1.schema1,cat2.schema2'). "
        "When set, list_datasets searches all specified pairs instead of just default_catalog/default_schema.",
    )
    enrichment_sources: Optional[str] = Field(
        default=None,
        description="Comma-separated catalog.schema or catalog.schema.table entries a "
        "context may also authorize as enrichment tables, on top of catalog_schemas "
        "(e.g. 'main.kyc,main.fraud.transactions'). Not offered for graph tables.",
    )
    allow_raw_sql_scripts: bool = Field(
        default=False,
        description="Allow BEGIN...END compound statements on the raw-SQL "
        "query path. Off by default: a Databricks script body may contain "
        "DML/DDL that the SELECT-only validator cannot inspect (EXECUTE "
        "IMMEDIATE runs SQL built at runtime), and table-scope checks cannot "
        "read inside one either. Enable ONLY with read-only Unity Catalog "
        "grants on the warehouse credential.",
    )
    databricks_tls_verify: bool = Field(
        default=True,
        description="Verify TLS certificates on the Databricks OAuth token "
        "exchange. Leave True; environments with an internal CA should point "
        "SSL_CERT_FILE at their bundle instead of disabling verification.",
    )
    max_query_rows: Optional[int] = Field(
        default=None,
        description="Server-side cap on rows returned by any warehouse "
        "statement (Databricks row_limit). None (default) preserves the "
        "query's own LIMIT behavior.",
    )

    # Permission groups (services.permissions / services.group_resolution)
    group_cache_ttl_seconds: int = Field(
        default=600,
        description="TTL in seconds for the Databricks group-membership (SCIM) "
        "cache used by permission groups. Stale entries are served when SCIM "
        "is unreachable.",
    )

    # AI agents acting for a user (03-arquitetura §8)
    agent_code_needs_review: bool = Field(
        default=True,
        description="Code an agent writes into a context (a right-click program table or open-url "
        "action, a cluster program, a custom metric) is saved held until a person turns it on; false "
        "saves it as written.",
    )
    agents_enabled: bool = Field(
        default=False,
        description="Allow personal agent tokens (Bearer glt_…). Off: token "
        "routes return 404 and agent tokens are rejected.",
    )
    agent_token_max_days: int = Field(
        default=90, description="Maximum validity, in days, of an agent token"
    )
    agent_rate_limit_per_minute: int = Field(
        default=120, description="Requests per minute allowed for each agent token"
    )
    # MCP over OAuth (docs/guide/agents-mcp-oauth.md): graphlagoon is the
    # authorization server; the person approves on a consent page behind the
    # app's normal login, and the client gets an agent token.
    mcp_oauth_enabled: bool = Field(
        default=False,
        description="Let MCP clients connect with OAuth (browser consent) instead "
        "of a pasted agent token. Needs agents_enabled and the 'mcp' extra.",
    )
    mcp_oauth_issuer_url: Optional[str] = Field(
        default=None,
        description="Public base URL of the app including the mount prefix, e.g. "
        "'https://graphs.example.com/graphlagoon'. HTTPS outside dev mode; in dev "
        "it defaults to http://localhost:{port}/graphlagoon.",
    )
    mcp_oauth_cimd_enabled: bool = Field(
        default=True,
        description="Accept Client ID Metadata Documents: a client_id that is an "
        "HTTPS URL to the client's own JSON metadata.",
    )
    mcp_oauth_dcr_enabled: bool = Field(
        default=True,
        description="Accept Dynamic Client Registration (POST /register, RFC 7591).",
    )
    mcp_oauth_redirect_hosts: str = Field(
        default="localhost,127.0.0.1",
        description="Comma-separated hosts a client may be redirected to after "
        "consent (any port). Add the hosts of web-based clients you allow.",
    )
    mcp_oauth_access_token_minutes: int = Field(
        default=60, description="Lifetime of an OAuth access token, in minutes"
    )
    mcp_oauth_refresh_days: int = Field(
        default=30,
        description="Lifetime of an OAuth connection (its refresh token), in days; "
        "capped by agent_token_max_days.",
    )

    @property
    def mcp_oauth_redirect_host_list(self) -> list[str]:
        return [h.strip().lower() for h in self.mcp_oauth_redirect_hosts.split(",") if h.strip()]

    agent_image_max_bytes: int = Field(
        default=2_000_000,
        description="PNG/JPEG/GIF/WebP items up to this size reach an agent as MCP image "
        "content in read_item (multimodal models read them); 0 = never.",
    )
    agent_upload_max_bytes: int = Field(
        default=10 * 1024 * 1024,
        description="Largest file (decoded bytes) an agent may add through the "
        "MCP upload_file tool, and the longest text it takes inline; "
        "bigger files go to the REST upload route. Capped by "
        "investigation_file_max_bytes.",
    )

    # Case storage (03-arquitetura §2.3): files, frozen sources, artifacts
    investigations_volume_path: Optional[str] = Field(
        default=None,
        description="Databricks Volume path for investigation files and artifacts. "
        "Defaults to an 'investigations' subdirectory of databricks_volume_path "
        "when that is set; otherwise files go to "
        "{exploration_snapshots_dir}/investigations.",
    )
    investigation_file_max_bytes: int = Field(
        default=200 * 1024 * 1024,
        description="Maximum size of one file uploaded to an investigation, and of an "
        "item's inline JSON body, in bytes",
    )
    investigation_html_scripts: Literal["none", "inline", "cdn"] = Field(
        default="cdn",
        description="Scripts in HTML items of a case (agent reports, slides), shown in an "
        "opaque-origin sandboxed iframe that never reaches the app: none (static HTML only), "
        "inline (the document's own scripts, no network) or cdn (also scripts and styles from "
        "cdnjs, jsdelivr and unpkg)",
    )
    exploration_overlay_max_bytes: int = Field(
        default=5 * 1024 * 1024,
        description="Maximum size of the user's layer of one exploration (its own nodes, "
        "edges and enrichment rows, as JSON), in bytes",
    )
    live_refresh_seconds: int = Field(
        default=5,
        ge=0,
        le=3600,
        description="How often an open exploration or case page asks GET /api/live whether "
        "an agent (or another tab) changed it, in seconds, only while the tab is visible; "
        "0 turns the live refresh off",
    )
    investigation_max_working_edges: int = Field(
        default=50_000,
        description="Ceiling of edges in an investigation's working graph in the "
        "browser (G4: fixed for the MVP, not measured)",
    )
    investigation_retention_years: int = Field(
        default=10,
        description="Years a case closed by a decision is retained (not deletable "
        "without a superuser's reason) after its decision",
    )
    enrichment_max_keys: int = Field(
        default=500, description="Maximum node keys in one enrichment lookup"
    )
    enrichment_max_rows: int = Field(
        default=5000, description="Maximum rows one enrichment lookup returns"
    )

    # Exploration snapshots (file-based graph state persistence)
    exploration_snapshots_dir: str = Field(
        default="./tmp/explorations",
        description="Local directory for exploration snapshot files (used when databricks_mode=False)",
    )
    databricks_volume_path: Optional[str] = Field(
        default=None,
        description="Databricks Volume path for snapshot storage "
        "(e.g. /Volumes/catalog/schema/volume/explorations). "
        "Required when databricks_mode=True and graph snapshots are saved.",
    )

    # Precomputed graphs (named graphs resolved by a registered provider)
    precomputed_graphs_enabled: bool = Field(
        default=True,
        description="Enable precomputed graphs (read is always allowed; writing "
        "and deleting through the API is restricted to superusers, see "
        "GRAPH_LAGOON_SUPERUSER_EMAILS, and only where the resolving provider "
        "declares those capabilities)",
    )
    precomputed_graphs_dir: str = Field(
        default="./tmp/precomputed-graphs",
        description="Local directory the built-in volume provider uses "
        "(when no volume path is configured)",
    )
    precomputed_graphs_volume_path: Optional[str] = Field(
        default=None,
        description="Databricks Volume path for precomputed graph storage "
        "(e.g. /Volumes/catalog/schema/volume/precomputed-graphs). Defaults to "
        "a 'precomputed-graphs' subdirectory of databricks_volume_path when "
        "that is set.",
    )
    precomputed_graphs_max_bytes: int = Field(
        default=200 * 1024 * 1024,
        description="Maximum compressed size of a single precomputed graph "
        "written through the volume provider, in bytes",
    )

    # Style presets (named style + label + layout settings, applied by URL)
    style_presets_enabled: bool = Field(
        default=True,
        description="Enable named style presets (style, labels and layout per context)",
    )
    style_presets_dir: str = Field(
        default="./tmp/style-presets",
        description="Local directory for style preset files "
        "(used when no preset volume path is configured)",
    )
    style_presets_volume_path: Optional[str] = Field(
        default=None,
        description="Databricks Volume path for style presets. Defaults to a "
        "'style-presets' subdirectory of databricks_volume_path when that is set.",
    )
    style_presets_max_per_context: int = Field(
        default=100,
        description="Maximum presets one context may hold. Presets are listed in "
        "full for the picker, so the count is bounded at write time rather than "
        "paginated at read time.",
    )

    # Custom (writer-authored) metrics — per-node/edge JavaScript evaluated in
    # the frontend's sandboxed worker. Two feature flags:
    custom_metrics_enabled: bool = Field(
        default=True,
        description="Enable custom metrics. False hides every definition from "
        "API responses and rejects writes of metric_definitions.",
    )
    custom_metrics_auto_run_enabled: bool = Field(
        default=True,
        description="Allow custom metrics flagged auto_run to evaluate "
        "automatically whenever a graph loads in a writer's browser. False "
        "makes every custom metric run only on demand (Recompute).",
    )

    # Warehouse timeout settings
    warehouse_http_timeout: float = Field(
        default=300.0,
        description="HTTP timeout (seconds) for individual warehouse API calls",
    )
    warehouse_wait_timeout: int = Field(
        default=300,
        description="Databricks wait_timeout (seconds) for SQL statement execution. "
        "Databricks holds the HTTP connection open for up to this duration "
        "before returning a PENDING state. Max allowed by Databricks is 50s "
        "for INLINE and no limit for EXTERNAL_LINKS polling flow.",
    )
    warehouse_max_poll_time: float = Field(
        default=900.0,
        description="Max time (seconds) to poll for query completion (default 15 min)",
    )
    warehouse_poll_interval: float = Field(
        default=2.0, description="Interval (seconds) between polling requests"
    )
    warehouse_chunk_concurrency: int = Field(
        default=8,
        description="Max concurrent chunk downloads for the EXTERNAL_LINKS "
        "result flow. Chunks are independent files in object storage, so "
        "downloading them in parallel cuts wall-clock for large results. "
        "Bounded to avoid hitting Databricks rate limits; set to 1 to force "
        "serial downloads.",
    )
    warehouse_submit_wait_timeout: int = Field(
        default=0,
        description="wait_timeout (seconds) used by the cancellable table-query "
        "submit path. Default 0 makes the submit asynchronous: Databricks "
        "returns a statement_id immediately (PENDING), so the Cancel button is "
        "available from the start of the spinner and the client polls for the "
        "result. A non-zero value (5-50s) trades that off for a fast path where "
        "queries finishing within the window return inline on the first call.",
    )

    # ── Amazon Neptune (openCypher) ──────────────────────────────────────
    #
    # Connection is server-level, exactly like the warehouse above: one cluster
    # per deployment, and a graph context only records that it is a "neptune"
    # context. Setting neptune_endpoint is what enables the datasource.
    neptune_endpoint: Optional[str] = Field(
        default=None,
        description="Neptune cluster endpoint host, without scheme "
        "(e.g. my-cluster.cluster-abc123.us-east-1.neptune.amazonaws.com). "
        "Unset disables the Neptune datasource entirely.",
    )
    neptune_port: int = Field(default=8182, description="Neptune endpoint port")
    neptune_use_iam: bool = Field(
        default=False,
        description="Sign requests with AWS SigV4 (required for IAM-auth "
        "enabled clusters). Needs the 'neptune-iam' extra for botocore.",
    )
    neptune_region: Optional[str] = Field(
        default=None,
        description="AWS region used for SigV4 signing. Required when "
        "neptune_use_iam=True.",
    )
    neptune_use_tls: bool = Field(
        default=True,
        description="Use https for the Neptune endpoint. Set False only for "
        "the local emulator (make dev-neptune), which speaks plain http.",
    )
    neptune_tls_verify: bool = Field(
        default=True,
        description="Verify the endpoint's TLS certificate",
    )
    neptune_http_timeout: float = Field(
        default=120.0,
        description="HTTP timeout (seconds) for Neptune openCypher calls",
    )
    neptune_discovery_sample_limit: int = Field(
        default=10000,
        description="Row cap when discovering labels/relationship types by "
        "sampling, used when the cluster's summary API is unavailable.",
    )

    def model_post_init(self, __context):
        if self.lakebase_enabled:
            object.__setattr__(self, "database_enabled", True)
            if not self.lakebase_instance_name:
                raise ValueError(
                    "lakebase_instance_name is required when lakebase_enabled=True"
                )
        if self.neptune_use_iam and not self.neptune_region:
            raise ValueError("neptune_region is required when neptune_use_iam=True")

    @property
    def style_presets_volume_path_effective(self) -> Optional[str]:
        """Volume path style presets should use, if any.

        Same fallback rule as precomputed graphs: a deployment that already
        configured a volume gets a correct, non-colliding location without
        another environment variable.
        """
        if self.style_presets_volume_path:
            return self.style_presets_volume_path
        if self.databricks_volume_path:
            return f"{self.databricks_volume_path.rstrip('/')}/style-presets"
        return None

    @property
    def api_docs_effective(self) -> bool:
        """Whether the app serves its OpenAPI spec and Swagger UI."""
        return self.dev_mode if self.api_docs_enabled is None else self.api_docs_enabled

    @property
    def investigations_volume_path_effective(self) -> Optional[str]:
        """Volume path for case storage, if any (same fallback as presets)."""
        if self.investigations_volume_path:
            return self.investigations_volume_path
        if self.databricks_volume_path:
            return f"{self.databricks_volume_path.rstrip('/')}/investigations"
        return None

    @property
    def precomputed_graphs_volume_path_effective(self) -> Optional[str]:
        """Volume path the built-in volume provider should use, if any.

        Falls back to a 'precomputed-graphs' subdirectory of the snapshot volume,
        so a deployment that already configured a volume gets a correct,
        non-colliding location without a second environment variable.
        """
        if self.precomputed_graphs_volume_path:
            return self.precomputed_graphs_volume_path
        if self.databricks_volume_path:
            return f"{self.databricks_volume_path.rstrip('/')}/precomputed-graphs"
        return None

    @property
    def neptune_enabled(self) -> bool:
        """Whether this server can serve Neptune-backed contexts."""
        return bool(self.neptune_endpoint)

    @property
    def neptune_base_url(self) -> str:
        """Base URL for Neptune API calls."""
        scheme = "https" if self.neptune_use_tls else "http"
        return f"{scheme}://{self.neptune_endpoint}:{self.neptune_port}"

    @property
    def warehouse_base_url(self) -> str:
        """Get the base URL for warehouse API calls."""
        if self.databricks_mode:
            if not self.databricks_host:
                raise ValueError(
                    "databricks_host is required when databricks_mode=True"
                )
            return f"https://{self.databricks_host}"
        return self.sql_warehouse_url

    @property
    def warehouse_headers(self) -> dict:
        """Get headers for warehouse API calls."""
        if self.databricks_mode:
            if not self.databricks_token:
                raise ValueError(
                    "databricks_token is required when databricks_mode=True"
                )
            return {"Authorization": f"Bearer {self.databricks_token}"}
        return {}

    @property
    def warehouse_id(self) -> str:
        """Get warehouse ID for SQL statements."""
        if self.databricks_mode:
            if not self.databricks_warehouse_id:
                raise ValueError(
                    "databricks_warehouse_id is required when databricks_mode=True"
                )
            return self.databricks_warehouse_id
        return "dev-warehouse"

    @property
    def default_catalog(self) -> str:
        """Get the default catalog for queries."""
        if self.databricks_mode:
            if not self.databricks_catalog:
                raise ValueError(
                    "databricks_catalog is required when databricks_mode=True"
                )
            return self.databricks_catalog
        return "spark_catalog"

    @property
    def default_schema(self) -> str:
        """Get the default schema for queries."""
        if self.databricks_mode:
            if not self.databricks_schema:
                raise ValueError(
                    "databricks_schema is required when databricks_mode=True"
                )
            return self.databricks_schema
        return "default"

    @property
    def allowed_share_domain_list(self) -> list[str]:
        """Get list of allowed domains for wildcard sharing."""
        if self.allowed_share_domains:
            return [
                d.strip().lower()
                for d in self.allowed_share_domains.split(",")
                if d.strip()
            ]
        return []

    @property
    def auth_oauth_client_id_effective(self) -> Optional[str]:
        """The sign-in client id: the setting, else the App runtime's env var."""
        return self.auth_oauth_client_id or os.environ.get("DATABRICKS_CLIENT_ID") or None

    @property
    def auth_oauth_client_secret_effective(self) -> Optional[str]:
        return self.auth_oauth_client_secret or os.environ.get("DATABRICKS_CLIENT_SECRET") or None

    @property
    def agent_upload_limit(self) -> int:
        """Bytes an agent may hand over in one MCP call."""
        return min(self.agent_upload_max_bytes, self.investigation_file_max_bytes)

    @property
    def superuser_email_list(self) -> list[str]:
        """Get lowercased list of superuser emails."""
        if self.superuser_emails:
            return [
                e.strip().lower() for e in self.superuser_emails.split(",") if e.strip()
            ]
        return []

    @property
    def default_behaviors_dict(self) -> dict:
        """Parse default_behaviors into a dict for injection into the frontend.

        Returns an empty dict when unset or malformed. A bad value must not take the
        app down: these are cosmetic UI defaults, and the frontend already falls back
        to its own defaults for any key it doesn't receive.
        """
        if not self.default_behaviors:
            return {}
        try:
            parsed = json.loads(self.default_behaviors)
        except json.JSONDecodeError:
            logger.warning(
                "GRAPH_LAGOON_DEFAULT_BEHAVIORS is not valid JSON; ignoring it."
            )
            return {}
        if not isinstance(parsed, dict):
            logger.warning(
                "GRAPH_LAGOON_DEFAULT_BEHAVIORS must be a JSON object, got %s; "
                "ignoring it.",
                type(parsed).__name__,
            )
            return {}
        return parsed

    @property
    def enrichment_source_list(self) -> list[str]:
        """``enrichment_sources`` as a list of ``catalog.schema[.table]`` strings."""
        return [
            item.strip()
            for item in (self.enrichment_sources or "").split(",")
            if len(item.strip().split(".")) in (2, 3)
        ]

    @property
    def catalog_schema_pairs(self) -> list[tuple[str, str]]:
        """Get list of (catalog, schema) pairs to search for datasets.

        If catalog_schemas is set, parses it.
        Otherwise falls back to [(default_catalog, default_schema)].
        """
        if self.catalog_schemas:
            pairs = []
            for item in self.catalog_schemas.split(","):
                parts = item.strip().split(".")
                if len(parts) == 2:
                    pairs.append((parts[0], parts[1]))
            if pairs:
                return pairs
        return [(self.default_catalog, self.default_schema)]


@lru_cache()
def get_settings() -> Settings:
    return Settings()
