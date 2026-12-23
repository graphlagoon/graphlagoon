"""The configuration payload the frontend receives.

Built in exactly one place so ``GET /api/config``, the SPA template
injection (``window.__GRAPH_LAGOON_CONFIG__``) and the admin overview can
never disagree. Add a flag here and every consumer — including the admin
area's "feature flags" card — sees it.
"""

from __future__ import annotations

from typing import Optional

from graphlagoon.config import Settings, get_settings
from graphlagoon.db.database import is_database_available
from graphlagoon.services.datasource import (
    available_datasource_connections,
    available_datasource_types,
)
from graphlagoon.services.enrichment_providers import get_enrichment_providers
from graphlagoon.services.table_providers import get_table_providers
from graphlagoon.utils.authz import is_superuser


def app_version() -> str:
    from graphlagoon import __version__

    return __version__


async def build_public_config(
    user_email: Optional[str], settings: Optional[Settings] = None
) -> dict:
    """Public, per-user configuration. Contains no secrets and no user lists."""
    from graphlagoon.services.permissions import effective_permissions

    if settings is None:
        settings = get_settings()
    return {
        "dev_mode": settings.dev_mode,
        # How people sign in: "header" (the proxy's X-Forwarded-Email) or
        # "databricks" (workspace-verified; the SPA offers the app-hosted
        # sign-in at login_url when there is no session yet).
        "auth_mode": settings.auth_mode,
        "login_url": (
            "/api/auth/login"
            if settings.auth_mode == "databricks" and settings.auth_oauth_client_id_effective
            else None
        ),
        "database_enabled": is_database_available(),
        "databricks_mode": settings.databricks_mode,
        # Reading a precomputed graph only needs context access; creating and
        # deleting additionally needs superuser status plus a capable provider.
        "precomputed_graphs_enabled": settings.precomputed_graphs_enabled,
        "style_presets_enabled": settings.style_presets_enabled,
        # Custom metrics: feature on/off, and whether auto_run definitions may
        # evaluate on graph load (false ⇒ Recompute only).
        "custom_metrics_enabled": settings.custom_metrics_enabled,
        "custom_metrics_auto_run_enabled": settings.custom_metrics_auto_run_enabled,
        # Whether a hand-written BEGIN...END script may run on the raw-SQL
        # path — the editor offers to run one only when the server accepts it.
        "allow_raw_sql_scripts": settings.allow_raw_sql_scripts,
        # What a context may authorize as an enrichment table: the graph
        # catalog.schema pairs plus the enrichment-only schemas and tables.
        "enrichment_sources": [
            f"{c}.{s}" for c, s in settings.catalog_schema_pairs
        ] + settings.enrichment_source_list,
        # Enrichment providers the deployer registered in Python (copy and targets only).
        "enrichment_providers": [p.ui_payload() for p in get_enrichment_providers()],
        # Targets one enrichment run may carry: the page batches by it.
        "enrichment_max_keys": settings.enrichment_max_keys,
        # Table providers a right-click action may run (copy, targets and parameters only).
        "table_providers": [p.ui_payload() for p in get_table_providers()],
        # Personal agent tokens (Bearer glt_…) and their admin list.
        "agents_enabled": settings.agents_enabled,
        # MCP clients may connect with OAuth (browser consent) instead of a pasted token.
        "mcp_oauth_enabled": settings.agents_enabled and settings.mcp_oauth_enabled,
        "investigation_file_max_bytes": settings.investigation_file_max_bytes,
        # How the case's HTML items run their scripts (ItemPreview's sandboxed iframe).
        "investigation_html_scripts": settings.investigation_html_scripts,
        # The user's layer of an exploration (BYOD-2): the "Your data" dialog checks files against it.
        "exploration_overlay_max_bytes": settings.exploration_overlay_max_bytes,
        "live_refresh_seconds": settings.live_refresh_seconds,
        "investigation_max_working_edges": settings.investigation_max_working_edges,
        "investigation_retention_years": settings.investigation_retention_years,
        # Which backends this server can serve, and the named REST connections
        # (UI copy + operation flags only; transport and auth never leave the
        # process).
        "datasources": available_datasource_types(),
        "datasource_connections": available_datasource_connections(),
        "allowed_share_domains": settings.allowed_share_domain_list,
        "default_behaviors": settings.default_behaviors_dict,
        "version": app_version(),
        # Per-user boolean only; the superuser list itself is admin-only.
        "is_superuser": is_superuser(user_email) if user_email else False,
        # Effective permission ids for THIS user (UX mirror only — routes
        # enforce via require_permission). Superusers get the full catalog.
        "permissions": await effective_permissions(user_email) if user_email else [],
    }
