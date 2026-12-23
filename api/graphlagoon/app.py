"""Factory functions for creating Graph Lagoon Studio FastAPI applications."""

from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional
import json
import logging

from fastapi import Depends, FastAPI, APIRouter, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from fastapi.responses import (
    HTMLResponse,
    RedirectResponse,
    JSONResponse,
    ORJSONResponse,
)
from starlette.exceptions import HTTPException as StarletteHTTPException

from graphlagoon.config import get_settings, Settings
from graphlagoon.db.database import (
    create_tables,
    close_database,
    is_database_available,
    configure_database,
    is_lakebase_auth_error,
)
from graphlagoon.services.warehouse import (
    close_warehouse_client,
    configure_warehouse,
    HeaderProvider,
)
from graphlagoon.services.snapshot import configure_snapshot_service
from graphlagoon.services.precomputed import (
    clear_precomputed_graph_registry,
    configure_precomputed_storage,
    register_precomputed_graph_provider,
    uses_default_store,
    volume_provider,
)
from graphlagoon.services.enrichment_providers import (
    clear_enrichment_provider_registry,
    register_enrichment_provider,
)
from graphlagoon.services.table_providers import (
    clear_table_provider_registry,
    register_table_provider,
)
from graphlagoon.services.style_presets import configure_style_preset_service
from graphlagoon.services.investigation_storage import configure_investigation_storage
from graphlagoon.services.group_resolution import configure_group_resolution
from graphlagoon.services.identity_verification import configure_identity_verification
from graphlagoon.services.datasource import (
    close_datasources,
    configure_datasources,
)
from graphlagoon.middleware.auth import AuthMiddleware, configure_auth, UserProvider, log_auth_posture
from graphlagoon.mcp.server import mcp_lifespan, mount_mcp
from graphlagoon.services.public_config import build_public_config

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


def add_exception_handlers(app: FastAPI, show_error_details: bool = True) -> None:
    """Add global exception handlers to capture and return detailed errors.

    This helps debug 500 errors by returning structured error responses
    instead of generic "Internal Server Error" messages.

    Args:
        app: The FastAPI application.
        show_error_details: If True, include traceback and exception type in error responses.
                           Controlled by GRAPH_LAGOON_SHOW_ERROR_DETAILS setting.
    """

    @app.exception_handler(Exception)
    async def global_exception_handler(request: Request, exc: Exception):
        """Handle unhandled exceptions with detailed error response."""
        import traceback

        # Lakebase token expiry: refresh token, dispose pool, return 503
        if is_lakebase_auth_error(exc):
            logger.warning("Lakebase auth error detected, refreshing token: %s", exc)
            try:
                from graphlagoon.db.lakebase import refresh_lakebase_token

                await refresh_lakebase_token()
            except Exception as refresh_err:
                logger.error("Emergency token refresh failed: %s", refresh_err)
            return JSONResponse(
                status_code=503,
                headers={"Retry-After": "1"},
                content={
                    "detail": {
                        "error": {
                            "code": "DATABASE_AUTH_EXPIRED",
                            "message": "Database authentication expired. Please retry.",
                            "details": {},
                        }
                    }
                },
            )

        # Log the full traceback
        tb_str = traceback.format_exc()
        logger.error(f"Unhandled exception: {exc}\n{tb_str}")

        # Return structured error response
        details: dict = {}
        if show_error_details:
            details["exception_type"] = type(exc).__name__
            details["traceback"] = tb_str.split("\n")

        return JSONResponse(
            status_code=500,
            content={
                "detail": {
                    "error": {
                        "code": "INTERNAL_SERVER_ERROR",
                        "message": str(exc),
                        "details": details,
                    }
                }
            },
        )

    @app.exception_handler(StarletteHTTPException)
    async def http_exception_handler(request: Request, exc: StarletteHTTPException):
        """Handle HTTP exceptions with consistent format."""
        # If detail is already structured, return as-is
        if isinstance(exc.detail, dict) and "error" in exc.detail:
            return JSONResponse(
                status_code=exc.status_code, content={"detail": exc.detail}
            )

        # Wrap simple string details in structured format
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "detail": {
                    "error": {
                        "code": f"HTTP_{exc.status_code}",
                        "message": (
                            str(exc.detail) if exc.detail else "An error occurred"
                        ),
                        "details": {},
                    }
                }
            },
        )


# Paths for static files and templates
PACKAGE_DIR = Path(__file__).parent
STATIC_DIR = PACKAGE_DIR / "static"
TEMPLATES_DIR = PACKAGE_DIR / "templates"


def load_vite_manifest() -> dict:
    """Load Vite manifest to get asset paths with hashes."""
    manifest_path = STATIC_DIR / ".vite" / "manifest.json"
    if manifest_path.exists():
        return json.loads(manifest_path.read_text())
    # Fallback for dev mode or when manifest doesn't exist
    return {}


def get_assets_from_manifest(manifest: dict) -> dict:
    """Extract JS and CSS assets from Vite manifest."""
    js_files = []
    css_files = []

    # Look for the entry point (index.html in Vite manifest)
    entry = manifest.get("index.html", {})
    if entry:
        if "file" in entry:
            js_files.append(entry["file"])
        if "css" in entry:
            css_files.extend(entry["css"])

    # Look for standalone CSS (when cssCodeSplit: false)
    style_entry = manifest.get("style.css", {})
    if style_entry and "file" in style_entry:
        css_files.append(style_entry["file"])

    return {"js": js_files, "css": css_files}


def create_api_router(settings: Optional[Settings] = None) -> APIRouter:
    """Create API router with all Graph Lagoon Studio endpoints.

    This router can be mounted in an existing FastAPI app.

    Args:
        settings: Optional settings override. Uses get_settings() if not provided.

    Returns:
        APIRouter with all API endpoints.
    """
    if settings is None:
        settings = get_settings()

    from graphlagoon.routers import (
        admin,
        admin_groups,
        groups,
        graph_contexts,
        explorations,
        graph,
        precomputed_graphs,
        style_presets,
        catalog,
        config,
        query_templates,
        similarity,
        investigations,
        agent_tokens,
        oauth_consent,
        org,
        auth,
        live,
    )
    from graphlagoon.utils.authz import agent_guard

    # Scope check for agent tokens on every API route (03 §8.2).
    router = APIRouter(dependencies=[Depends(agent_guard)])
    router.include_router(config.router)
    router.include_router(admin.router)
    router.include_router(admin_groups.router)
    router.include_router(groups.router)
    router.include_router(graph_contexts.router)
    router.include_router(explorations.router)
    router.include_router(query_templates.router)
    router.include_router(graph.router)
    router.include_router(precomputed_graphs.router)
    router.include_router(style_presets.router)
    router.include_router(catalog.router)
    router.include_router(similarity.router)
    router.include_router(investigations.router)
    router.include_router(agent_tokens.router)
    router.include_router(oauth_consent.router)
    router.include_router(org.router)
    router.include_router(auth.router)
    router.include_router(live.router)

    return router


def create_frontend_router(
    settings: Optional[Settings] = None,
    static_prefix: str = "/static",
    router_base: str = "/",
    api_prefix: str = "",
) -> APIRouter:
    """Create frontend router that serves the SPA.

    Args:
        settings: Optional settings override.
        static_prefix: Prefix for static files (used in template).
        router_base: Base path for Vue Router (e.g., "/graphlagoon/" when mounted).
        api_prefix: Prefix for API calls (e.g., "/graphlagoon" when mounted).

    Returns:
        APIRouter that serves the frontend SPA.
    """
    if settings is None:
        settings = get_settings()

    router = APIRouter()

    # Check if templates directory exists
    if not TEMPLATES_DIR.exists():
        logger.warning(f"Templates directory not found: {TEMPLATES_DIR}")
        return router

    templates = Jinja2Templates(directory=str(TEMPLATES_DIR))

    async def render_spa(request: Request):
        """Render the SPA template."""
        manifest = load_vite_manifest()
        assets = get_assets_from_manifest(manifest)

        # Same payload as GET /api/config (one builder, never out of sync),
        # plus the SPA-only router base and the auto-login identity.
        user_email = getattr(request.state, "user_email", None)
        config = await build_public_config(user_email, settings)
        config["router_base"] = router_base
        if user_email:
            config["databricks_user_email"] = user_email

        # Starlette's modern signature (request first). The legacy
        # (name, context) form crashes on current Starlette with
        # "unhashable type: 'dict'" — the context dict lands in
        # jinja's get_template. Pre-existing bug, surfaced by the
        # permissions smoke test (make dev serves the SPA via Vite,
        # so this path went unexercised).
        return templates.TemplateResponse(
            request,
            "index.html",
            {
                "api_url": api_prefix,
                "static_prefix": static_prefix,
                "assets": assets,
                "config": config,
            },
        )

    @router.get("/", response_class=HTMLResponse)
    async def serve_frontend_root(request: Request):
        """Serve the SPA for root route."""
        return await render_spa(request)

    @router.get("/{path:path}", response_class=HTMLResponse)
    async def serve_frontend(request: Request, path: str = ""):
        """Serve the SPA for all non-API/static routes."""
        # Skip paths that should be handled by other handlers
        if path.startswith(("api/", "static/", "docs", "openapi.json", "health")):
            from fastapi import HTTPException

            raise HTTPException(status_code=404, detail="Not found")
        return await render_spa(request)

    return router


def add_mount_redirect(app: FastAPI, mount_path: str) -> None:
    """Add a redirect route for a mounted sub-application.

    When you mount a FastAPI app at a path like '/graphlagoon', accessing
    '/graphlagoon' (without trailing slash) may not redirect properly to
    '/graphlagoon/' (with trailing slash). This helper adds that redirect.

    Args:
        app: The parent FastAPI application
        mount_path: The path where the sub-app is mounted (e.g., "/graphlagoon")

    Example:
        from fastapi import FastAPI
        from graphlagoon import create_mountable_app, add_mount_redirect

        main_app = FastAPI()
        sgraph_app = create_mountable_app(mount_prefix="/graphlagoon")

        # Add redirect before mounting
        add_mount_redirect(main_app, "/graphlagoon")
        main_app.mount("/graphlagoon", sgraph_app)
    """

    @app.get(mount_path)
    async def redirect_to_mounted_app():
        return RedirectResponse(url=f"{mount_path}/")


def _prepare_style_preset_storage(settings, *, verbose: bool) -> None:
    """Create the local preset directory and warn about the multi-replica trap."""
    if not settings.style_presets_enabled:
        return

    volume_path = settings.style_presets_volume_path_effective
    if volume_path:
        if verbose:
            logger.info("Style preset volume: %s", volume_path)
        return

    Path(settings.style_presets_dir).mkdir(parents=True, exist_ok=True)
    if verbose:
        logger.info("Style preset directory: %s", settings.style_presets_dir)

    if settings.databricks_mode:
        logger.warning(
            "Style presets are using a local directory (%s) in Databricks mode. "
            "With more than one replica each holds its own copy, so a ?style= link "
            "will work intermittently. Set "
            "GRAPH_LAGOON_STYLE_PRESETS_VOLUME_PATH (or "
            "GRAPH_LAGOON_DATABRICKS_VOLUME_PATH) to a Unity Catalog Volume.",
            settings.style_presets_dir,
        )


def _prepare_precomputed_graph_storage(settings, *, verbose: bool) -> None:
    """Create the local directory and warn about the multi-replica trap.

    Only relevant when a registered provider actually uses the settings-built
    store: a deployment serving graphs exclusively from Lakebase or Delta has no
    directory to prepare, and warning it about one would be noise.

    Without a volume path that store is a directory local to one process. Behind
    more than one replica the same URL then lands on different replicas and a
    graph appears and disappears at random — so say so at startup rather than
    letting it surface as an intermittent bug report.
    """
    if not settings.precomputed_graphs_enabled:
        return
    if not uses_default_store():
        return

    volume_path = settings.precomputed_graphs_volume_path_effective
    if volume_path:
        if verbose:
            logger.info("Precomputed graph volume: %s", volume_path)
        return

    Path(settings.precomputed_graphs_dir).mkdir(parents=True, exist_ok=True)
    if verbose:
        logger.info("Precomputed graph directory: %s", settings.precomputed_graphs_dir)

    if settings.databricks_mode:
        logger.warning(
            "Precomputed graphs are using a local directory (%s) in Databricks "
            "mode. With more than one replica each holds its own copy, so a link "
            "will work intermittently. Set "
            "GRAPH_LAGOON_PRECOMPUTED_GRAPHS_VOLUME_PATH (or "
            "GRAPH_LAGOON_DATABRICKS_VOLUME_PATH) to a Unity Catalog Volume.",
            settings.precomputed_graphs_dir,
        )


# ---------------------------------------------------------------------------
# API docs (OpenAPI + Swagger UI): behind a setting and the same login as the API
# ---------------------------------------------------------------------------


def _package_version() -> str:
    from importlib.metadata import PackageNotFoundError, version

    try:
        return version("graphlagoon")
    except PackageNotFoundError:
        return "0.0.0-dev"


def _operation_id(route) -> str:
    """``cases_create_investigation`` instead of FastAPI's path-derived id, so a
    client generated from the spec (or a Postman import) reads well."""
    import re

    tag = re.sub(r"[^a-z0-9]+", "_", route.tags[0].lower()).strip("_") if route.tags else ""
    return f"{tag}_{route.name}" if tag else route.name


def _docs_urls(settings: Settings) -> dict:
    """FastAPI's docs URLs, or ``None`` for each when ``api_docs_enabled`` is off.
    Mounted under a prefix they answer at ``{prefix}/docs`` and the UI fetches
    ``{prefix}/openapi.json`` (FastAPI reads the mount's ``root_path``)."""
    if settings.api_docs_effective:
        return {"docs_url": "/docs", "redoc_url": "/redoc", "openapi_url": "/openapi.json"}
    return {"docs_url": None, "redoc_url": None, "openapi_url": None}


SECURITY_SCHEMES = {
    "agentToken": {
        "type": "http",
        "scheme": "bearer",
        "description": "A personal agent token (`glt_…`, Agents page of the account menu). It acts with the "
        "access of the person who created it; a case-scoped token reaches only its cases.",
    },
    "forwardedEmail": {
        "type": "apiKey",
        "in": "header",
        "name": "X-Forwarded-Email",
        "description": "Set by the authenticating proxy (Databricks Apps, an SSO gateway). Clients never send "
        "it themselves outside dev mode.",
    },
    "agentTokenHeader": {
        "type": "apiKey",
        "in": "header",
        "name": "X-Graphlagoon-Agent-Token",
        "description": "The agent token when `Authorization` is taken: behind the Databricks Apps proxy it "
        "carries the caller's Databricks OAuth token, and the agent token travels here.",
    },
}


def install_openapi(app: FastAPI) -> None:
    """Adds the two ways in (``securitySchemes``, so Swagger's Authorize sends a
    token) and marks the routes agents may not use, from ``mcp/registry`` (one
    source with the 403 the middleware answers)."""
    from graphlagoon.mcp.registry import AGENT_EXEMPT_ROUTES, HUMAN_ONLY

    generate = app.openapi

    def openapi() -> dict:
        if app.openapi_schema:
            return app.openapi_schema
        schema = generate()
        schema.setdefault("components", {}).setdefault("securitySchemes", {}).update(SECURITY_SCHEMES)
        schema["security"] = [{"agentToken": []}, {"agentTokenHeader": []}, {"forwardedEmail": []}]
        human_only = {(m.lower(), p): why for (m, p), why in AGENT_EXEMPT_ROUTES.items() if why.startswith(HUMAN_ONLY)}
        for path, ops in schema.get("paths", {}).items():
            # create_app serves the API under /graphlagoon; the registry names the bare routes.
            bare = path[len("/graphlagoon"):] if path.startswith("/graphlagoon/") else path
            for method, op in ops.items():
                why = human_only.get((method, bare))
                if why is None:
                    continue
                note = f"**People only**: an agent token gets 403 `AGENT_FORBIDDEN` ({why[len(HUMAN_ONLY):].strip()})."
                op["description"] = f"{op.get('description', '').strip()}\n\n{note}".strip()
        return schema

    app.openapi = openapi  # type: ignore[method-assign]


def create_mountable_app(
    settings: Optional[Settings] = None,
    include_frontend: bool = True,
    mount_prefix: str = "/",
    header_provider: Optional[HeaderProvider] = None,
    user_provider: Optional[UserProvider] = None,
    install_auth_middleware: bool = True,
    databricks_catalog: Optional[str] = None,
    databricks_schema: Optional[str] = None,
    catalog_schemas: Optional[list[tuple[str, str]]] = None,
    similarity_endpoints: Optional[list] = None,
    rest_connections: Optional[list] = None,
    precomputed_graph_providers: Optional[list] = None,
    enrichment_providers: Optional[list] = None,
    table_providers: Optional[list] = None,
) -> FastAPI:
    """Create a Graph Lagoon Studio app that can be mounted under a prefix.

    Use this when embedding Graph Lagoon Studio in an existing FastAPI application.

    IMPORTANT: When mounting the app, you should also add a redirect for the
    mount path without trailing slash. Use the add_mount_redirect() helper
    function for this.

    Example:
        from fastapi import FastAPI
        from graphlagoon import create_mountable_app, add_mount_redirect

        main_app = FastAPI()
        sgraph_app = create_mountable_app(mount_prefix="/graphlagoon")

        # Add redirect: /graphlagoon -> /graphlagoon/
        add_mount_redirect(main_app, "/graphlagoon")

        # Mount the app
        main_app.mount("/graphlagoon", sgraph_app)

        # Access at: http://localhost:8000/graphlagoon/

    Example with dynamic header provider (token refresh):
        async def get_fresh_token() -> str:
            # Return the raw token string; it is sent as
            # "Authorization: Bearer <token>". Do NOT return a dict.
            return await my_token_service.get_token()

        sgraph_app = create_mountable_app(
            settings=my_settings,
            header_provider=get_fresh_token,
            databricks_catalog="my_catalog",
            databricks_schema="my_schema",
        )

    Example with multiple catalog.schema pairs:
        sgraph_app = create_mountable_app(
            settings=my_settings,
            catalog_schemas=[
                ("catalog_a", "schema_1"),
                ("catalog_b", "schema_2"),
            ],
        )

    Example with custom user provider (integrate with parent app's auth):
        def get_user_from_parent(request: Request) -> str:
            # Parent app sets request.state.current_user
            return request.state.current_user.email

        sgraph_app = create_mountable_app(
            settings=my_settings,
            user_provider=get_user_from_parent,
        )

    Args:
        settings: Optional settings override.
        include_frontend: Whether to include frontend serving.
        mount_prefix: The prefix where this app will be mounted (e.g., "/graphlagoon").
                      Used to configure Vue Router's base path.
        header_provider: Optional async/sync callable that returns auth token string.
                        Called before each warehouse request to get a fresh token.
                        The token is automatically wrapped in Authorization: Bearer header.
                        Takes precedence over settings.databricks_token.
        user_provider: Optional async/sync callable that extracts user email from request.
                      Use this when parent app has its own auth middleware.
                      If not provided, the identity is the X-Forwarded-Email header
                      (verified against the workspace in auth_mode=databricks).
        install_auth_middleware: Install AuthMiddleware on the mounted app (default
                      True) so agent tokens, the sign-in session and the identity
                      verification work. Pass False only when the host app installs
                      AuthMiddleware itself.
        databricks_catalog: Override catalog for Databricks queries.
                           Required when databricks_mode=True if not in settings.
        databricks_schema: Override schema for Databricks queries.
                          Required when databricks_mode=True if not in settings.
        catalog_schemas: List of (catalog, schema) tuples to search for datasets.
                        When set, list_datasets will search all specified pairs.
                        Overrides the single databricks_catalog/databricks_schema for discovery.

    Returns:
        FastAPI app that can be mounted at any prefix.
    """
    if settings is None:
        settings = get_settings()

    # Override catalog/schema if provided
    overrides = {}
    if databricks_catalog is not None:
        overrides["databricks_catalog"] = databricks_catalog
    if databricks_schema is not None:
        overrides["databricks_schema"] = databricks_schema
    if catalog_schemas is not None:
        overrides["catalog_schemas"] = ",".join(f"{c}.{s}" for c, s in catalog_schemas)
    if overrides:
        settings = Settings(**{**settings.model_dump(), **overrides})

    # Configure database, warehouse, datasources, snapshot service, and auth
    configure_database(settings)
    configure_warehouse(settings, header_provider=header_provider)
    configure_datasources(settings, header_provider=header_provider)
    configure_snapshot_service(settings, header_provider=header_provider)
    configure_precomputed_storage(settings, header_provider=header_provider)
    configure_style_preset_service(settings, header_provider=header_provider)
    configure_investigation_storage(settings, header_provider=header_provider)
    configure_group_resolution(settings, header_provider=header_provider)
    configure_identity_verification(settings)
    if user_provider is not None:
        configure_auth(user_provider=user_provider)

    # Register similarity endpoints
    if similarity_endpoints:
        from graphlagoon.similarity import register_similarity_endpoint

        for ep in similarity_endpoints:
            register_similarity_endpoint(ep)

    # Register REST graph connections (named datasource instances)
    if rest_connections:
        from graphlagoon.services.datasource.rest import register_rest_connection

        for spec in rest_connections:
            register_rest_connection(spec)

    # Register precomputed graph providers, in chain order.
    #
    # None and [] mean different things, and the difference is the point:
    # omitting the argument keeps the built-in volume provider, so a deployment
    # that never heard of providers behaves as it always did; passing an empty
    # list says "this deployment serves no precomputed graphs" and every read
    # answers 404.
    # The argument is the complete chain, so it replaces whatever was there:
    # each call builds a fresh default volume_provider(), and registering by
    # name would otherwise make a second app construction (tests, re-mounts)
    # collide with the first.
    clear_precomputed_graph_registry()
    _providers = (
        [volume_provider()]
        if precomputed_graph_providers is None
        else precomputed_graph_providers
    )
    for _provider in _providers:
        register_precomputed_graph_provider(_provider)
    # Enrichment providers: the complete list, replacing any earlier app's.
    clear_enrichment_provider_registry()
    for _enricher in enrichment_providers or []:
        register_enrichment_provider(_enricher)
    # Table providers (right-click "table from a provider" actions): same rule.
    clear_table_provider_registry()
    for _table_provider in table_providers or []:
        register_table_provider(_table_provider)

    @asynccontextmanager
    async def mountable_lifespan(app: FastAPI):
        log_auth_posture(settings)
        if not settings.databricks_volume_path:
            Path(settings.exploration_snapshots_dir).mkdir(parents=True, exist_ok=True)
        _prepare_precomputed_graph_storage(settings, verbose=False)
        _prepare_style_preset_storage(settings, verbose=False)
        if is_database_available():
            await create_tables()
            if settings.lakebase_enabled:
                from graphlagoon.db.lakebase import start_lakebase_token_refresh

                await start_lakebase_token_refresh()
        async with mcp_lifespan(app):
            yield
        if settings.lakebase_enabled:
            from graphlagoon.db.lakebase import stop_lakebase_token_refresh

            await stop_lakebase_token_refresh()
        await close_database()

    app = FastAPI(
        title="Graph Lagoon Studio",
        description="Graph visualization, exploration and investigations",
        version=_package_version(),
        generate_unique_id_function=_operation_id,
        lifespan=mountable_lifespan,
        **_docs_urls(settings),
        # Faster JSON serialization for large graph payloads (Fase 1)
        default_response_class=ORJSONResponse,
    )

    # Add exception handlers for better error visibility
    add_exception_handlers(app, show_error_details=settings.show_error_details)
    install_openapi(app)

    # Compress large responses (graph payloads). Benefit shows on real
    # networks; negligible on loopback. minimum_size skips tiny responses.
    app.add_middleware(GZipMiddleware, minimum_size=1000)

    # Identity on the mounted app itself: agent tokens, the sign-in session
    # and auth_mode=databricks all live in AuthMiddleware, and a host that
    # mounts the app bare (the Databricks Apps sample) would otherwise fall
    # back to the raw header read in get_current_user.
    if install_auth_middleware:
        app.add_middleware(AuthMiddleware)

    # Static files
    if STATIC_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    # API routers
    api_router = create_api_router(settings)
    app.include_router(api_router)
    mount_mcp(app, settings=settings, public_prefix=mount_prefix)

    # Frontend router
    if include_frontend and TEMPLATES_DIR.exists():
        # Ensure router_base ends with / for Vue Router
        prefix_clean = mount_prefix.rstrip("/")
        router_base = f"{prefix_clean}/" if prefix_clean else "/"
        api_prefix = prefix_clean  # API calls use mount prefix
        frontend_router = create_frontend_router(
            settings,
            static_prefix=f"{prefix_clean}/static" if prefix_clean else "/static",
            router_base=router_base,
            api_prefix=api_prefix,
        )
        app.include_router(frontend_router)

    @app.get("/health")
    async def health_check():
        return {"status": "healthy"}

    return app


def create_app(
    settings: Optional[Settings] = None,
    include_frontend: bool = True,
    cors_origins: Optional[list[str]] = None,
    header_provider: Optional[HeaderProvider] = None,
    databricks_catalog: Optional[str] = None,
    databricks_schema: Optional[str] = None,
    catalog_schemas: Optional[list[tuple[str, str]]] = None,
    similarity_endpoints: Optional[list] = None,
    rest_connections: Optional[list] = None,
    precomputed_graph_providers: Optional[list] = None,
    enrichment_providers: Optional[list] = None,
    table_providers: Optional[list] = None,
) -> FastAPI:
    """Create a standalone Graph Lagoon Studio FastAPI application.

    Args:
        settings: Optional settings override. Uses get_settings() if not provided.
        include_frontend: Whether to include frontend serving (default True).
        cors_origins: List of allowed CORS origins. Default allows all.
        header_provider: Optional async/sync callable that returns auth token string.
                        Called before each warehouse request to get a fresh token.
                        The token is automatically wrapped in Authorization: Bearer header.
        databricks_catalog: Override catalog for Databricks queries.
                           Required when databricks_mode=True if not in settings.
        databricks_schema: Override schema for Databricks queries.
                          Required when databricks_mode=True if not in settings.
        catalog_schemas: List of (catalog, schema) tuples to search for datasets.
                        When set, list_datasets will search all specified pairs.

    Returns:
        Configured FastAPI application.
    """
    if settings is None:
        settings = get_settings()

    # Override catalog/schema if provided
    overrides = {}
    if databricks_catalog is not None:
        overrides["databricks_catalog"] = databricks_catalog
    if databricks_schema is not None:
        overrides["databricks_schema"] = databricks_schema
    if catalog_schemas is not None:
        overrides["catalog_schemas"] = ",".join(f"{c}.{s}" for c, s in catalog_schemas)
    if overrides:
        settings = Settings(**{**settings.model_dump(), **overrides})

    # Configure database, warehouse, datasources, and snapshot service
    # (lazy initialization)
    configure_database(settings)
    configure_warehouse(settings, header_provider=header_provider)
    configure_datasources(settings, header_provider=header_provider)
    configure_snapshot_service(settings, header_provider=header_provider)
    configure_precomputed_storage(settings, header_provider=header_provider)
    configure_style_preset_service(settings, header_provider=header_provider)
    configure_investigation_storage(settings, header_provider=header_provider)
    configure_group_resolution(settings, header_provider=header_provider)
    configure_identity_verification(settings)

    # Register similarity endpoints
    if similarity_endpoints:
        from graphlagoon.similarity import register_similarity_endpoint

        for ep in similarity_endpoints:
            register_similarity_endpoint(ep)

    # Register REST graph connections (named datasource instances)
    if rest_connections:
        from graphlagoon.services.datasource.rest import register_rest_connection

        for spec in rest_connections:
            register_rest_connection(spec)

    # Register precomputed graph providers, in chain order.
    #
    # None and [] mean different things, and the difference is the point:
    # omitting the argument keeps the built-in volume provider, so a deployment
    # that never heard of providers behaves as it always did; passing an empty
    # list says "this deployment serves no precomputed graphs" and every read
    # answers 404.
    # The argument is the complete chain, so it replaces whatever was there:
    # each call builds a fresh default volume_provider(), and registering by
    # name would otherwise make a second app construction (tests, re-mounts)
    # collide with the first.
    clear_precomputed_graph_registry()
    _providers = (
        [volume_provider()]
        if precomputed_graph_providers is None
        else precomputed_graph_providers
    )
    for _provider in _providers:
        register_precomputed_graph_provider(_provider)
    # Enrichment providers: the complete list, replacing any earlier app's.
    clear_enrichment_provider_registry()
    for _enricher in enrichment_providers or []:
        register_enrichment_provider(_enricher)
    # Table providers (right-click "table from a provider" actions): same rule.
    clear_table_provider_registry()
    for _table_provider in table_providers or []:
        register_table_provider(_table_provider)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        # Startup
        logger.info("Starting Graph Lagoon Studio...")
        logger.info(f"Dev mode: {settings.dev_mode}")
        logger.info(f"Auth mode: {settings.auth_mode}")
        log_auth_posture(settings)
        logger.info(f"Database enabled: {settings.database_enabled}")
        logger.info(f"Lakebase enabled: {settings.lakebase_enabled}")
        logger.info(f"Databricks mode: {settings.databricks_mode}")

        if not settings.databricks_volume_path:
            Path(settings.exploration_snapshots_dir).mkdir(parents=True, exist_ok=True)
            logger.info("Snapshot directory: %s", settings.exploration_snapshots_dir)

        _prepare_precomputed_graph_storage(settings, verbose=True)
        _prepare_style_preset_storage(settings, verbose=True)

        if is_database_available():
            await create_tables()
            logger.info("Database tables created/verified")
            if settings.lakebase_enabled:
                from graphlagoon.db.lakebase import start_lakebase_token_refresh

                await start_lakebase_token_refresh()
        else:
            logger.info("Database disabled - running without persistence")

        async with mcp_lifespan(app):
            yield

        # Shutdown
        logger.info("Shutting down Graph Lagoon Studio...")
        if settings.lakebase_enabled:
            from graphlagoon.db.lakebase import stop_lakebase_token_refresh

            await stop_lakebase_token_refresh()
        await close_datasources()
        await close_warehouse_client()
        await close_database()
        logger.info("Cleanup complete")

    app = FastAPI(
        title="Graph Lagoon Studio",
        description="Graph visualization, exploration and investigations",
        version=_package_version(),
        generate_unique_id_function=_operation_id,
        lifespan=lifespan,
        **_docs_urls(settings),
        # Faster JSON serialization for large graph payloads (Fase 1)
        default_response_class=ORJSONResponse,
    )

    # Add exception handlers for better error visibility
    add_exception_handlers(app, show_error_details=settings.show_error_details)
    install_openapi(app)

    # Compress large responses (graph payloads). Benefit shows on real
    # networks; negligible on loopback. minimum_size skips tiny responses.
    app.add_middleware(GZipMiddleware, minimum_size=1000)

    # CORS middleware. Browsers refuse "*" together with credentials, and the
    # sign-in session (auth_mode=databricks) is a cookie: credentials are only
    # offered when the origins are an explicit list.
    origins = cors_origins or ["*"]
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=origins != ["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Auth middleware
    app.add_middleware(AuthMiddleware)

    # Static files FIRST (must come before routers to take precedence)
    if STATIC_DIR.exists():
        app.mount(
            "/graphlagoon/static", StaticFiles(directory=str(STATIC_DIR)), name="static"
        )
        logger.info(f"Static files mounted from: {STATIC_DIR}")

    # Include API routers under /graphlagoon prefix
    api_router = create_api_router(settings)
    app.include_router(api_router, prefix="/graphlagoon")
    # Before the frontend catch-all, which would answer GET /graphlagoon/mcp.
    mount_mcp(app, "/graphlagoon", settings=settings)

    # Frontend router (must be last - catches all routes)
    if include_frontend and TEMPLATES_DIR.exists():
        frontend_router = create_frontend_router(
            settings,
            static_prefix="/graphlagoon/static",
            router_base="/graphlagoon/",
            api_prefix="/graphlagoon",
        )
        app.include_router(frontend_router, prefix="/graphlagoon")

    # Redirect root to /graphlagoon/
    @app.get("/")
    async def redirect_to_graphlagoon():
        return RedirectResponse(url="/graphlagoon/")

    # Health check endpoint
    @app.get("/health")
    async def health_check():
        """Health check endpoint."""
        return {
            "status": "healthy",
            "dev_mode": settings.dev_mode,
            "database_enabled": settings.database_enabled,
            "databricks_mode": settings.databricks_mode,
        }

    return app
